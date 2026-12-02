from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .models import MachineInfo

try:
    import yaml
except ImportError:  # pragma: no cover - dependencia declarada
    yaml = None

_BUILTIN_DIR = Path(__file__).resolve().parent.parent / "profiles"

DEFAULT_PROFILE: dict[str, Any] = {
    "id": "default",
    "description": "Perfil generico para PC de escritorio o portatil",
    "match": {},
    "thresholds": {
        "cpu_temp_warn": 85,
        "cpu_temp_fail": 100,
        "gpu_temp_warn": 90,
        "gpu_temp_fail": 105,
        "disk_temp_warn": 60,
        "disk_temp_fail": 70,
        "battery_health_warn": 80,
        "battery_health_fail": 60,
        "battery_cycles_warn": 800,
        "battery_cycles_fail": 1200,
        "disk_realloc_warn": 1,
        "disk_realloc_fail": 10,
        "disk_crc_warn": 1,
        "net_error_warn": 100,
        "net_drop_warn": 1000,
        "ram_available_warn_pct": 5,
        "expect_fan": True,
        "fan_check_temp_c": 60,
        "fan_min_rpm": 200,
        # Generico: no asume bateria; los perfiles de portatil lo activan.
        "expect_battery": False,
    },
    "known_issues": [],
}


def _deep_merge(base: dict, extra: dict) -> dict:
    out = dict(base)
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _load_file(path: Path) -> dict[str, Any] | None:
    try:
        raw = path.read_text()
    except OSError:
        return None
    try:
        if path.suffix in (".yaml", ".yml"):
            if yaml is None:
                return None
            data = yaml.safe_load(raw)
        else:
            import json

            data = json.loads(raw)
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def available_profiles() -> list[dict[str, Any]]:
    profiles: list[dict[str, Any]] = []
    seen: set[str] = set()
    dirs = [_BUILTIN_DIR]
    try:
        from .config import user_profiles_dir

        dirs.append(user_profiles_dir())
    except Exception:
        pass
    for directory in dirs:
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.y*ml")) + sorted(directory.glob("*.json")):
            data = _load_file(path)
            if not data:
                continue
            pid = str(data.get("id") or path.stem)
            if pid in seen:
                continue
            data.setdefault("id", pid)
            seen.add(pid)
            profiles.append(data)
    return profiles


def _matches(profile: dict[str, Any], machine: MachineInfo) -> bool:
    match = profile.get("match") or {}
    if not match:
        return False
    vendor = match.get("vendor")
    model = match.get("model")
    board = match.get("board")
    checks = [
        (vendor, machine.vendor),
        (model, machine.model),
        (board, machine.board),
    ]
    for pattern, value in checks:
        if not pattern:
            continue
        try:
            if not re.search(pattern, value or "", re.IGNORECASE):
                return False
        except re.error:
            return False
    return True


def load_profile(machine: MachineInfo) -> tuple[str, dict[str, Any]]:
    """Devuelve (id, perfil fusionado con los valores por defecto)."""
    candidates = available_profiles()
    matched: list[dict[str, Any]] = []
    for profile in candidates:
        if _matches(profile, machine):
            matched.append(profile)
    # El perfil mas especifico (mas claves de match) gana.
    matched.sort(key=lambda p: len(p.get("match") or {}), reverse=True)
    chosen = matched[0] if matched else {}
    merged = _deep_merge(DEFAULT_PROFILE, chosen)
    merged["thresholds"] = _deep_merge(
        DEFAULT_PROFILE["thresholds"], chosen.get("thresholds") or {}
    )
    merged["id"] = str(chosen.get("id") or "default")
    return merged["id"], merged


def profile_summary(profile: dict[str, Any]) -> str:
    return f"{profile.get('id', 'default')} - {profile.get('description', '')}".strip(" -")
