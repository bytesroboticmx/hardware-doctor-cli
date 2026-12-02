from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..core.context import Context
from ..core.models import Check, Severity, Status
from ..core.utils import find_any, human_bytes, read_int, read_text, safe_json

ID = "storage"
TITLE = "Almacenamiento"

_IO_PATTERNS = [
    r"blk_update_request: I/O error",
    r"Buffer I/O error",
    r"EXT4-fs error",
    r"XFS .*: (?:error|corruption)",
    r"mmcblk\d+: (?:error|timeout)",
    r"nvme\d+: (?:I/O|reset|timeout|failed)",
    r"ata\d+(?:\.\d+)?: (?:failed command|hard resetting link|SError)",
    r"SMART (?:error|Failure)",
]

# Atributos SMART ATA relevantes: (id, nombre, tipo)
_ATA_ATTRS = {
    5: ("Reallocated_Sector_Ct", "reallocated"),
    9: ("Power_On_Hours", "power_on_hours"),
    177: ("Wear_Leveling_Count", "wear_leveling"),
    187: ("Reported_Uncorrect", "reported_uncorrect"),
    194: ("Temperature_Celsius", "temperature"),
    197: ("Current_Pending_Sector", "pending"),
    198: ("Offline_Uncorrectable", "uncorrectable"),
    199: ("UDMA_CRC_Error_Count", "crc"),
    233: ("Media_Wearout_Indicator", "media_wearout"),
}


def collect(ctx: Context) -> dict[str, Any]:
    data: dict[str, Any] = {"disks": [], "dmesg": ctx.dmesg(), "lsblk": None}
    result = ctx.run(
        [
            "lsblk",
            "-J",
            "-b",
            "-o",
            "NAME,TYPE,SIZE,MODEL,SERIAL,ROTA,TRAN,MOUNTPOINT,FSTYPE,PKNAME",
        ],
        timeout=8,
    )
    parsed = safe_json(result.out) if result.ok else None
    if parsed:
        data["lsblk"] = parsed

    devices: list[dict[str, Any]] = []
    if parsed and isinstance(parsed.get("blockdevices"), list):
        for entry in parsed["blockdevices"]:
            if entry.get("type") == "disk" and not _is_boot_partition(entry.get("name", "")):
                devices.append(_from_lsblk(entry))
    else:
        for block in sorted(Path("/sys/block").glob("*")):
            name = block.name
            if name.startswith(("loop", "ram", "zram", "sr")) or _is_boot_partition(name):
                continue
            devices.append(
                {
                    "name": name,
                    "path": f"/dev/{name}",
                    "size": (read_int(block / "size") or 0) * 512,
                    "tran": (read_text(block / "device/transport") or "").lower(),
                    "rota": read_int(block / "queue/rotational") == 1,
                }
            )

    for disk in devices:
        name = disk["name"]
        disk["removable"] = read_int(f"/sys/block/{name}/removable") == 1
        disk["size_bytes"] = disk.get("size") or 0
        disk["size_human"] = human_bytes(disk["size_bytes"])
        disk["mounts"] = disk.get("mounts") or []
        if name.startswith("mmcblk"):
            disk["mmc"] = _collect_mmc(name)
            disk["kind"] = "emmc" if _is_emmc(name) else "sd"
        elif name.startswith("nvme"):
            disk["kind"] = "nvme"
            disk["smart"] = _collect_smartctl(ctx, disk["path"], "nvme")
        else:
            disk["kind"] = "sata"
            disk["smart"] = _collect_smartctl(ctx, disk["path"], None)
        data["disks"].append(disk)
    return data


def _is_boot_partition(name: str) -> bool:
    return bool(re.match(r"^mmcblk\d+(boot\d+|rpmb)$", name))


def _from_lsblk(entry: dict[str, Any]) -> dict[str, Any]:
    mounts: list[str] = []
    if entry.get("mountpoint"):
        mounts.append(entry["mountpoint"])
    for child in entry.get("children") or []:
        if child.get("mountpoint"):
            mounts.append(child["mountpoint"])
    return {
        "name": entry.get("name", "?"),
        "path": f"/dev/{entry.get('name', '?')}",
        "size": entry.get("size") or 0,
        "model": entry.get("model") or "",
        "serial": entry.get("serial") or "",
        "rota": bool(entry.get("rota")),
        "tran": (entry.get("tran") or "").lower(),
        "mounts": mounts,
        "fstype": entry.get("fstype") or "",
    }


