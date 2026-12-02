from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.context import Context
from ..core.models import Check, Severity, Status
from ..core.utils import read_int, read_text

ID = "battery"
TITLE = "Bateria y carga"

_ATTRS = [
    "status",
    "capacity",
    "energy_full",
    "energy_full_design",
    "charge_full",
    "charge_full_design",
    "voltage_now",
    "cycle_count",
    "technology",
    "manufacturer",
    "model_name",
    "serial_number",
    "power_now",
    "current_now",
]


def collect(ctx: Context) -> dict[str, Any]:
    batteries: list[dict[str, Any]] = []
    ac_online: bool | None = None
    for supply in sorted(Path("/sys/class/power_supply").glob("*")):
        kind = (read_text(supply / "type") or "").strip()
        if kind == "Battery":
            entry: dict[str, Any] = {"name": supply.name}
            for attr in _ATTRS:
                raw = read_text(supply / attr)
                if raw is None:
                    continue
                if attr in ("status", "technology", "manufacturer", "model_name", "serial_number"):
                    entry[attr] = raw
                else:
                    try:
                        entry[attr] = int(raw)
                    except ValueError:
                        entry[attr] = raw
            batteries.append(entry)
        elif kind in ("Mains", "USB", "USB_C"):
            online = read_int(supply / "online")
            if online is not None:
                ac_online = bool(online) if ac_online is None else (ac_online or bool(online))
    return {"batteries": batteries, "ac_online": ac_online}


def _value(battery: dict[str, Any], *keys: str) -> int | None:
    for key in keys:
        value = battery.get(key)
        if isinstance(value, int):
            return value
    return None


def analyze(data: dict[str, Any], ctx: Context) -> list[Check]:
    batteries = data.get("batteries") or []
    if not batteries:
        expected = bool(ctx.profile_get("thresholds.expect_battery", False))
        return [
            Check(
                id="battery.present",
                component=ID,
                title="Bateria",
                status=Status.WARN if expected else Status.SKIP,
                severity=Severity.MEDIUM if expected else Severity.LOW,
                evidence=(
                    "El perfil indica que el equipo deberia tener bateria, pero el sistema no expone ninguna."
                    if expected
                    else "No hay bateria expuesta por el sistema (equipo de sobremesa, sin bateria o driver ausente)."
                ),
                recommendation=(
                    "Si es un portatil, comprobar el driver ACPI/EC de bateria."
                    if expected
                    else "Si el equipo es portatil, comprobar que el driver ACPI/EC de bateria esta cargado."
                ),
            )
        ]

    checks: list[Check] = []
    for battery in batteries:
        name = battery["name"]
        full = _value(battery, "energy_full", "charge_full")
        design = _value(battery, "energy_full_design", "charge_full_design")
        health = None
        if full and design:
            health = full / design * 100.0

        if health is None:
            checks.append(
                Check(
                    id=f"battery.health.{name}",
                    component=ID,
                    title=f"Salud de {name}",
                    status=Status.UNAVAILABLE,
                    severity=Severity.MEDIUM,
                    evidence="El driver no expone capacidad real y de diseno.",
                    recommendation="Ejecutar con root o actualizar el kernel/driver de bateria.",
                )
            )
        else:
            warn = float(ctx.profile_get("thresholds.battery_health_warn", 80))
            fail = float(ctx.profile_get("thresholds.battery_health_fail", 60))
            if health < fail:
                status, severity = Status.FAIL, Severity.HIGH
            elif health < warn:
                status, severity = Status.WARN, Severity.MEDIUM
            else:
                status, severity = Status.OK, Severity.MEDIUM
            checks.append(
                Check(
                    id=f"battery.health.{name}",
                    component=ID,
                    title=f"Salud de {name}",
                    status=status,
                    severity=severity,
                    evidence=f"Capacidad real {health:.0f}% del diseno ({full} / {design}).",
                    recommendation=(
                        "Sustituir la bateria."
                        if status == Status.FAIL
                        else "Planificar sustitucion de la bateria."
                        if status == Status.WARN
                        else ""
                    ),
                )
            )

        cycles = _value(battery, "cycle_count")
        if cycles is not None:
            warn = int(ctx.profile_get("thresholds.battery_cycles_warn", 800))
            fail = int(ctx.profile_get("thresholds.battery_cycles_fail", 1200))
            checks.append(
                Check(
                    id=f"battery.cycles.{name}",
                    component=ID,
                    title=f"Ciclos de {name}",
                    status=Status.FAIL if cycles >= fail else Status.WARN if cycles >= warn else Status.OK,
                    severity=Severity.HIGH if cycles >= fail else Severity.MEDIUM if cycles >= warn else Severity.INFO,
                    evidence=f"{cycles} ciclos (aviso {warn}, alto {fail}).",
                    recommendation="Sustituir la bateria." if cycles >= fail else "",
                )
            )

        status_text = battery.get("status") or "?"
        capacity = battery.get("capacity")
        voltage = battery.get("voltage_now")
        evidence = f"Estado {status_text}"
        if capacity is not None:
            evidence += f" | carga {capacity}%"
        if voltage:
            evidence += f" | {voltage / 1_000_000:.2f} V"
        checks.append(
            Check(
                id=f"battery.info.{name}",
                component=ID,
                title=f"Bateria {name}",
                status=Status.OK,
                severity=Severity.INFO,
                evidence=evidence,
                data={"battery": battery, "ac_online": data.get("ac_online")},
            )
        )
    return checks
