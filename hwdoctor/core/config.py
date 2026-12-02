from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "hwdoctor"


def _xdg(env: str, fallback: str) -> Path:
    value = os.environ.get(env)
    if value:
        return Path(value).expanduser()
    return Path.home() / fallback


def data_dir() -> Path:
    path = _xdg("XDG_DATA_HOME", ".local/share") / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def config_dir() -> Path:
    path = _xdg("XDG_CONFIG_HOME", ".config") / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def db_path() -> Path:
    return data_dir() / "hwdoctor.db"


def user_profiles_dir() -> Path:
    path = config_dir() / "profiles"
    path.mkdir(parents=True, exist_ok=True)
    return path


def exports_dir() -> Path:
    path = data_dir() / "exports"
    path.mkdir(parents=True, exist_ok=True)
    return path