def _is_emmc(name: str) -> bool:
    base = Path(f"/sys/block/{name}/device")
    kind = (read_text(base / "type") or "").upper()
    return kind == "MMC" and (base / "life_time").exists()


def _collect_mmc(name: str) -> dict[str, Any]:
    base = Path(f"/sys/block/{name}/device")
    raw_life = read_text(base / "life_time") or ""
    estimates: list[int] = []
    for token in raw_life.replace(",", " ").split():
        try:
            estimates.append(int(token, 16))
        except ValueError:
            continue
    pre_eol = read_int(base / "pre_eol_info")
    return {
        "name": read_text(base / "name") or "",
        "manufacturer_id": read_text(base / "manfid") or "",
        "oem_id": read_text(base / "oemid") or "",
        "serial": read_text(base / "serial") or "",
        "fwrev": read_text(base / "fwrev") or "",
        "hwrev": read_text(base / "hwrev") or "",
        "date": read_text(base / "date") or "",
        "type": read_text(base / "type") or "",
        "life_time": estimates,
        "pre_eol_info": pre_eol,
    }


def _collect_smartctl(ctx: Context, path: str, kind: str | None) -> dict[str, Any]:
    base = ["smartctl", "-a", "-j"]
    if kind:
        base += ["-d", kind]
    result = ctx.run(base + [path], timeout=15)
    if result.missing:
        return {"ok": False, "missing": True, "requires_root": False, "error": "smartctl no instalado"}
    parsed = safe_json(result.out) if result.out.strip() else None
    permission = any(
        token in (result.err + result.out).lower()
        for token in ("permission denied", "operation not permitted", "must be root")
    )
    if not parsed:
        return {
            "ok": False,
            "requires_root": permission,
            "error": result.error_hint(),
            "rc": result.rc,
        }
    return _normalize_smart(parsed, permission)


def _normalize_smart(payload: dict[str, Any], permission: bool) -> dict[str, Any]:
    out: dict[str, Any] = {
        "ok": True,
        "requires_root": permission,
        "model": payload.get("model_name") or payload.get("device", {}).get("name") or "",
        "serial": payload.get("serial_number") or "",
        "firmware": payload.get("firmware_version") or "",
        "passed": (payload.get("smart_status") or {}).get("passed"),
        "attributes": {},
        "nvme": payload.get("nvme_smart_health_information_log") or {},
        "temperature_c": None,
        "power_on_hours": None,
    }
    if payload.get("temperature", {}).get("current") is not None:
        out["temperature_c"] = payload["temperature"]["current"]
    if payload.get("power_on_time", {}).get("hours") is not None:
        out["power_on_hours"] = payload["power_on_time"]["hours"]

    table = (payload.get("ata_smart_attributes") or {}).get("table") or []
    for attr in table:
        attr_id = attr.get("id")
        if attr_id not in _ATA_ATTRS:
            continue
        _, key = _ATA_ATTRS[attr_id]
        raw = (attr.get("raw") or {}).get("value")
        if raw is None:
            raw = _leading_int((attr.get("raw") or {}).get("string", ""))
        out["attributes"][key] = {
            "name": attr.get("name"),
            "value": attr.get("value"),
            "worst": attr.get("worst"),
            "thresh": attr.get("thresh"),
            "raw": raw,
        }
    if out["temperature_c"] is None and "temperature" in out["attributes"]:
        out["temperature_c"] = out["attributes"]["temperature"]["raw"]
    if out["power_on_hours"] is None and "power_on_hours" in out["attributes"]:
        out["power_on_hours"] = out["attributes"]["power_on_hours"]["raw"]
    return out


def _leading_int(text: str) -> int | None:
    digits = ""
    for char in text.strip():
        if char.isdigit():
            digits += char
        elif digits:
            break
    try:
        return int(digits) if digits else None
    except ValueError:
        return None


