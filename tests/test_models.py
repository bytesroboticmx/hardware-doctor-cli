from __future__ import annotations

from hwdoctor.core.models import (
    SCHEMA_VERSION,
    Check,
    MachineInfo,
    Report,
    Severity,
    Status,
    Verdict,
)


def test_machine_id_is_stable_and_uses_fallback() -> None:
    data = {"sys_vendor": "Fabrico", "product_name": "Modelo X", "product_serial": "S1"}
    first = MachineInfo.from_identity(data)
    second = MachineInfo.from_identity(data)

    assert first.machine_id.startswith("m-")
    assert len(first.machine_id) == 14
    assert first.machine_id == second.machine_id

    without_serial = MachineInfo.from_identity({**data, "product_serial": "", "board_name": "B1"})
    assert without_serial.machine_id != first.machine_id


def test_check_to_dict() -> None:
    check = Check(
        id="cpu.info",
        component="cpu",
        title="CPU",
        status=Status.WARN,
        severity=Severity.HIGH,
        confidence=0.456,
        evidence="evidencia",
        recommendation="recomendacion",
        requires_root=True,
        data={"x": 1},
    )
    payload = check.to_dict()

    assert payload["status"] == "WARN"
    assert payload["confidence"] == 0.46
    assert payload["requires_root"] is True
    assert payload["data"] == {"x": 1}


def test_report_summary(report_factory, make_check) -> None:
    report = report_factory(
        checks=[
            make_check("a", Status.OK, Severity.INFO),
            make_check("b", Status.WARN, Severity.MEDIUM),
            make_check("c", Status.FAIL, Severity.HIGH),
            make_check("d", Status.UNAVAILABLE, Severity.LOW),
            make_check("e", Status.SKIP, Severity.INFO),
        ]
    )
    summary = report.summary()

    assert summary["total"] == 5
    assert summary["by_status"] == {
        "OK": 1, "WARN": 1, "FAIL": 1, "UNAVAILABLE": 1, "SKIP": 1
    }
    assert summary["issues_by_severity"]["medium"] == 1
    assert summary["issues_by_severity"]["high"] == 1
    assert summary["issues_by_severity"]["low"] == 0


def test_report_dict_roundtrip(report_factory) -> None:
    report = report_factory(verdict=Verdict.REVISAR, known_issues=["fallo conocido"])
    payload = report.to_dict()
    restored = Report.from_dict(payload)

    assert payload["schema"] == SCHEMA_VERSION
    assert payload["known_issues"] == ["fallo conocido"]
    assert restored.verdict is Verdict.REVISAR
    assert restored.known_issues == ["fallo conocido"]
    assert restored.machine.machine_id == "m-test"
    assert len(restored.checks) == 1


def test_report_from_legacy_dict_without_known_issues(report_factory) -> None:
    payload = report_factory().to_dict()
    payload.pop("known_issues")
    assert Report.from_dict(payload).known_issues == []
