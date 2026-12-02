from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.context import Context
from ..core.models import Check, Severity, Status
from ..core.utils import find_any, read_int, read_text

ID = "network"
TITLE = "Red"

_FIRMWARE_PATTERNS = [
    r"ath10k.*(?:failed|error|crash|timeout)",
    r"iwlwifi.*(?:failed|error|crash|timeout)",
    r"rtw.*(?:error|failed)",
    r"mt76.*(?:error|failed)",
    r"firmware: failed to load",
    r"failed to load firmware",
    r"r8169.*(?:error|failed)",
    r"e1000e.*(?:error|failed)",
]

_STATS = [
    "rx_errors",
    "tx_errors",
    "rx_dropped",
    "tx_dropped",
    "rx_crc_errors",
    "rx_over_errors",
    "collisions",
]


def collect(ctx: Context) -> dict[str, Any]:
    data: dict[str, Any] = {"interfaces": [], "dmesg": ctx.dmesg()}
    for iface in sorted(Path("/sys/class/net").glob("*")):
        name = iface.name
        if name == "lo" or not (iface / "device").exists():
            # Solo interfaces fisicas (con dispositivo asociado).
            continue
        entry: dict[str, Any] = {
            "name": name,
            "operstate": read_text(iface / "operstate") or "unknown",
            "carrier": read_int(iface / "carrier"),
            "speed": read_int(iface / "speed"),
            "duplex": read_text(iface / "duplex") or "",
            "address": read_text(iface / "address") or "",
            "mtu": read_int(iface / "mtu"),
            "stats": {},
        }
        for stat in _STATS:
            entry["stats"][stat] = read_int(iface / "statistics" / stat) or 0

        driver = ctx.run(["ethtool", "-i", name], timeout=6)
        if driver.ok:
            for line in driver.out.splitlines():
                if ":" in line:
                    key, value = line.split(":", 1)
                    if key.strip() in ("driver", "version", "firmware-version", "bus-info"):
                        entry[key.strip().replace("-", "_")] = value.strip()

        wireless = ctx.run(["iw", "dev", name, "link"], timeout=6)
        if wireless.ok and "Connected to" in wireless.out:
            entry["wifi_connected"] = True
            for line in wireless.out.splitlines():
                stripped = line.strip()
                if stripped.startswith(("SSID:", "signal:", "bitrate:")):
                    key, value = stripped.split(":", 1)
                    entry[f"wifi_{key.lower()}"] = value.strip()
        data["interfaces"].append(entry)
    return data


def analyze(data: dict[str, Any], ctx: Context) -> list[Check]:
    interfaces = data.get("interfaces") or []
    if not interfaces:
        return [
            Check(
                id="network.detected",
                component=ID,
                title="Interfaces de red",
                status=Status.UNAVAILABLE,
                severity=Severity.LOW,
                evidence="No se detectaron interfaces de red fisicas.",
                recommendation="Revisar drivers de red o el estado del hardware.",
            )
        ]

    checks: list[Check] = []
    checks.append(
        Check(
            id="network.detected",
            component=ID,
            title="Interfaces de red",
            status=Status.OK,
            severity=Severity.INFO,
            evidence="; ".join(
                f"{i['name']} ({i.get('driver') or '?'}, {i['operstate']})" for i in interfaces
            ),
            data={"interfaces": interfaces},
        )
    )

    for iface in interfaces:
        name = iface["name"]
        stats = iface.get("stats") or {}
        errors = int(stats.get("rx_errors") or 0) + int(stats.get("tx_errors") or 0)
        crc = int(stats.get("rx_crc_errors") or 0)
        drops = int(stats.get("rx_dropped") or 0) + int(stats.get("tx_dropped") or 0)
        warn_errors = int(ctx.profile_get("thresholds.net_error_warn", 100))
        warn_drops = int(ctx.profile_get("thresholds.net_drop_warn", 1000))

        if errors > 0:
            checks.append(
                Check(
                    id=f"network.errors.{name}",
                    component=ID,
                    title=f"Errores de red en {name}",
                    status=Status.WARN,
                    severity=Severity.MEDIUM if errors > warn_errors else Severity.LOW,
                    evidence=f"{errors} error(es) de interfaz (umbral {warn_errors}).",
                    recommendation="Revisar cable, antena o driver.",
                )
            )
        if crc > 0:
            checks.append(
                Check(
                    id=f"network.crc.{name}",
                    component=ID,
                    title=f"Errores CRC en {name}",
                    status=Status.WARN,
                    severity=Severity.HIGH,
                    evidence=f"{crc} error(es) CRC.",
                    recommendation="Revisar cableado/antena; puede degradar la conexion.",
                )
            )
        if drops > warn_drops:
            checks.append(
                Check(
                    id=f"network.drops.{name}",
                    component=ID,
                    title=f"Paquetes descartados en {name}",
                    status=Status.WARN,
                    severity=Severity.LOW,
                    evidence=f"{drops} paquetes descartados (umbral {warn_drops}).",
                )
            )

        checks.append(
            Check(
                id=f"network.link.{name}",
                component=ID,
                title=f"Enlace {name}",
                status=Status.OK,
                severity=Severity.INFO,
                evidence=(
                    f"estado={iface['operstate']} | velocidad={iface.get('speed') or '?'} Mb/s"
                    f" | duplex={iface.get('duplex') or '?'} | driver={iface.get('driver') or '?'}"
                    + (f" | SSID={iface.get('wifi_ssid')}" if iface.get("wifi_ssid") else "")
                ),
            )
        )

    dmesg = data.get("dmesg")
    if dmesg is None:
        checks.append(
            Check(
                id="network.firmware",
                component=ID,
                title="Errores de firmware de red",
                status=Status.UNAVAILABLE,
                severity=Severity.MEDIUM,
                requires_root=True,
                evidence="No se pudo leer el log del kernel.",
                recommendation="Ejecutar con sudo para revisar firmware y enlaces.",
            )
        )
    else:
        found = find_any(dmesg, _FIRMWARE_PATTERNS)
        checks.append(
            Check(
                id="network.firmware",
                component=ID,
                title="Errores de firmware de red",
                status=Status.WARN if found else Status.OK,
                severity=Severity.MEDIUM if found else Severity.LOW,
                evidence=(
                    f"{len(found)} coincidencia(s): {found[0][:180]}"
                    if found
                    else f"Sin errores de firmware en {ctx.dmesg_source}."
                ),
                recommendation="Actualizar firmware/driver de red." if found else "",
            )
        )
    return checks
