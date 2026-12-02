from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..core.context import Context
from ..core.models import Check, Severity, Status
from ..core.utils import find_any, read_int, read_lines, read_text

ID = "memory"
TITLE = "Memoria RAM"

_EDAC_PATTERNS = [
    r"EDAC.*(?:error|Error)",
    r"Memory failure",
    r"Bad page",
    r"corrupted memory",
    r"Uncorrected error",
    r"UE .*DIMM",
]


def collect(ctx: Context) -> dict[str, Any]:
    data: dict[str, Any] = {}
    data["meminfo"] = _parse_meminfo()
    data["edac"] = _read_edac()
    data["offline_pages"] = {
        "hard": read_lines("/sys/devices/system/memory/hard_offline_page"),
        "soft": read_lines("/sys/devices/system/memory/soft_offline_page"),
    }
    data["dmesg"] = ctx.dmesg()

    if ctx.root:
        result = ctx.run(["dmidecode", "-t", "memory"], timeout=10)
        if result.ok:
            data["dmidecode"] = _parse_dmidecode_memory(result.out)
    return data


def _parse_meminfo() -> dict[str, int]:
    values: dict[str, int] = {}
    raw = read_text("/proc/meminfo") or ""
    for line in raw.splitlines():
        if ":" not in line:
            continue
        key, rest = line.split(":", 1)
        parts = rest.strip().split()
        if not parts:
            continue
        try:
            values[key] = int(parts[0])
        except ValueError:
            continue
    return values


def _read_edac() -> dict[str, Any]:
    root = Path("/sys/devices/system/edac/mc")
    controllers: list[dict[str, Any]] = []
    for mc in sorted(root.glob("mc*")):
        entry: dict[str, Any] = {
            "name": mc.name,
            "ce_count": read_int(mc / "ce_count"),
            "ue_count": read_int(mc / "ue_count"),
            "dimms": [],
        }
        for dimm in sorted(mc.glob("dimm*")):
            entry["dimms"].append(
                {
                    "label": read_text(dimm / "dimm_label") or dimm.name,
                    "size_mb": read_int(dimm / "dimm_size"),
                    "ce_count": read_int(dimm / "dimm_ce_count"),
                    "ue_count": read_int(dimm / "dimm_ue_count"),
                }
            )
        controllers.append(entry)
    return {"controllers": controllers}


def _parse_dmidecode_memory(raw: str) -> list[dict[str, str]]:
    modules: list[dict[str, str]] = []
    current: dict[str, str] = {}
    for line in raw.splitlines():
        stripped = line.strip()
        if stripped.startswith("Memory Device"):
            if current:
                modules.append(current)
            current = {}
            continue
        if ":" in stripped:
            key, value = stripped.split(":", 1)
            current[key.strip()] = value.strip()
    if current:
        modules.append(current)
    return [
        {
            "size": m.get("Size", "?"),
            "type": m.get("Type", "?"),
            "speed": m.get("Speed", "?"),
            "manufacturer": m.get("Manufacturer", "?"),
            "part": m.get("Part Number", "?"),
        }
        for m in modules
        if m.get("Size") and "No Module" not in m.get("Size", "")
    ]


