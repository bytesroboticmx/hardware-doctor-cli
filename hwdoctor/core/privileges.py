from __future__ import annotations

import os
import shutil


def is_root() -> bool:
    return os.geteuid() == 0


def sudo_available() -> bool:
    return shutil.which("sudo") is not None


def privilege_hint() -> str:
    if is_root():
        return "ejecutando como root"
    if sudo_available():
        return "algunos checks requieren root: relanza con sudo"
    return "algunos checks requieren root"
