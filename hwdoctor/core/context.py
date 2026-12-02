from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

from .models import MachineInfo
from .utils import CommandResult, run


@dataclass
class Context:
    """Estado compartido por recolectores y analizadores."""

    mode: str = "quick"
    root: bool = False
    timeout: float = 10.0
    verbose: bool = False
    profile: dict[str, Any] = field(default_factory=dict)
    profile_id: str = "default"
    machine: MachineInfo | None = None
    _dmesg: str | None = field(default=None, repr=False)
    _dmesg_loaded: bool = field(default=False, repr=False)
    _dmesg_source: str = field(default="", repr=False)

    @classmethod
    def create(
        cls,
        mode: str = "quick",
        profile: dict[str, Any] | None = None,
        profile_id: str = "default",
        verbose: bool = False,
    ) -> "Context":
        return cls(
            mode=mode,
            root=(os.geteuid() == 0),
            verbose=verbose,
            profile=profile or {},
            profile_id=profile_id,
        )

    def run(self, args: list[str], timeout: float | None = None) -> CommandResult:
        return run(args, timeout=timeout or self.timeout)

    def profile_get(self, key: str, default: Any = None) -> Any:
        """Lee una clave con notacion de puntos: 'thresholds.cpu_temp_warn'."""
        node: Any = self.profile
        for part in key.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def dmesg(self) -> str | None:
        """Devuelve el log del kernel una sola vez (dmesg o journalctl)."""
        if self._dmesg_loaded:
            return self._dmesg
        self._dmesg_loaded = True
        result = self.run(["dmesg"], timeout=8)
        if result.ok and result.out.strip():
            self._dmesg = result.out
            self._dmesg_source = "dmesg"
            return self._dmesg
        journal = self.run(
            ["journalctl", "-k", "-b", "--no-pager", "-o", "cat"], timeout=15
        )
        if journal.ok and journal.out.strip():
            self._dmesg = journal.out
            self._dmesg_source = "journalctl"
            return self._dmesg
        self._dmesg = None
        return None

    @property
    def dmesg_source(self) -> str:
        return self._dmesg_source
