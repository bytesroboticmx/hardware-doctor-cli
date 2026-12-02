from __future__ import annotations

from hwdoctor.collectors import thermal
from hwdoctor.core.models import Severity, Status


def thermal_data(temp_c: float, rpm: int, crit_c: float | None = None) -> dict:
    return {
        "hwmon": [
            {
                "chip": "test",
                "temps": [
                    {
                        "label": "CPU",
                        "temp_c": temp_c,
                        "max_c": None,
                        "crit_c": crit_c,
                    }
                ],
                "fans": [{"label": "fan1", "rpm": rpm, "min_rpm": None}],
            }
        ],
        "zones": [],
    }


def fan_check(data: dict, ctx) -> object:
    return next(c for c in thermal.analyze(data, ctx) if c.id == "thermal.fans")


def test_stopped_fan_with_high_temp_warns(ctx_factory) -> None:
    check = fan_check(thermal_data(80, 0), ctx_factory())
    assert check.status is Status.WARN
    assert "0 RPM" in check.evidence


def test_slow_fan_with_high_temp_warns(ctx_factory) -> None:
    check = fan_check(thermal_data(80, 100), ctx_factory(fan_min_rpm=200))
    assert check.status is Status.WARN
    assert "por debajo de 200 RPM" in check.evidence


def test_fast_fan_is_ok(ctx_factory) -> None:
    check = fan_check(thermal_data(80, 3000), ctx_factory(fan_min_rpm=200))
    assert check.status is Status.OK
    assert "3000 RPM" in check.evidence


def test_slow_fan_at_low_temp_is_ok(ctx_factory) -> None:
    check = fan_check(thermal_data(40, 100), ctx_factory(fan_min_rpm=200))
    assert check.status is Status.OK


def test_no_fans_is_skipped(ctx_factory) -> None:
    data = {
        "hwmon": [{"chip": "test", "temps": [{"label": "CPU", "temp_c": 40}], "fans": []}],
        "zones": [],
    }
    assert fan_check(data, ctx_factory()).status is Status.SKIP


def test_critical_temperature_fails(ctx_factory) -> None:
    checks = thermal.analyze(thermal_data(95, 3000, crit_c=90), ctx_factory())
    check = next(c for c in checks if c.id == "thermal.limits")

    assert check.status is Status.FAIL
    assert check.severity is Severity.CRITICAL


def test_no_sensors_is_unavailable(ctx_factory) -> None:
    checks = thermal.analyze({"hwmon": [], "zones": []}, ctx_factory())
    assert checks[0].status is Status.UNAVAILABLE