def analyze(data: dict[str, Any], ctx: Context) -> list[Check]:
    checks: list[Check] = []
    disks = data.get("disks") or []
    if not disks:
        return [
            Check(
                id="storage.detected",
                component=ID,
                title="Discos detectados",
                status=Status.FAIL,
                severity=Severity.HIGH,
                evidence="No se detecto ningun disco en el sistema.",
                recommendation="Revisar conexion SATA/NVMe y el log del kernel.",
            )
        ]

    summary = "; ".join(
        f"{d['name']} {d.get('size_human', '?')} ({d.get('kind', '?')})" for d in disks
    )
    checks.append(
        Check(
            id="storage.detected",
            component=ID,
            title="Discos detectados",
            status=Status.OK,
            severity=Severity.INFO,
            evidence=summary,
        )
    )

    for disk in disks:
        name = disk["name"]
        checks.extend(_disk_checks(disk, ctx))

    dmesg = data.get("dmesg")
    if dmesg is None:
        checks.append(
            Check(
                id="storage.io_errors",
                component=ID,
                title="Errores de E/S en el log",
                status=Status.UNAVAILABLE,
                severity=Severity.HIGH,
                requires_root=True,
                evidence="No se pudo leer el log del kernel.",
                recommendation="Ejecutar con sudo para revisar errores de disco.",
            )
        )
    else:
        found = find_any(dmesg, _IO_PATTERNS)
        checks.append(
            Check(
                id="storage.io_errors",
                component=ID,
                title="Errores de E/S en el log",
                status=Status.FAIL if found else Status.OK,
                severity=Severity.HIGH if found else Severity.MEDIUM,
                evidence=(
                    f"{len(found)} coincidencia(s): {found[0][:180]}"
                    if found
                    else f"Sin errores de E/S en {ctx.dmesg_source}."
                ),
                recommendation="Revisar cableado y salud del disco; hacer copia de seguridad." if found else "",
                data={"matches": found[:10]},
            )
        )

    checks.append(
        Check(
            id="storage.surface_scan",
            component=ID,
            title="Escaneo de superficie",
            status=Status.SKIP,
            severity=Severity.LOW,
            evidence="No se ejecuta en modo solo lectura.",
            recommendation="Para certificar sectores, usar badblocks -sv o la prueba larga de smartctl de forma programada.",
        )
    )
    return checks


def _disk_checks(disk: dict[str, Any], ctx: Context) -> list[Check]:
    name = disk["name"]
    checks: list[Check] = []
    model = disk.get("model") or ""
    if not model and disk.get("mmc"):
        model = disk["mmc"].get("name") or ""
    kind = disk.get("kind", "?")
    mounts = disk.get("mounts") or []
    checks.append(
        Check(
            id=f"storage.info.{name}",
            component=ID,
            title=f"Disco {name}",
            status=Status.OK,
            severity=Severity.INFO,
            evidence=(
                f"{kind.upper()} {disk.get('size_human', '?')} | {model or 'modelo desconocido'}"
                f"{' | montado en ' + ', '.join(mounts) if mounts else ''}"
            ),
            data={"disk": {k: v for k, v in disk.items() if k != "smart"}},
        )
    )

    if kind in ("emmc", "sd"):
        checks.extend(_mmc_checks(disk, ctx))
    else:
        checks.extend(_smart_checks(disk, ctx))
    return checks


def _mmc_checks(disk: dict[str, Any], ctx: Context) -> list[Check]:
    name = disk["name"]
    mmc = disk.get("mmc") or {}
    checks: list[Check] = []
    kind = disk.get("kind")

    if not mmc:
        checks.append(
            Check(
                id=f"storage.health.{name}",
                component=ID,
                title=f"Salud de {name}",
                status=Status.UNAVAILABLE,
                severity=Severity.MEDIUM,
                evidence="No se pudieron leer los atributos MMC.",
            )
        )
        return checks

    if kind == "sd":
        checks.append(
            Check(
                id=f"storage.health.{name}",
                component=ID,
                title=f"Salud de {name}",
                status=Status.SKIP,
                severity=Severity.LOW,
                evidence=f"Tarjeta SD {mmc.get('name') or ''} sin registro de desgaste estandar.",
                recommendation="Para certificar la tarjeta, llenarla y verificar los datos (f3).",
            )
        )
        return checks

    pre_eol = mmc.get("pre_eol_info")
    estimates = mmc.get("life_time") or []
    worst = max(estimates) if estimates else None

    if pre_eol == 0x03 or (worst is not None and worst >= 0x0B):
        status, severity = Status.FAIL, Severity.CRITICAL
    elif pre_eol == 0x02 or (worst is not None and worst >= 0x09):
        status, severity = Status.WARN, Severity.HIGH
    elif pre_eol is None and not estimates:
        status, severity = Status.UNAVAILABLE, Severity.MEDIUM
    else:
        status, severity = Status.OK, Severity.HIGH

    used_pct = None
    if worst is not None and 0x01 <= worst <= 0x0A:
        used_pct = (worst - 1) * 10
    life_text = ""
    if used_pct is not None:
        life_text = f" ({used_pct}-{used_pct + 10}% de vida consumida)"
    elif worst == 0x0B:
        life_text = " (vida util superada)"
    pre_eol_text = f"0x{pre_eol:02x}" if isinstance(pre_eol, int) else "no expuesto"

    checks.append(
        Check(
            id=f"storage.health.{name}",
            component=ID,
            title=f"Salud eMMC {name}",
            status=status,
            severity=severity,
            evidence=(
                f"pre_eol_info={pre_eol_text} | life_time={estimates or '?'}"
                f"{life_text}"
                f" | {mmc.get('name') or ''} {mmc.get('date') or ''}"
            ),
            recommendation=(
                "El almacenamiento esta al final de su vida util: clonar y sustituir."
                if status == Status.FAIL
                else "Planificar sustitucion del almacenamiento."
                if status == Status.WARN
                else ""
            ),
            data={"mmc": mmc},
        )
    )

    checks.append(
        Check(
            id=f"storage.power_on.{name}",
            component=ID,
            title=f"Antiguedad de {name}",
            status=Status.OK,
            severity=Severity.INFO,
            evidence=f"Fabricado {mmc.get('date') or '?'} | firmware {mmc.get('fwrev') or '?'}",
        )
    )
    return checks


