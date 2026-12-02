from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.context import Context
from ..core.models import Check, Severity, Status
from ..core.utils import find_any, read_int, read_text, safe_json

ID = "cpu"
TITLE = "CPU y microcodigo"

_MCE_PATTERNS = [
    r"Machine Check",
    r"mce: \[Hardware Error\]",
    r"Hardware Error",
    r"CPU \d+: Machine Check",
    r"Uncorrected error",
]
_THROTTLE_PATTERNS = [
    r"CPU\d*: Core temperature above threshold",
    r"thermal throttling",
    r"package power limit",
    r"cpu clock throttled",
]
_MICROCODE_PATTERNS = [r"microcode:.*(failed|error|invalid)"]


def collect(ctx: Context) -> dict[str, Any]:
    data: dict[str, Any] = {}
    result = ctx.run(["lscpu", "-J"], timeout=8)
    parsed = safe_json(result.out) if result.ok else None
    if parsed:
        data["lscpu"] = parsed

    data["proc_cpuinfo"] = read_text("/proc/cpuinfo") or ""
    data["loadavg"] = read_text("/proc/loadavg") or ""

    cpus: list[dict[str, Any]] = []
    for cpu_dir in sorted(Path("/sys/devices/system/cpu").glob("cpu[0-9]*")):
        cpufreq = cpu_dir / "cpufreq"
        entry = {
            "cpu": cpu_dir.name,
            "online": read_int(cpu_dir / "online"),
            "cur_khz": read_int(cpufreq / "scaling_cur_freq"),
            "max_khz": read_int(cpufreq / "cpuinfo_max_freq"),
            "min_khz": read_int(cpufreq / "cpuinfo_min_freq"),
            "governor": read_text(cpufreq / "scaling_governor"),
        }
        cpus.append(entry)
    data["cpus"] = cpus

    data["microcode"] = read_text("/sys/devices/system/cpu/cpu0/microcode/version") or ""
    data["thermal_zones"] = _read_thermal_zones()
    data["hwmon_temps"] = _read_cpu_hwmon()
    data["dmesg"] = ctx.dmesg()
    return data


def _read_thermal_zones() -> list[dict[str, Any]]:
    from pathlib import Path

    zones: list[dict[str, Any]] = []
    for zone in sorted(Path("/sys/class/thermal").glob("thermal_zone*")):
        temp = read_int(zone / "temp")
        if temp is None:
            continue
        zones.append(
            {
                "zone": zone.name,
                "type": read_text(zone / "type") or "?",
                "temp_c": temp / 1000.0,
            }
        )
    return zones


def _read_cpu_hwmon() -> list[dict[str, Any]]:
    from pathlib import Path

    sensors: list[dict[str, Any]] = []
    cpu_chips = {"k10temp", "coretemp", "zenpower", "cpu_thermal"}
    for hwmon in sorted(Path("/sys/class/hwmon").glob("hwmon*")):
        name = read_text(hwmon / "name") or ""
        if name not in cpu_chips:
            continue
        for temp_input in sorted(hwmon.glob("temp*_input")):
            value = read_int(temp_input)
            if value is None:
                continue
            label = read_text(temp_input.with_name(temp_input.name.replace("_input", "_label")))
            sensors.append(
                {
                    "chip": name,
                    "label": label or temp_input.stem,
                    "temp_c": value / 1000.0,
                }
            )
    return sensors


def _lscpu_dict(data: dict[str, Any]) -> dict[str, str]:
    parsed = data.get("lscpu")
    if not parsed:
        return {}
    items = parsed.get("lscpu") if isinstance(parsed, dict) else None
    if not isinstance(items, list):
        return {}
    out: dict[str, str] = {}
    for item in items:
        if isinstance(item, dict) and "field" in item:
            out[str(item["field"]).rstrip(":").strip()] = str(item.get("data", "")).strip()
    return out


def _cpu_model(data: dict[str, Any]) -> str:
    info = _lscpu_dict(data)
    for key in ("Model name", "Nombre del modelo"):
        if info.get(key):
            return info[key]
    for line in (data.get("proc_cpuinfo") or "").splitlines():
        if line.lower().startswith(("model name", "modelo")):
            return line.split(":", 1)[-1].strip()
    return "CPU desconocida"


