from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core.context import Context
from ..core.models import Check, Severity, Status
from ..core.utils import find_any, read_int, read_text

ID = "gpu"
TITLE = "GPU y pantalla"

_FAIL_PATTERNS = [
    r"amdgpu.*GPU reset",
    r"amdgpu.*ring .* timeout",
    r"amdgpu.*VM fault",
    r"drm.*GPU reset",
    r"i915.*GPU HANG",
    r"i915.*Resetting",
    r"NVRM:.*Xid",
    r"nouveau.*(?:fault|timeout)",
]
_WARN_PATTERNS = [
    r"amdgpu.*(?:error|failed)",
    r"i915.*ERROR",
    r"drm.*(?:error|failed)",
    r"nouveau.*(?:error|failed)",
]


def collect(ctx: Context) -> dict[str, Any]:
    data: dict[str, Any] = {"cards": [], "dmesg": ctx.dmesg()}
    result = ctx.run(["lspci", "-nn"], timeout=8)
    if result.ok:
        data["lspci"] = [
            line
            for line in result.out.splitlines()
            if any(tag in line for tag in ("VGA compatible", "3D controller", "Display controller"))
        ]
    else:
        data["lspci"] = []

    for card in sorted(Path("/sys/class/drm").glob("card[0-9]")):
        device = card / "device"
        entry = {
            "card": card.name,
            "vendor": read_text(device / "vendor") or "",
            "device_id": read_text(device / "device") or "",
            "driver": _driver_name(device / "driver"),
            "temps": _read_temps(device),
            "connectors": _read_connectors(card.name),
        }
        data["cards"].append(entry)
    return data


def _driver_name(path: Path) -> str:
    try:
        return path.resolve().name
    except OSError:
        return ""


def _read_temps(device: Path) -> list[dict[str, Any]]:
    temps: list[dict[str, Any]] = []
    for hwmon in sorted(device.glob("hwmon/hwmon*")):
        for temp_input in sorted(hwmon.glob("temp*_input")):
            value = read_int(temp_input)
            if value is None:
                continue
            stem = temp_input.name.replace("_input", "")
            temps.append(
                {
                    "label": read_text(hwmon / f"{stem}_label") or stem,
                    "temp_c": value / 1000.0,
                }
            )
    return temps


def _read_connectors(card: str) -> list[dict[str, Any]]:
    connectors: list[dict[str, Any]] = []
    for connector in sorted(Path("/sys/class/drm").glob(f"{card}-*")):
        status = read_text(connector / "status") or "unknown"
        edid = connector / "edid"
        try:
            edid_size = edid.stat().st_size
        except OSError:
            edid_size = 0
        connectors.append(
            {
                "name": connector.name,
                "status": status,
                "edid_bytes": edid_size,
            }
        )
    return connectors


def analyze(data: dict[str, Any], ctx: Context) -> list[Check]:
    cards = data.get("cards") or []
    lspci = data.get("lspci") or []
    checks: list[Check] = []

    if not cards and not lspci:
        return [
            Check(
                id="gpu.detected",
                component=ID,
                title="GPU",
                status=Status.UNAVAILABLE,
                severity=Severity.MEDIUM,
                evidence="No se detecto GPU ni controlador de pantalla.",
                recommendation="Revisar que lspci y el driver DRM esten disponibles.",
            )
        ]

    evidence = "; ".join(
        f"{c['card']} driver={c['driver'] or '?'} "
        f"({sum(1 for x in c['connectors'] if x['status'] == 'connected')} conectores)"
        for c in cards
    ) or "; ".join(lspci)
    checks.append(
        Check(
            id="gpu.detected",
            component=ID,
            title="GPU detectada",
            status=Status.OK,
            severity=Severity.INFO,
            evidence=evidence,
            data={"cards": cards, "lspci": lspci},
        )
    )

    dmesg = data.get("dmesg")
    if dmesg is None:
        checks.append(
            Check(
                id="gpu.errors",
                component=ID,
                title="Errores de GPU",
                status=Status.UNAVAILABLE,
                severity=Severity.HIGH,
                requires_root=True,
                evidence="No se pudo leer el log del kernel.",
                recommendation="Ejecutar con sudo para revisar hangs y resets de GPU.",
            )
        )
    else:
        hard = find_any(dmesg, _FAIL_PATTERNS)
        soft = find_any(dmesg, _WARN_PATTERNS)
        if hard:
            checks.append(
                Check(
                    id="gpu.errors",
                    component=ID,
                    title="Errores de GPU",
                    status=Status.FAIL,
                    severity=Severity.HIGH,
                    evidence=f"{len(hard)} evento(s) graves: {hard[0][:180]}",
                    recommendation="Revisar refrigeracion, VRAM y driver de la GPU.",
                    data={"hard": hard[:10], "soft": soft[:10]},
                )
            )
        elif soft:
            checks.append(
                Check(
                    id="gpu.errors",
                    component=ID,
                    title="Errores de GPU",
                    status=Status.WARN,
                    severity=Severity.MEDIUM,
                    evidence=f"{len(soft)} aviso(s): {soft[0][:180]}",
                    recommendation="Actualizar el driver de video y revisar el log.",
                    data={"hard": [], "soft": soft[:10]},
                )
            )
        else:
            checks.append(
                Check(
                    id="gpu.errors",
                    component=ID,
                    title="Errores de GPU",
                    status=Status.OK,
                    severity=Severity.HIGH,
                    evidence=f"Sin errores de GPU en {ctx.dmesg_source}.",
                )
            )

    temps = [t["temp_c"] for card in cards for t in card["temps"]]
    if temps:
        hottest = max(temps)
        warn = float(ctx.profile_get("thresholds.gpu_temp_warn", 90))
        fail = float(ctx.profile_get("thresholds.gpu_temp_fail", 105))
        checks.append(
            Check(
                id="gpu.temperature",
                component=ID,
                title="Temperatura de GPU",
                status=Status.FAIL if hottest >= fail else Status.WARN if hottest >= warn else Status.OK,
                severity=Severity.HIGH if hottest >= fail else Severity.MEDIUM if hottest >= warn else Severity.LOW,
                evidence=f"Maxima {hottest:.1f} C (aviso {warn:.0f} C, fallo {fail:.0f} C).",
                recommendation="Mejorar refrigeracion." if hottest >= warn else "",
            )
        )

    connected = [
        c
        for card in cards
        for c in card["connectors"]
        if c["status"] == "connected"
    ]
    if cards:
        if connected:
            names = ", ".join(c["name"] for c in connected)
            checks.append(
                Check(
                    id="gpu.display",
                    component=ID,
                    title="Pantalla conectada",
                    status=Status.OK,
                    severity=Severity.LOW,
                    evidence=f"Conectores activos: {names}",
                    data={"connectors": connected},
                )
            )
        else:
            checks.append(
                Check(
                    id="gpu.display",
                    component=ID,
                    title="Pantalla conectada",
                    status=Status.WARN,
                    severity=Severity.LOW,
                    evidence="Ningun conector DRM figura como conectado.",
                    recommendation="Revisar cable/panel o el estado de la tapa.",
                )
            )
    return checks
