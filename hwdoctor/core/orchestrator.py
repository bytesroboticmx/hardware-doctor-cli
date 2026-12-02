from __future__ import annotations

import logging
import secrets
import time
from datetime import datetime, timezone
from typing import Any, Callable

from ..collectors import identity
from . import history
from .context import Context
from .models import Check, MachineInfo, Report, RunInfo, Severity, Status, utcnow
from .profiles import DEFAULT_PROFILE, _deep_merge, available_profiles, load_profile
from .registry import all_components
from .scoring import compute

log = logging.getLogger("hwdoctor")

ProgressCallback = Callable[[str, str, int, int], None]


def _new_run_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return f"r-{stamp}-{secrets.token_hex(2)}"


def run_scan(
    mode: str = "quick",
    on_progress: ProgressCallback | None = None,
    verbose: bool = False,
    save: bool = True,
    profile_id: str | None = None,
) -> Report:
    started = time.monotonic()
    started_at = utcnow()
    ctx = Context.create(mode=mode, verbose=verbose)
    log.debug("modo=%s root=%s", mode, ctx.root)

    components = all_components()
    total = len(components)

    identity_data: dict[str, Any] = {}
    checks: list[Check] = []
    machine = MachineInfo()
    profile: dict[str, Any] = {}
    resolved_profile = "default"

    for index, module in enumerate(components, start=1):
        if on_progress:
            on_progress(module.ID, module.TITLE, index, total)
        try:
            if module.ID == identity.ID:
                data = identity.collect(ctx)
                identity_data = data
                machine = MachineInfo.from_identity(data)
                if profile_id:
                    chosen = next(
                        (p for p in available_profiles() if p.get("id") == profile_id), {}
                    )
                    profile = _deep_merge(DEFAULT_PROFILE, chosen)
                    profile["thresholds"] = _deep_merge(
                        DEFAULT_PROFILE["thresholds"], chosen.get("thresholds") or {}
                    )
                    profile["id"] = profile_id
                    resolved_profile = profile_id
                else:
                    resolved_profile, profile = load_profile(machine)
                ctx.profile = profile
                ctx.profile_id = resolved_profile
                ctx.machine = machine
            else:
                data = module.collect(ctx)
            checks.extend(module.analyze(data, ctx))
        except Exception as exc:  # un componente roto no debe tumbar el escaneo
            log.exception("fallo en componente %s", module.ID)
            checks.append(
                Check(
                    id=f"{module.ID}.internal_error",
                    component=module.ID,
                    title=f"Error interno en {module.TITLE}",
                    status=Status.UNAVAILABLE,
                    severity=Severity.MEDIUM,
                    evidence=f"{type(exc).__name__}: {exc}",
                    recommendation="Reportar este error con el log de la herramienta.",
                )
            )

    finished_at = utcnow()
    run = RunInfo(
        id=_new_run_id(),
        mode=mode,
        started_at=started_at,
        finished_at=finished_at,
        duration_s=time.monotonic() - started,
        root=ctx.root,
        hostname=machine.hostname,
        profile=resolved_profile,
    )
    report = Report(machine=machine, run=run, checks=checks)
    report.verdict, report.score, report.completeness = compute(checks)
    report.known_issues = [str(issue) for issue in (profile.get("known_issues") or [])]

    if save:
        try:
            history.save_report(report)
        except Exception:
            log.exception("no se pudo guardar el informe en el historial")

    return report
