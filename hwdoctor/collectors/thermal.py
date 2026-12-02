from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.context import Context
from ..core.models import Check, Severity, Status
from ..core.utils import read_int, read_text

ID = "thermal"
TITLE = "Temperatura y ventiladores"


def collect(ctx: Context) -> dict[str, Any]:
    data: dict[str, Any] = {
        "hwmon": _read_hwmon(),
        "zones": _read_zones(),
        "dmesg": ctx.dmesg(),
    }
    return data


def _read_hwmon() -> list[dict[str, Any]]:
    chips: list[dict[str, Any]] = []
    for hwmon in sorted(Path("/sys/class/hwmon").glob("hwmon*")):
        name = read_text(hwmon / "name") or hwmon.name
        temps: list[dict[str, Any]] = []
        for temp_input in sorted(hwmon.glob("temp*_input")):
            value = read_int(temp_input)
            if value is None:
                continue
            stem = temp_input.name.replace("_input", "")
            temps.append(
                {
                    "label": read_text(hwmon / f"{stem}_label") or stem,
                    "temp_c": value / 1000.0,
                    "max_c": _scaled(read_int(hwmon / f"{stem}_max")),
                    "crit_c": _scaled(read_int(hwmon / f"{stem}_crit")),
                }
            )
        fans: list[dict[str, Any]] = []
        for fan_input in sorted(hwmon.glob("fan*_input")):
            value = read_int(fan_input)
            if value is None:
                continue
            stem = fan_input.name.replace("_input", "")
            fans.append(
                {
                    "label": read_text(hwmon / f"{stem}_label") or stem,
                    "rpm": value,
                    "min_rpm": read_int(hwmon / f"{stem}_min"),
                }
            )
        if temps or fans:
            chips.append({"chip": name, "temps": temps, "fans": fans})
    return chips


def _read_zones() -> list[dict[str, Any]]:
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


def _scaled(value: int | None) -> float | None:
    return value / 1000.0 if value is not None else None


def analyze(data: dict[str, Any], ctx: Context) -> list[Check]:
    chips = data.get("hwmon") or []
    zones = data.get("zones") or []
    temps: list[dict[str, Any]] = []
    for chip in chips:
        for temp in chip["temps"]:
            temps.append({**temp, "chip": chip["chip"]})
    for zone in zones:
        temps.append(
            {
                "label": zone["type"],
                "temp_c": zone["temp_c"],
                "max_c": None,
                "crit_c": None,
                "chip": "thermal_zone",
            }
        )

    if not temps:
        return [
            Check(
                id="thermal.sensors",
                component=ID,
                title="Sensores termicos",
                status=Status.UNAVAILABLE,
                severity=Severity.MEDIUM,
                evidence="No se encontraron sensores de temperatura.",
                recommendation="Cargar lm_sensors y los modulos del chip.",
            )
        ]

    checks: list[Check] = []
    hottest = max(temps, key=lambda t: t["temp_c"])
    checks.append(
        Check(
            id="thermal.sensors",
            component=ID,
            title="Sensores termicos",
            status=Status.OK,
            severity=Severity.INFO,
            evidence=(
                f"{len(temps)} sensor(es) | mas caliente: {hottest['label']} "
                f"({hottest['chip']}) {hottest['temp_c']:.1f} C"
            ),
            data={"sensors": temps},
        )
    )

    over_crit = [t for t in temps if t.get("crit_c") and t["temp_c"] >= t["crit_c"]]
    over_max = [
        t
        for t in temps
        if t.get("max_c") and t["temp_c"] >= t["max_c"] and t not in over_crit
    ]
    if over_crit:
        checks.append(
            Check(
                id="thermal.limits",
                component=ID,
                title="Limites termicos",
                status=Status.FAIL,
                severity=Severity.CRITICAL,
                evidence=f"{over_crit[0]['label']} a {over_crit[0]['temp_c']:.1f} C (critico {over_crit[0]['crit_c']:.0f} C).",
                recommendation="Apagar el equipo y revisar refrigeracion.",
            )
        )
    elif over_max:
        checks.append(
            Check(
                id="thermal.limits",
                component=ID,
                title="Limites termicos",
                status=Status.WARN,
                severity=Severity.HIGH,
                evidence=f"{over_max[0]['label']} a {over_max[0]['temp_c']:.1f} C (maximo {over_max[0]['max_c']:.0f} C).",
                recommendation="Limpiar ventilador y revisar flujo de aire.",
            )
        )
    else:
        checks.append(
            Check(
                id="thermal.limits",
                component=ID,
                title="Limites termicos",
                status=Status.OK,
                severity=Severity.MEDIUM,
                evidence="Ningun sensor supera su limite configurado.",
            )
        )

    fans = [fan for chip in chips for fan in chip["fans"]]
    expect_fan = bool(ctx.profile_get("thresholds.expect_fan", True))
    if not fans:
        checks.append(
            Check(
                id="thermal.fans",
                component=ID,
                title="Ventiladores",
                status=Status.SKIP,
                severity=Severity.LOW,
                evidence="No se detectan ventiladores (diseno fanless o sensores no expuestos).",
            )
        )
    elif not expect_fan:
        checks.append(
            Check(
                id="thermal.fans",
                component=ID,
                title="Ventiladores",
                status=Status.OK,
                severity=Severity.LOW,
                evidence=f"Perfil sin ventilador; {len(fans)} sensor(es) presentes (ignorados).",
                data={"fans": fans},
            )
        )
    else:
        spinning = [f for f in fans if f["rpm"] and f["rpm"] > 0]
        threshold_temp = float(ctx.profile_get("thresholds.fan_check_temp_c", 60))
        min_rpm = int(ctx.profile_get("thresholds.fan_min_rpm", 200))
        slow = [f for f in fans if 0 < (f["rpm"] or 0) < min_rpm]
        if hottest["temp_c"] >= threshold_temp and not spinning:
            checks.append(
                Check(
                    id="thermal.fans",
                    component=ID,
                    title="Ventiladores",
                    status=Status.WARN,
                    severity=Severity.HIGH,
                    evidence=f"Temperatura {hottest['temp_c']:.1f} C con todos los ventiladores a 0 RPM.",
                    recommendation="Revisar conexion del ventilador o su controlador.",
                    data={"fans": fans},
                )
            )
        elif hottest["temp_c"] >= threshold_temp and slow:
            checks.append(
                Check(
                    id="thermal.fans",
                    component=ID,
                    title="Ventiladores",
                    status=Status.WARN,
                    severity=Severity.HIGH,
                    evidence=(
                        f"Temperatura {hottest['temp_c']:.1f} C con "
                        f"{len(slow)} ventilador(es) por debajo de {min_rpm} RPM: "
                        + "; ".join(f"{f['label']}={f['rpm']} RPM" for f in slow)
                    ),
                    recommendation="Revisar el ventilador, su controlador y la acumulacion de polvo.",
                    data={"fans": fans},
                )
            )
        else:
            checks.append(
                Check(
                    id="thermal.fans",
                    component=ID,
                    title="Ventiladores",
                    status=Status.OK,
                    severity=Severity.MEDIUM,
                    evidence="; ".join(f"{f['label']}={f['rpm']} RPM" for f in fans),
                    data={"fans": fans},
                )
            )
    return checks