def analyze(data: dict[str, Any], ctx: Context) -> list[Check]:
    checks: list[Check] = []
    meminfo = data.get("meminfo") or {}
    total_kb = meminfo.get("MemTotal", 0)
    available_kb = meminfo.get("MemAvailable", 0)
    total_gib = total_kb / 1024 / 1024
    available_gib = available_kb / 1024 / 1024

    checks.append(
        Check(
            id="memory.info",
            component=ID,
            title="Memoria instalada",
            status=Status.OK,
            severity=Severity.INFO,
            evidence=f"Total {total_gib:.1f} GiB | disponible {available_gib:.1f} GiB",
        )
    )

    if total_kb > 0:
        pct = available_kb / total_kb * 100
        warn_pct = float(ctx.profile_get("thresholds.ram_available_warn_pct", 5))
        checks.append(
            Check(
                id="memory.available",
                component=ID,
                title="Memoria disponible",
                status=Status.WARN if pct < warn_pct else Status.OK,
                severity=Severity.MEDIUM if pct < warn_pct else Severity.LOW,
                evidence=f"{pct:.1f}% disponible (umbral {warn_pct:.0f}%).",
                recommendation=(
                    "Cerrar procesos o ampliar RAM si el equipo se ralentiza."
                    if pct < warn_pct
                    else ""
                ),
            )
        )

    controllers = (data.get("edac") or {}).get("controllers") or []
    if not controllers:
        checks.append(
            Check(
                id="memory.ecc",
                component=ID,
                title="Errores ECC",
                status=Status.SKIP,
                severity=Severity.LOW,
                evidence="Sin controladora EDAC: la plataforma no expone memoria ECC o no la soporta.",
                recommendation="Para un test exhaustivo de RAM, usar memtest86+ desde un USB de arranque.",
            )
        )
    else:
        ce = sum(int(c.get("ce_count") or 0) for c in controllers)
        ue = sum(int(c.get("ue_count") or 0) for c in controllers)
        if ue > 0:
            checks.append(
                Check(
                    id="memory.ecc",
                    component=ID,
                    title="Errores ECC no corregidos",
                    status=Status.FAIL,
                    severity=Severity.CRITICAL,
                    evidence=f"{ue} error(es) no corregido(s) en EDAC.",
                    recommendation="Sustituir el modulo de memoria afectado; riesgo de corrupcion de datos.",
                    data={"ce": ce, "ue": ue, "controllers": controllers},
                )
            )
        elif ce > 0:
            checks.append(
                Check(
                    id="memory.ecc",
                    component=ID,
                    title="Errores ECC corregidos",
                    status=Status.WARN,
                    severity=Severity.HIGH,
                    evidence=f"{ce} error(es) corregido(s) en EDAC.",
                    recommendation="Vigilar el modulo; si aumentan, sustituirlo.",
                    data={"ce": ce, "ue": ue, "controllers": controllers},
                )
            )
        else:
            checks.append(
                Check(
                    id="memory.ecc",
                    component=ID,
                    title="Errores ECC",
                    status=Status.OK,
                    severity=Severity.HIGH,
                    evidence="Sin errores ECC registrados.",
                    data={"ce": 0, "ue": 0, "controllers": controllers},
                )
            )

    offline = data.get("offline_pages") or {}
    hard = offline.get("hard") or []
    soft = offline.get("soft") or []
    if hard:
        checks.append(
            Check(
                id="memory.offline_pages",
                component=ID,
                title="Paginas de memoria aisladas",
                status=Status.FAIL,
                severity=Severity.HIGH,
                evidence=f"{len(hard)} pagina(s) con fallo permanente aisladas por el kernel.",
                recommendation="La RAM tiene celdas defectuosas: ejecutar memtest86+ y sustituir el modulo.",
                data={"hard": hard[:20], "soft": soft[:20]},
            )
        )
    elif soft:
        checks.append(
            Check(
                id="memory.offline_pages",
                component=ID,
                title="Paginas de memoria aisladas",
                status=Status.WARN,
                severity=Severity.MEDIUM,
                evidence=f"{len(soft)} pagina(s) aisladas de forma recuperable.",
                recommendation="Vigilar; si aparecen fallos permanentes, sustituir la RAM.",
                data={"hard": [], "soft": soft[:20]},
            )
        )
    else:
        checks.append(
            Check(
                id="memory.offline_pages",
                component=ID,
                title="Paginas de memoria aisladas",
                status=Status.OK,
                severity=Severity.MEDIUM,
                evidence="Sin paginas de memoria aisladas.",
            )
        )

    dmesg = data.get("dmesg")
    if dmesg is None:
        checks.append(
            Check(
                id="memory.dmesg",
                component=ID,
                title="Errores de memoria en el log",
                status=Status.UNAVAILABLE,
                severity=Severity.HIGH,
                requires_root=True,
                evidence="No se pudo leer el log del kernel.",
                recommendation="Ejecutar con sudo para revisar errores de memoria.",
            )
        )
    else:
        found = find_any(dmesg, _EDAC_PATTERNS)
        checks.append(
            Check(
                id="memory.dmesg",
                component=ID,
                title="Errores de memoria en el log",
                status=Status.FAIL if found else Status.OK,
                severity=Severity.HIGH if found else Severity.MEDIUM,
                evidence=(
                    f"{len(found)} coincidencia(s): {found[0][:180]}"
                    if found
                    else f"Sin errores de memoria en {ctx.dmesg_source}."
                ),
                recommendation="Ejecutar memtest86+ y revisar modulos." if found else "",
            )
        )

    modules = data.get("dmidecode")
    if modules:
        detail = "; ".join(
            f"{m['size']} {m['type']} {m['speed']} ({m['manufacturer']})" for m in modules
        )
        checks.append(
            Check(
                id="memory.modules",
                component=ID,
                title="Modulos instalados",
                status=Status.OK,
                severity=Severity.INFO,
                evidence=detail,
                data={"modules": modules},
            )
        )
    else:
        checks.append(
            Check(
                id="memory.modules",
                component=ID,
                title="Modulos instalados",
                status=Status.UNAVAILABLE,
                severity=Severity.INFO,
                requires_root=True,
                evidence="dmidecode no disponible sin root.",
                recommendation="Ejecutar con sudo para listar modelo y velocidad de los modulos.",
            )
        )
    return checks
