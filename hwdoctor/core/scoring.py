from __future__ import annotations

from .models import (
    SEVERITY_WEIGHT,
    STATUS_FACTOR,
    Check,
    Severity,
    Status,
    Verdict,
)


def compute(checks: list[Check]) -> tuple[Verdict, float, float]:
    """Calcula veredicto, puntuacion 0-100 y completitud 0-1.

    Los checks informativos (peso 0) y los no computables (UNAVAILABLE/SKIP)
    no penalizan la puntuacion, pero los no disponibles reducen la completitud.
    """
    total_weight = 0
    available_weight = 0
    earned = 0.0

    for check in checks:
        weight = SEVERITY_WEIGHT.get(check.severity, 0)
        if weight <= 0 or check.status == Status.SKIP:
            continue
        total_weight += weight
        factor = STATUS_FACTOR.get(check.status)
        if factor is None:
            continue
        available_weight += weight
        earned += weight * factor * max(0.0, min(1.0, check.confidence))

    score = (earned / available_weight * 100.0) if available_weight else 100.0
    completeness = (available_weight / total_weight) if total_weight else 1.0

    fails = [c for c in checks if c.status == Status.FAIL]
    warns = [c for c in checks if c.status == Status.WARN]
    critical_fail = any(
        c.severity in (Severity.HIGH, Severity.CRITICAL) for c in fails
    )

    if critical_fail:
        verdict = Verdict.NO_APTO
    elif fails:
        verdict = Verdict.REVISAR
    elif total_weight == 0 or completeness < 0.6:
        verdict = Verdict.INCOMPLETO
    elif warns:
        verdict = Verdict.APTO_CON_AVISOS
    else:
        verdict = Verdict.APTO

    return verdict, round(score, 1), round(completeness, 2)
