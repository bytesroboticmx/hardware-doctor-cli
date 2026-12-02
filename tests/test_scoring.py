from __future__ import annotations

from hwdoctor.core.models import Check, Severity, Status, Verdict
from hwdoctor.core.scoring import compute


def make(status: Status, severity: Severity = Severity.MEDIUM, check_id: str = "x") -> Check:
    return Check(
        id=check_id,
        component="test",
        title="test",
        status=status,
        severity=severity,
    )


def test_all_ok_is_apto() -> None:
    verdict, score, completeness = compute([make(Status.OK), make(Status.OK)])
    assert verdict == Verdict.APTO
    assert score == 100.0
    assert completeness == 1.0


def test_critical_fail_is_no_apto() -> None:
    verdict, score, _ = compute(
        [make(Status.OK), make(Status.FAIL, Severity.CRITICAL, "f")]
    )
    assert verdict == Verdict.NO_APTO
    assert score < 100


def test_low_fail_is_revisar() -> None:
    verdict, _, _ = compute([make(Status.OK), make(Status.FAIL, Severity.LOW, "f")])
    assert verdict == Verdict.REVISAR


def test_warning_is_apto_con_avisos() -> None:
    verdict, _, _ = compute([make(Status.OK), make(Status.WARN, Severity.MEDIUM, "w")])
    assert verdict == Verdict.APTO_CON_AVISOS


def test_high_severity_warning_does_not_trigger_no_apto() -> None:
    verdict, _, _ = compute([make(Status.OK), make(Status.WARN, Severity.HIGH, "w")])
    assert verdict == Verdict.APTO_CON_AVISOS


def test_many_unavailable_is_incompleto() -> None:
    checks = [make(Status.UNAVAILABLE, Severity.HIGH, f"u{i}") for i in range(3)]
    checks.append(make(Status.OK, Severity.HIGH, "ok"))
    verdict, _, completeness = compute(checks)
    assert verdict == Verdict.INCOMPLETO
    assert completeness == 0.25


def test_skip_does_not_reduce_completeness() -> None:
    checks = [make(Status.OK, Severity.HIGH, "ok"), make(Status.SKIP, Severity.HIGH, "s")]
    verdict, _, completeness = compute(checks)
    assert verdict == Verdict.APTO
    assert completeness == 1.0


def test_no_checks_is_incompleto() -> None:
    verdict, score, completeness = compute([])
    assert verdict == Verdict.INCOMPLETO
    assert score == 100.0
    assert completeness == 1.0


def test_confidence_reduces_score() -> None:
    check = make(Status.OK, Severity.HIGH, "ok")
    check.confidence = 0.5
    _, score, _ = compute([check])
    assert score == 50.0


def test_confidence_is_clamped() -> None:
    check = make(Status.OK, Severity.HIGH, "ok")
    check.confidence = 2.0
    assert compute([check])[1] == 100.0
    check.confidence = -1.0
    assert compute([check])[1] == 0.0


def test_info_checks_do_not_penalize_score() -> None:
    checks = [make(Status.OK, Severity.HIGH, "ok"), make(Status.FAIL, Severity.INFO, "info")]
    verdict, score, completeness = compute(checks)
    assert verdict == Verdict.REVISAR
    assert score == 100.0
    assert completeness == 1.0


def test_unavailable_does_not_lower_score() -> None:
    checks = [
        make(Status.OK, Severity.HIGH, "ok1"),
        make(Status.OK, Severity.HIGH, "ok2"),
        make(Status.UNAVAILABLE, Severity.LOW, "u"),
    ]
    verdict, score, completeness = compute(checks)
    assert verdict == Verdict.APTO
    assert score == 100.0
    assert completeness == 0.92


def test_critical_fail_wins_over_other_fails() -> None:
    checks = [
        make(Status.FAIL, Severity.CRITICAL, "crit"),
        make(Status.FAIL, Severity.LOW, "low"),
        make(Status.UNAVAILABLE, Severity.HIGH, "u"),
    ]
    assert compute(checks)[0] is Verdict.NO_APTO
