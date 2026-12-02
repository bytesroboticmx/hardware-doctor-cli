from __future__ import annotations

import json
from pathlib import Path

import pytest

from hwdoctor.core.context import Context
from hwdoctor.core.models import Check, MachineInfo, Report, RunInfo, Severity, Status, Verdict

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


@pytest.fixture
def fixture_loader():
    return load_fixture


@pytest.fixture
def ctx_factory():
    def factory(**thresholds) -> Context:
        return Context.create(profile={"thresholds": thresholds}, profile_id="test")

    return factory


@pytest.fixture
def make_check():
    def factory(
        check_id: str = "x",
        status: Status = Status.OK,
        severity: Severity = Severity.MEDIUM,
        **kwargs,
    ) -> Check:
        return Check(
            id=check_id,
            component="test",
            title=check_id,
            status=status,
            severity=severity,
            **kwargs,
        )

    return factory


@pytest.fixture
def report_factory(make_check):
    def factory(
        checks: list[Check] | None = None,
        verdict: Verdict = Verdict.APTO,
        known_issues: list[str] | None = None,
    ) -> Report:
        machine = MachineInfo(
            vendor="Fabrico", model="Modelo X", machine_id="m-test", serial="S123"
        )
        run = RunInfo(
            id="r-test",
            mode="quick",
            started_at="2026-01-01T00:00:00+00:00",
            finished_at="2026-01-01T00:00:02+00:00",
            duration_s=2.0,
        )
        return Report(
            machine=machine,
            run=run,
            checks=checks if checks is not None else [make_check()],
            verdict=verdict,
            score=100.0,
            completeness=1.0,
            known_issues=list(known_issues or []),
        )

    return factory


@pytest.fixture
def machine_factory():
    def factory(**kwargs) -> MachineInfo:
        values = {"vendor": "Fabrico", "model": "Modelo X", "board": "Placa"}
        values.update(kwargs)
        return MachineInfo(**values)

    return factory
