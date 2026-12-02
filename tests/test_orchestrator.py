from __future__ import annotations

from types import SimpleNamespace

from hwdoctor.core import orchestrator
from hwdoctor.core.models import Check, Severity, Status


def identity_module(seen: dict) -> SimpleNamespace:
    def collect(ctx):
        seen["machine_ctx"] = ctx
        return {
            "sys_vendor": "Google",
            "product_name": "Treeya",
            "board_name": "",
            "bios_version": "",
        }

    def analyze(data, ctx):
        return [
            Check(
                id="identity.info",
                component="identity",
                title="Equipo",
                status=Status.OK,
                severity=Severity.INFO,
            )
        ]

    return SimpleNamespace(ID="identity", TITLE="Identidad", collect=collect, analyze=analyze)


def probe_module(seen: dict, *, fail: bool = False) -> SimpleNamespace:
    def collect(ctx):
        seen["profile_id"] = ctx.profile_id
        seen["thresholds"] = ctx.profile.get("thresholds", {})
        seen["machine"] = ctx.machine
        return {}

    def analyze(data, ctx):
        if fail:
            raise RuntimeError("boom")
        return [
            Check(
                id="probe.ok",
                component="probe",
                title="Sonda",
                status=Status.OK,
                severity=Severity.LOW,
            )
        ]

    return SimpleNamespace(ID="probe", TITLE="Sonda", collect=collect, analyze=analyze)


def test_profile_and_known_issues_reach_collectors(monkeypatch) -> None:
    seen: dict = {}
    monkeypatch.setattr(
        orchestrator, "all_components", lambda: [identity_module(seen), probe_module(seen)]
    )

    report = orchestrator.run_scan(mode="quick", save=False, profile_id="google-treeya")

    assert seen["profile_id"] == "google-treeya"
    assert seen["thresholds"]["expect_fan"] is False
    assert seen["machine"] is not None
    assert report.run.profile == "google-treeya"
    assert report.known_issues
    assert "eMMC" in report.known_issues[0]
    assert any(c.id == "probe.ok" for c in report.checks)


def test_component_failure_becomes_unavailable_check(monkeypatch) -> None:
    seen: dict = {}
    monkeypatch.setattr(
        orchestrator,
        "all_components",
        lambda: [identity_module(seen), probe_module(seen, fail=True)],
    )

    report = orchestrator.run_scan(mode="quick", save=False)
    error = next(c for c in report.checks if c.id == "probe.internal_error")

    assert error.status is Status.UNAVAILABLE
    assert error.severity is Severity.MEDIUM
    assert "boom" in error.evidence
    assert any(c.id == "probe.ok" for c in report.checks) is False
