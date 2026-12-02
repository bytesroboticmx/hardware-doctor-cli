from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence


@dataclass
class CommandResult:
    args: list[str]
    rc: int = 127
    out: str = ""
    err: str = ""
    missing: bool = False
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return self.rc == 0 and not self.missing and not self.timed_out

    @property
    def text(self) -> str:
        return (self.out or self.err).strip()

    def error_hint(self) -> str:
        if self.missing:
            return f"herramienta no instalada: {self.args[0]}"
        if self.timed_out:
            return f"tiempo de espera agotado: {' '.join(self.args)}"
        msg = (self.err or self.out).strip().splitlines()
        return msg[-1] if msg else f"codigo de salida {self.rc}"


def which(name: str) -> str | None:
    return shutil.which(name)


def run(args: Sequence[str], timeout: float = 10.0) -> CommandResult:
    """Ejecuta un comando sin shell y nunca lanza excepciones."""
    args = [str(a) for a in args]
    if not args:
        return CommandResult(args=args, rc=2, err="comando vacio")
    if shutil.which(args[0]) is None:
        return CommandResult(args=args, missing=True)
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            errors="replace",
            env={**os.environ, "LC_ALL": "C", "LANG": "C"},
        )
        return CommandResult(
            args=args, rc=proc.returncode, out=proc.stdout or "", err=proc.stderr or ""
        )
    except subprocess.TimeoutExpired:
        return CommandResult(args=args, timed_out=True)
    except (OSError, ValueError) as exc:
        return CommandResult(args=args, rc=1, err=str(exc))


def read_text(path: str | os.PathLike[str]) -> str | None:
    try:
        return Path(path).read_text(errors="replace").strip()
    except (OSError, ValueError):
        return None


def read_int(path: str | os.PathLike[str]) -> int | None:
    raw = read_text(path)
    if raw is None or raw == "":
        return None
    try:
        # Los valores de sysfs son decimales, a veces con ceros a la izquierda
        # (p. ej. cycle_count = "0008"). int(raw, 0) los rechaza.
        return int(raw)
    except ValueError:
        return None


def read_float(path: str | os.PathLike[str]) -> float | None:
    raw = read_text(path)
    if raw is None or raw == "":
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def read_lines(path: str | os.PathLike[str]) -> list[str]:
    raw = read_text(path)
    if not raw:
        return []
    return [line.strip() for line in raw.splitlines() if line.strip()]


def glob_paths(pattern: str) -> list[Path]:
    try:
        return sorted(Path("/").glob(pattern.lstrip("/")))
    except OSError:
        return []


def human_bytes(value: float | int | None) -> str:
    if value is None:
        return "?"
    size = float(value)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(size) < 1024 or unit == "TiB":
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TiB"


def truncate(text: str, limit: int = 160) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def find_any(text: str, patterns: Iterable[str]) -> list[str]:
    """Devuelve las lineas completas que casan con algun patron (sin duplicados)."""
    found: list[str] = []
    seen: set[str] = set()
    compiled: list[re.Pattern[str]] = []
    for pattern in patterns:
        try:
            compiled.append(re.compile(pattern, re.IGNORECASE))
        except re.error:
            continue
    for line in text.splitlines():
        if any(rx.search(line) for rx in compiled):
            stripped = line.strip()
            if stripped and stripped not in seen:
                seen.add(stripped)
                found.append(stripped)
    return found


def parse_os_release(path: str = "/etc/os-release") -> dict[str, str]:
    data: dict[str, str] = {}
    raw = read_text(path)
    if not raw:
        return data
    for line in raw.splitlines():
        if "=" not in line or line.startswith("#"):
            continue
        key, value = line.split("=", 1)
        data[key.strip()] = value.strip().strip('"').strip("'")
    return data


def safe_json(raw: str) -> dict | list | None:
    import json

    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return None


def split_key_values(raw: str, sep: str = "=") -> dict[str, str]:
    data: dict[str, str] = {}
    for line in raw.splitlines():
        if sep in line:
            key, value = line.split(sep, 1)
            data[key.strip()] = value.strip()
    return data