def _smart_checks(disk: dict[str, Any], ctx: Context) -> list[Check]:
    name = disk["name"]
    smart = disk.get("smart") or {}
    checks: list[Check] = []

    if not smart.get("ok"):
        requires_root = bool(smart.get("requires_root"))
        missing = bool(smart.get("missing"))
        checks.append(
            Check(
                id=f"storage.health.{name}",
                component=ID,
                title=f"Salud SMART de {name}",
                status=Status.UNAVAILABLE,
                severity=Severity.HIGH,
                requires_root=requires_root,
                evidence=(
                    "smartctl no esta instalado."
                    if missing
                    else f"No se pudo leer SMART: {smart.get('error') or 'sin datos'}"
                ),
                recommendation=(
                    "Instalar smartmontools."
                    if missing
                    else "Ejecutar con sudo para acceder a SMART."
                    if requires_root
                    else "Revisar si el disco soporta SMART."
                ),
            )
        )
        return checks

    passed = smart.get("passed")
    if passed is False:
        checks.append(
            Check(
                id=f"storage.smart_status.{name}",
                component=ID,
                title=f"SMART de {name}",
                status=Status.FAIL,
                severity=Severity.CRITICAL,
                evidence="smartctl indica que el disco ha fallado su autoevaluacion.",
                recommendation="Sustituir el disco de inmediato y copiar los datos.",
            )
        )
    else:
        checks.append(
            Check(
                id=f"storage.smart_status.{name}",
                component=ID,
                title=f"SMART de {name}",
                status=Status.OK,
                severity=Severity.HIGH,
                evidence=f"Autoevaluacion SMART: {'correcta' if passed else 'no disponible'}.",
            )
        )

    attrs = smart.get("attributes") or {}
    nvme = smart.get("nvme") or {}

    realloc = _raw(attrs, "reallocated")
    if realloc is not None and realloc > 0:
        fail_at = int(ctx.profile_get("thresholds.disk_realloc_fail", 10))
        warn_at = int(ctx.profile_get("thresholds.disk_realloc_warn", 1))
        checks.append(
            Check(
                id=f"storage.reallocated.{name}",
                component=ID,
                title=f"Sectores reasignados en {name}",
                status=Status.FAIL if realloc >= fail_at else Status.WARN,
                severity=(
                    Severity.HIGH
                    if realloc >= fail_at
                    else Severity.MEDIUM if realloc >= warn_at else Severity.LOW
                ),
                evidence=f"{realloc} sector(es) reasignados (aviso {warn_at}, fallo {fail_at}).",
                recommendation="Hacer copia de seguridad y vigilar el disco." if realloc < fail_at else "Sustituir el disco.",
            )
        )

    pending = _raw(attrs, "pending")
    if pending:
        checks.append(
            Check(
                id=f"storage.pending.{name}",
                component=ID,
                title=f"Sectores pendientes en {name}",
                status=Status.FAIL,
                severity=Severity.HIGH,
                evidence=f"{pending} sector(es) pendientes de reasignacion.",
                recommendation="Copia de seguridad inmediata; el disco esta degradado.",
            )
        )

    uncorrect = _raw(attrs, "uncorrectable")
    if uncorrect:
        checks.append(
            Check(
                id=f"storage.uncorrectable.{name}",
                component=ID,
                title=f"Sectores no corregibles en {name}",
                status=Status.FAIL,
                severity=Severity.HIGH,
                evidence=f"{uncorrect} sector(es) no corregibles.",
                recommendation="Sustituir el disco.",
            )
        )

    crc = _raw(attrs, "crc")
    if crc and crc >= int(ctx.profile_get("thresholds.disk_crc_warn", 1)):
        checks.append(
            Check(
                id=f"storage.crc.{name}",
                component=ID,
                title=f"Errores CRC en {name}",
                status=Status.WARN,
                severity=Severity.LOW,
                evidence=f"{crc} error(es) CRC de interfaz.",
                recommendation="Revisar cable SATA o conexion del disco.",
            )
        )

    media_errors = nvme.get("media_errors")
    if media_errors:
        checks.append(
            Check(
                id=f"storage.media_errors.{name}",
                component=ID,
                title=f"Errores de media en {name}",
                status=Status.FAIL,
                severity=Severity.HIGH,
                evidence=f"{media_errors} error(es) de media en el log NVMe.",
                recommendation="Copia de seguridad y sustituir el disco.",
            )
        )

    # ATA 177 (Wear_Leveling_Count) es un recuento de borrados, no un
    # porcentaje de vida restante. Solo 233 y el log NVMe lo expresan.
    leveling = attrs.get("wear_leveling") or {}
    if leveling:
        checks.append(
            Check(
                id=f"storage.wear_leveling.{name}",
                component=ID,
                title=f"Nivelacion de desgaste de {name}",
                status=Status.OK,
                severity=Severity.INFO,
                evidence=(
                    f"Wear_Leveling_Count: valor normalizado {leveling.get('value')}, "
                    f"recuento raw {leveling.get('raw')}."
                ),
            )
        )

    media_wearout = attrs.get("media_wearout") or {}
    used = nvme.get("percentage_used")
    if used is None and isinstance(media_wearout.get("value"), int):
        used = max(0, min(100, 100 - media_wearout["value"]))
    if used is not None and used >= 80:
        checks.append(
            Check(
                id=f"storage.wear.{name}",
                component=ID,
                title=f"Desgaste de {name}",
                status=Status.FAIL if used >= 95 else Status.WARN,
                severity=Severity.HIGH if used >= 95 else Severity.MEDIUM,
                evidence=f"{used}% de vida util consumida.",
                recommendation="Planificar sustitucion." if used < 95 else "Sustituir el disco.",
            )
        )

    spare = nvme.get("available_spare")
    threshold = nvme.get("available_spare_threshold")
    if spare is not None and threshold is not None and spare < threshold:
        checks.append(
            Check(
                id=f"storage.spare.{name}",
                component=ID,
                title=f"Spare NVMe bajo en {name}",
                status=Status.FAIL,
                severity=Severity.HIGH,
                evidence=f"Spare disponible {spare}% (umbral {threshold}%).",
                recommendation="Sustituir el disco.",
            )
        )

    temp = smart.get("temperature_c")
    if temp is not None:
        warn = float(ctx.profile_get("thresholds.disk_temp_warn", 60))
        fail = float(ctx.profile_get("thresholds.disk_temp_fail", 70))
        checks.append(
            Check(
                id=f"storage.temperature.{name}",
                component=ID,
                title=f"Temperatura de {name}",
                status=Status.FAIL if temp >= fail else Status.WARN if temp >= warn else Status.OK,
                severity=Severity.HIGH if temp >= fail else Severity.MEDIUM if temp >= warn else Severity.LOW,
                evidence=f"{temp} C (aviso {warn:.0f} C, fallo {fail:.0f} C).",
                recommendation="Mejorar ventilacion." if temp >= warn else "",
            )
        )

    hours = smart.get("power_on_hours")
    if hours is not None:
        checks.append(
            Check(
                id=f"storage.power_on.{name}",
                component=ID,
                title=f"Horas de uso de {name}",
                status=Status.OK,
                severity=Severity.INFO,
                evidence=f"{hours} horas encendido.",
            )
        )
    return checks


def _raw(attrs: dict[str, Any], key: str) -> int | None:
    entry = attrs.get(key)
    if not entry:
        return None
    value = entry.get("raw")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        return _leading_int(value)
    return None