def analyze(data: dict[str, Any], ctx: Context) -> list[Check]:
    checks: list[Check] = []
    info = _lscpu_dict(data)
    model = _cpu_model(data)
    cores = info.get("CPU(s)") or str(len(data.get("cpus") or []))
    checks.append(
        Check(
            id="cpu.info",
            component=ID,
            title="Procesador",
            status=Status.OK,
            severity=Severity.INFO,
            evidence=f"{model} | {cores} CPU(s) | microcodigo {data.get('microcode') or '?'}",
            data={"model": model, "cpus": data.get("cpus", [])},
        )
    )

    temps = [z["temp_c"] for z in data.get("thermal_zones", []) if "cpu" in z["type"].lower()]
    temps += [s["temp_c"] for s in data.get("hwmon_temps", [])]
    if not temps:
        temps = [z["temp_c"] for z in data.get("thermal_zones", [])]
    if temps:
        hottest = max(temps)
        warn = float(ctx.profile_get("thresholds.cpu_temp_warn", 85))
        fail = float(ctx.profile_get("thresholds.cpu_temp_fail", 100))
        if hottest >= fail:
            status, severity = Status.FAIL, Severity.HIGH
        elif hottest >= warn:
            status, severity = Status.WARN, Severity.MEDIUM
        else:
            status, severity = Status.OK, Severity.LOW
        checks.append(
            Check(
                id="cpu.temperature",
                component=ID,
                title="Temperatura de CPU",
                status=status,
                severity=severity,
                evidence=f"Maxima {hottest:.1f} C (umbral aviso {warn:.0f} C, fallo {fail:.0f} C).",
                recommendation=(
                    "Limpiar ventilacion y revisar pasta termica."
                    if status != Status.OK
                    else ""
                ),
            )
        )
    else:
        checks.append(
            Check(
                id="cpu.temperature",
                component=ID,
                title="Temperatura de CPU",
                status=Status.UNAVAILABLE,
                severity=Severity.MEDIUM,
                evidence="No hay sensores de temperatura de CPU accesibles.",
                recommendation="Cargar el modulo del sensor correspondiente (k10temp/coretemp).",
            )
        )

    dmesg = data.get("dmesg")
    if dmesg is None:
        checks.append(
            Check(
                id="cpu.mce",
                component=ID,
                title="Errores de maquina (MCE)",
                status=Status.UNAVAILABLE,
                severity=Severity.HIGH,
                requires_root=True,
                evidence="No se pudo leer el log del kernel (dmesg restringido y journalctl no disponible).",
                recommendation="Ejecutar con sudo para revisar MCE y errores de hardware.",
            )
        )
    else:
        mce = find_any(dmesg, _MCE_PATTERNS)
        if mce:
            checks.append(
                Check(
                    id="cpu.mce",
                    component=ID,
                    title="Errores de maquina (MCE)",
                    status=Status.FAIL,
                    severity=Severity.CRITICAL,
                    evidence=f"{len(mce)} coincidencia(s): {mce[0][:180]}",
                    recommendation="Revisar CPU/placa; un MCE no corregido suele indicar hardware defectuoso.",
                )
            )
        else:
            checks.append(
                Check(
                    id="cpu.mce",
                    component=ID,
                    title="Errores de maquina (MCE)",
                    status=Status.OK,
                    severity=Severity.MEDIUM,
                    evidence=f"Sin MCE en el log del kernel actual ({ctx.dmesg_source}).",
                )
            )

        throttles = find_any(dmesg, _THROTTLE_PATTERNS)
        checks.append(
            Check(
                id="cpu.throttling",
                component=ID,
                title="Throttling termico",
                status=Status.WARN if throttles else Status.OK,
                severity=Severity.LOW if throttles else Severity.INFO,
                evidence=(
                    f"{len(throttles)} evento(s) de throttling: {throttles[0][:160]}"
                    if throttles
                    else "Sin eventos de throttling en el log actual."
                ),
                recommendation="Limpiar el sistema de refrigeracion." if throttles else "",
            )
        )

        microcode_errors = find_any(dmesg, _MICROCODE_PATTERNS)
        if microcode_errors:
            checks.append(
                Check(
                    id="cpu.microcode",
                    component=ID,
                    title="Carga de microcodigo",
                    status=Status.WARN,
                    severity=Severity.LOW,
                    evidence=microcode_errors[0][:180],
                    recommendation="Actualizar el paquete de microcodigo de la distribucion.",
                )
            )

    microcode = (data.get("microcode") or "").strip()
    if not microcode or microcode in ("0x0", "0"):
        checks.append(
            Check(
                id="cpu.microcode_version",
                component=ID,
                title="Version de microcodigo",
                status=Status.WARN,
                severity=Severity.LOW,
                evidence=f"Microcodigo no disponible o nulo ({microcode or 'sin dato'}).",
                recommendation="Instalar/actualizar el microcodigo del fabricante (amd-ucode/intel-ucode).",
            )
        )

    load = data.get("loadavg") or ""
    if load:
        checks.append(
            Check(
                id="cpu.load",
                component=ID,
                title="Carga del sistema",
                status=Status.OK,
                severity=Severity.INFO,
                evidence=f"loadavg: {load}",
            )
        )
    return checks
