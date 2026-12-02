from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

SCHEMA_VERSION = "hwd/1.0"


class Status(str, Enum):
    OK = "OK"
    WARN = "WARN"
    FAIL = "FAIL"
    UNAVAILABLE = "UNAVAILABLE"
    SKIP = "SKIP"


class Severity(str, Enum):
    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class Verdict(str, Enum):
    APTO = "APTO"
    APTO_CON_AVISOS = "APTO_CON_AVISOS"
    REVISAR = "REVISAR"
    NO_APTO = "NO_APTO"
    INCOMPLETO = "INCOMPLETO"


SEVERITY_WEIGHT: dict[Severity, int] = {
    Severity.INFO: 0,
    Severity.LOW: 1,
    Severity.MEDIUM: 3,
    Severity.HIGH: 6,
    Severity.CRITICAL: 10,
}

# Factor de cumplimiento de un check. None = no computa (sin datos).
STATUS_FACTOR: dict[Status, float | None] = {
    Status.OK: 1.0,
    Status.WARN: 0.5,
    Status.FAIL: 0.0,
    Status.UNAVAILABLE: None,
    Status.SKIP: None,
}


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@dataclass
class Check:
    id: str
    component: str
    title: str
    status: Status
    severity: Severity = Severity.INFO
    confidence: float = 1.0
    evidence: str = ""
    recommendation: str = ""
    requires_root: bool = False
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "component": self.component,
            "title": self.title,
            "status": self.status.value,
            "severity": self.severity.value,
            "confidence": round(float(self.confidence), 2),
            "evidence": self.evidence,
            "recommendation": self.recommendation,
            "requires_root": self.requires_root,
            "data": self.data,
        }


@dataclass
class MachineInfo:
    vendor: str = "Desconocido"
    model: str = "Desconocido"
    version: str = ""
    serial: str = ""
    board: str = ""
    bios_version: str = ""
    bios_date: str = ""
    hostname: str = ""
    kernel: str = ""
    arch: str = ""
    os_name: str = ""
    machine_id: str = ""

    @classmethod
    def from_identity(cls, data: dict[str, Any]) -> "MachineInfo":
        serial = (data.get("product_serial") or "").strip()
        vendor = (data.get("sys_vendor") or "Desconocido").strip()
        model = (data.get("product_name") or "Desconocido").strip()
        board = (data.get("board_name") or "").strip()
        bios = (data.get("bios_version") or "").strip()
        seed = "|".join([vendor, model, serial or board or bios])
        machine_id = "m-" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12]
        return cls(
            vendor=vendor,
            model=model,
            version=(data.get("product_version") or "").strip(),
            serial=serial,
            board=board,
            bios_version=bios,
            bios_date=(data.get("bios_date") or "").strip(),
            hostname=(data.get("hostname") or "").strip(),
            kernel=(data.get("kernel") or "").strip(),
            arch=(data.get("arch") or "").strip(),
            os_name=(data.get("os_name") or "").strip(),
            machine_id=machine_id,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.machine_id,
            "vendor": self.vendor,
            "model": self.model,
            "version": self.version,
            "serial": self.serial,
            "board": self.board,
            "bios_version": self.bios_version,
            "bios_date": self.bios_date,
            "hostname": self.hostname,
            "kernel": self.kernel,
            "arch": self.arch,
            "os_name": self.os_name,
        }


@dataclass
class RunInfo:
    id: str
    mode: str
    started_at: str
    finished_at: str = ""
    duration_s: float = 0.0
    root: bool = False
    hostname: str = ""
    profile: str = "default"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "mode": self.mode,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "duration_s": round(self.duration_s, 2),
            "root": self.root,
            "hostname": self.hostname,
            "profile": self.profile,
        }


@dataclass
class Report:
    machine: MachineInfo
    run: RunInfo
    checks: list[Check] = field(default_factory=list)
    verdict: Verdict = Verdict.INCOMPLETO
    score: float = 0.0
    completeness: float = 0.0
    known_issues: list[str] = field(default_factory=list)
    generated_at: str = field(default_factory=utcnow)

    def summary(self) -> dict[str, Any]:
        counts = {status.value: 0 for status in Status}
        severity_counts = {sev.value: 0 for sev in Severity}
        for check in self.checks:
            counts[check.status.value] += 1
            if check.status in (Status.WARN, Status.FAIL):
                severity_counts[check.severity.value] += 1
        return {
            "total": len(self.checks),
            "by_status": counts,
            "issues_by_severity": severity_counts,
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": SCHEMA_VERSION,
            "generated_at": self.generated_at,
            "machine": self.machine.to_dict(),
            "run": self.run.to_dict(),
            "verdict": self.verdict.value,
            "score": round(self.score, 1),
            "completeness": round(self.completeness, 2),
            "known_issues": list(self.known_issues),
            "summary": self.summary(),
            "checks": [c.to_dict() for c in self.checks],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Report":
        machine_data = data.get("machine") or {}
        machine = MachineInfo(
            vendor=machine_data.get("vendor", "Desconocido"),
            model=machine_data.get("model", "Desconocido"),
            version=machine_data.get("version", ""),
            serial=machine_data.get("serial", ""),
            board=machine_data.get("board", ""),
            bios_version=machine_data.get("bios_version", ""),
            bios_date=machine_data.get("bios_date", ""),
            hostname=machine_data.get("hostname", ""),
            kernel=machine_data.get("kernel", ""),
            arch=machine_data.get("arch", ""),
            os_name=machine_data.get("os_name", ""),
            machine_id=machine_data.get("id", ""),
        )
        run_data = data.get("run") or {}
        run = RunInfo(
            id=run_data.get("id", ""),
            mode=run_data.get("mode", "quick"),
            started_at=run_data.get("started_at", ""),
            finished_at=run_data.get("finished_at", ""),
            duration_s=float(run_data.get("duration_s") or 0),
            root=bool(run_data.get("root")),
            hostname=run_data.get("hostname", ""),
            profile=run_data.get("profile", "default"),
        )
        checks = [
            Check(
                id=item.get("id", ""),
                component=item.get("component", ""),
                title=item.get("title", ""),
                status=Status(item.get("status", "UNAVAILABLE")),
                severity=Severity(item.get("severity", "info")),
                confidence=float(item.get("confidence") or 1.0),
                evidence=item.get("evidence", ""),
                recommendation=item.get("recommendation", ""),
                requires_root=bool(item.get("requires_root")),
                data=item.get("data") or {},
            )
            for item in data.get("checks") or []
        ]
        return cls(
            machine=machine,
            run=run,
            checks=checks,
            verdict=Verdict(data.get("verdict", "INCOMPLETO")),
            score=float(data.get("score") or 0),
            completeness=float(data.get("completeness") or 0),
            known_issues=[str(issue) for issue in (data.get("known_issues") or [])],
            generated_at=data.get("generated_at", ""),
        )

