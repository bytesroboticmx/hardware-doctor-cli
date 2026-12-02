from __future__ import annotations

import re
from typing import Any

from ..core.context import Context
from ..core.models import Check, Severity, Status
from ..core.utils import find_any

ID = "pci"
TITLE = "Bus PCI y USB"

_AER_PATTERNS = [
    r"PCIe Bus Error",
    r"AER:.*Corrected",
    r"AER:.*Uncorrected",
    r"Uncorrected error",
    r"aer:.*error",
]
_USB_PATTERNS = [
    r"usb \d+-\d+(?:\.\d+)*: USB disconnect",
    r"device descriptor read.*error",
    r"usb \d+-\d+(?:\.\d+)*: reset .* failed",
]

_SLOT_RE = re.compile(r"^([0-9a-f]{2}:[0-9a-f]{2}\.[0-7])\s+(.*)$")
_SPEED_RE = re.compile(r"Speed\s+([\d.]+)GT/s")
_WIDTH_RE = re.compile(r"Width\s+x(\d+)")


def collect(ctx: Context) -> dict[str, Any]:
    data: dict[str, Any] = {"dmesg": ctx.dmesg(), "devices": [], "usb": []}
    result = ctx.run(["lspci", "-vv"], timeout=12)
    if result.ok:
        data["devices"] = _parse_links(result.out)
    else:
        data["lspci_error"] = result.error_hint()

    lsusb = ctx.run(["lsusb"], timeout=8)
    if lsusb.ok:
        data["usb"] = [line.strip() for line in lsusb.out.splitlines() if line.strip()]
    return data


def _parse_links(raw: str) -> list[dict[str, Any]]:
    devices: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for line in raw.splitlines():
        match = _SLOT_RE.match(line.strip())
        if match:
            if current:
                devices.append(current)
            current = {
                "slot": match.group(1),
                "description": match.group(2).strip(),
                "lnkcap": None,
                "lnksta": None,
            }
            continue
        if not current:
            continue
        if "LnkCap:" in line:
            current["lnkcap"] = _parse_link(line)
        elif "LnkSta:" in line:
            current["lnksta"] = _parse_link(line)
    if current:
        devices.append(current)
    return devices


def _parse_link(line: str) -> dict[str, Any] | None:
    speed = _SPEED_RE.search(line)
    width = _WIDTH_RE.search(line)
    if not speed and not width:
        return None
    return {
        "speed_gt": float(speed.group(1)) if speed else None,
        "width": int(width.group(1)) if width else None,
    }


def _downgrades(devices: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for device in devices:
        cap = device.get("lnkcap")
        sta = device.get("lnksta")
        if not cap or not sta:
            continue
        reasons: list[str] = []
        if cap.get("speed_gt") and sta.get("speed_gt") and sta["speed_gt"] < cap["speed_gt"]:
            reasons.append(f"velocidad {sta['speed_gt']:g} < {cap['speed_gt']:g} GT/s")
        if cap.get("width") and sta.get("width") and sta["width"] < cap["width"]:
            reasons.append(f"ancho x{sta['width']} < x{cap['width']}")
        if reasons:
            out.append(
                {
                    "slot": device["slot"],
                    "description": device["description"],
                    "reasons": reasons,
                }
            )
    return out


def analyze(data: dict[str, Any], ctx: Context) -> list[Check]:
    devices = data.get("devices") or []
    usb = data.get("usb") or []
    checks: list[Check] = []

    checks.append(
        Check(
            id="pci.info",
            component=ID,
            title="Dispositivos PCI/USB",
            status=Status.OK if devices else Status.UNAVAILABLE,
            severity=Severity.INFO,
            evidence=(
                f"{len(devices)} dispositivo(s) PCI, {len(usb)} dispositivo(s) USB."
                if devices
                else f"lspci no disponible: {data.get('lspci_error', 'sin datos')}"
            ),
        )
    )

    dmesg = data.get("dmesg")
    if dmesg is None:
        checks.append(
            Check(
                id="pci.aer",
                component=ID,
                title="Errores PCIe (AER)",
                status=Status.UNAVAILABLE,
                severity=Severity.HIGH,
                requires_root=True,
                evidence="No se pudo leer el log del kernel.",
                recommendation="Ejecutar con sudo para revisar errores AER.",
            )
        )
    else:
        found = find_any(dmesg, _AER_PATTERNS)
        uncorrected = [item for item in found if "uncorrected" in item.lower()]
        if uncorrected:
            checks.append(
                Check(
                    id="pci.aer",
                    component=ID,
                    title="Errores PCIe (AER)",
                    status=Status.FAIL,
                    severity=Severity.HIGH,
                    evidence=f"{len(uncorrected)} error(es) no corregido(s): {uncorrected[0][:180]}",
                    recommendation="Revisar la tarjeta/ranura PCIe y el firmware.",
                )
            )
        elif found:
            checks.append(
                Check(
                    id="pci.aer",
                    component=ID,
                    title="Errores PCIe (AER)",
                    status=Status.WARN,
                    severity=Severity.LOW,
                    evidence=f"{len(found)} error(es) corregido(s): {found[0][:180]}",
                    recommendation="Vigilar; si aumentan, revisar la tarjeta.",
                )
            )
        else:
            checks.append(
                Check(
                    id="pci.aer",
                    component=ID,
                    title="Errores PCIe (AER)",
                    status=Status.OK,
                    severity=Severity.HIGH,
                    evidence=f"Sin errores AER en {ctx.dmesg_source}.",
                )
            )

        usb_events = find_any(dmesg, _USB_PATTERNS)
        if len(usb_events) >= 3:
            checks.append(
                Check(
                    id="pci.usb_stability",
                    component=ID,
                    title="Estabilidad USB",
                    status=Status.WARN,
                    severity=Severity.LOW,
                    evidence=f"{len(usb_events)} desconexiones/reinicios USB en el log.",
                    recommendation="Revisar cables, puertos y alimentacion USB.",
                )
            )

    downgrades = _downgrades(devices)
    if downgrades:
        checks.append(
            Check(
                id="pci.links",
                component=ID,
                title="Enlaces PCIe degradados",
                status=Status.WARN,
                severity=Severity.LOW,
                evidence="; ".join(
                    f"{d['slot']} ({', '.join(d['reasons'])})" for d in downgrades[:5]
                ),
                recommendation="Puede ser ahorro de energia (ASPM); si hay errores, revisar la ranura.",
                data={"downgrades": downgrades},
            )
        )
    elif devices:
        checks.append(
            Check(
                id="pci.links",
                component=ID,
                title="Enlaces PCIe",
                status=Status.OK,
                severity=Severity.LOW,
                evidence="Sin degradaciones de enlace detectadas.",
            )
        )
    return checks
