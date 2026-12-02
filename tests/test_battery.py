from __future__ import annotations

import pytest

from hwdoctor.collectors import battery
from hwdoctor.core.models import Severity, Status


def test_no_battery_is_skipped_by_default(ctx_factory) -> None:
    checks = battery.analyze({"batteries": []}, ctx_factory())
    assert len(checks) == 1
    assert checks[0].id == "battery.present"
    assert checks[0].status is Status.SKIP


def test_expected_battery_missing_is_a_warning(ctx_factory) -> None:
    checks = battery.analyze({"batteries": []}, ctx_factory(expect_battery=True))
    check = checks[0]

    assert check.status is Status.WARN
    assert check.severity is Severity.MEDIUM
    assert "deberia tener bateria" in check.evidence


@pytest.mark.parametrize(
    "cycles,expected,severity",
    [
        (100, Status.OK, Severity.INFO),
        (900, Status.WARN, Severity.MEDIUM),
        (1200, Status.FAIL, Severity.HIGH),
    ],
)
def test_cycle_thresholds(ctx_factory, cycles, expected, severity) -> None:
    data = {"batteries": [{"name": "BAT0", "cycle_count": cycles, "status": "Discharging"}]}
    checks = battery.analyze(data, ctx_factory())
    check = next(c for c in checks if c.id == "battery.cycles.BAT0")

    assert check.status is expected
    assert check.severity is severity


def test_battery_health_below_threshold_fails(ctx_factory) -> None:
    data = {
        "batteries": [
            {
                "name": "BAT0",
                "energy_full": 40,
                "energy_full_design": 100,
                "status": "Discharging",
            }
        ]
    }
    checks = battery.analyze(data, ctx_factory())
    check = next(c for c in checks if c.id == "battery.health.BAT0")

    assert check.status is Status.FAIL
    assert check.severity is Severity.HIGH
    assert "40%" in check.evidence
    assert "Sustituir" in check.recommendation


def test_battery_health_unavailable_without_design_capacity(ctx_factory) -> None:
    data = {"batteries": [{"name": "BAT0", "status": "Unknown"}]}
    checks = battery.analyze(data, ctx_factory())
    check = next(c for c in checks if c.id == "battery.health.BAT0")

    assert check.status is Status.UNAVAILABLE
