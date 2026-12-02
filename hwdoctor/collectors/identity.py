from __future__ import annotations

import platform
import socket
from typing import Any

from ..core.context import Context
from ..core.models import Check, Severity, Status
from ..core.utils import parse_os_release, read_text, safe_json

ID = "identity"
TITLE = "Identidad y BIOS"

_DMI_FIELDS = {
    "sys_vendor": "sys_vendor",
    "product_name": "product_name",
    "product_version": "product_version",
    "product_serial": "product_serial",
    "board_vendor": "board_vendor",
    "board_name": "board_name",
    "bios_version": "bios_version",
    "bios_date": "bios_date",
    "chassis_type": "chassis_type",
}


def collect(ctx: Context) -> dict[str, Any]:
    data: dict[str, Any] = {}
    for key, filename in _DMI_FIELDS.items():
        data[key] = read_text(f"/sys/class/dmi/id/{filename}") or ""

    if not data.get("product_serial") and ctx.root:
        result = ctx.run(["dmidecode", "-s", "system-serial-number"], timeout=8)
        if result.ok:
            data["product_serial"] = result.text

    osr = parse_os_release()
    data["os_name"] = osr.get("PRETTY_NAME") or osr.get("NAME") or "Linux"
    data["kernel"] = platform.release()
    data["arch"] = platform.machine()
    data["hostname"] = socket.gethostname()
    data["efi"] = read_text("/sys/firmware/efi/fw_platform_size") is not None
    data["virtualization"] = _detect_virtualization(data)

    lscpu = ctx.run(["lscpu", "-J"], timeout=8)
    if lscpu.ok:
        data["lscpu"] = safe_json(lscpu.out)
    return data


def _detect_virtualization(data: dict[str, Any]) -> str:
    blob = " ".join(
        str(data.get(key) or "") for key in ("sys_vendor", "product_name", "board_name")
    ).lower()
    for marker, name in (
        ("virtualbox", "VirtualBox"),
        ("vmware", "VMware"),
        ("qemu", "QEMU"),
        ("kvm", "KVM"),
        ("hyper-v", "Hyper-V"),
        ("parallels", "Parallels"),
        ("xen", "Xen"),
    ):
        if marker in blob:
            return name
    return ""


def analyze(data: dict[str, Any], ctx: Context) -> list[Check]:
    checks: list[Check] = []
    vendor = data.get("sys_vendor") or "Desconocido"
    model = data.get("product_name") or "Desconocido"
    bios = data.get("bios_version") or "?"
    date = data.get("bios_date") or "?"
    checks.append(
        Check(
            id="identity.info",
            component=ID,
            title="Equipo identificado",
            status=Status.OK,
            severity=Severity.INFO,
            evidence=(
                f"{vendor} {model} | placa {data.get('board_name') or '?'} | "
                f"BIOS {bios} ({date}) | {data.get('os_name')} | kernel {data.get('kernel')}"
            ),
        )
    )

    if data.get("virtualization"):
        checks.append(
            Check(
                id="identity.virtualized",
                component=ID,
                title="Entorno virtualizado",
                status=Status.WARN,
                severity=Severity.LOW,
                evidence=f"Detectado {data['virtualization']}: el diagnostico de hardware fisico es limitado.",
                recommendation="Ejecutar la herramienta sobre el equipo fisico o el hipervisor anfitrion.",
            )
        )

    if not data.get("product_serial"):
        checks.append(
            Check(
                id="identity.serial",
                component=ID,
                title="Numero de serie no legible",
                status=Status.UNAVAILABLE,
                severity=Severity.INFO,
                requires_root=True,
                evidence="No se pudo leer /sys/class/dmi/id/product_serial.",
                recommendation="Ejecutar con sudo para registrar el numero de serie del equipo.",
            )
        )
    else:
        checks.append(
            Check(
                id="identity.serial",
                component=ID,
                title="Numero de serie legible",
                status=Status.OK,
                severity=Severity.INFO,
                evidence=f"Serial: {data['product_serial']}",
            )
        )

    if data.get("efi"):
        checks.append(
            Check(
                id="identity.boot_mode",
                component=ID,
                title="Arranque UEFI",
                status=Status.OK,
                severity=Severity.INFO,
                evidence="El sistema arranco en modo UEFI.",
            )
        )
    return checks
