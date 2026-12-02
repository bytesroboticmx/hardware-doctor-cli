from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from typing import Any, Iterator

from . import config
from .models import Report


_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    machine_id TEXT NOT NULL,
    machine_label TEXT,
    created_at TEXT NOT NULL,
    mode TEXT,
    verdict TEXT,
    score REAL,
    profile TEXT,
    report_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_runs_machine ON runs(machine_id, created_at);
CREATE INDEX IF NOT EXISTS idx_runs_created ON runs(created_at);
"""


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(config.db_path())
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    return conn


@contextmanager
def _connection() -> Iterator[sqlite3.Connection]:
    """Transaccion con cierre garantizado (with conn no cierra la conexion)."""
    conn = _connect()
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def save_report(report: Report) -> str:
    payload = json.dumps(report.to_dict(), ensure_ascii=False)
    label = f"{report.machine.vendor} {report.machine.model}".strip()
    with _connection() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO runs
                (id, machine_id, machine_label, created_at, mode, verdict, score, profile, report_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                report.run.id,
                report.machine.machine_id,
                label,
                report.run.started_at,
                report.run.mode,
                report.verdict.value,
                report.score,
                report.run.profile,
                payload,
            ),
        )
    return report.run.id


def get_report(run_id: str) -> dict[str, Any] | None:
    with _connection() as conn:
        row = conn.execute(
            "SELECT report_json FROM runs WHERE id = ?", (run_id,)
        ).fetchone()
    if not row:
        return None
    return json.loads(row["report_json"])


def list_runs(limit: int = 20, machine_id: str | None = None) -> list[dict[str, Any]]:
    query = (
        "SELECT id, machine_id, machine_label, created_at, mode, verdict, score, profile "
        "FROM runs "
    )
    params: list[Any] = []
    if machine_id:
        query += "WHERE machine_id = ? "
        params.append(machine_id)
    query += "ORDER BY created_at DESC LIMIT ?"
    params.append(limit)
    with _connection() as conn:
        rows = conn.execute(query, params).fetchall()
    return [dict(row) for row in rows]


def latest_for_machine(machine_id: str) -> dict[str, Any] | None:
    runs = list_runs(limit=1, machine_id=machine_id)
    if not runs:
        return None
    return get_report(runs[0]["id"])


def compare_reports(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    checks_before = {c["id"]: c for c in before.get("checks", [])}
    checks_after = {c["id"]: c for c in after.get("checks", [])}
    changed: list[dict[str, Any]] = []
    for check_id in sorted(set(checks_before) | set(checks_after)):
        old = checks_before.get(check_id)
        new = checks_after.get(check_id)
        old_status = old["status"] if old else "NUEVO"
        new_status = new["status"] if new else "AUSENTE"
        if old_status != new_status:
            changed.append(
                {
                    "id": check_id,
                    "title": (new or old or {}).get("title", check_id),
                    "before": old_status,
                    "after": new_status,
                    "severity": (new or old or {}).get("severity", "info"),
                }
            )
    return {
        "before": {
            "id": before.get("run", {}).get("id"),
            "verdict": before.get("verdict"),
            "score": before.get("score"),
            "created_at": before.get("run", {}).get("started_at"),
        },
        "after": {
            "id": after.get("run", {}).get("id"),
            "verdict": after.get("verdict"),
            "score": after.get("score"),
            "created_at": after.get("run", {}).get("started_at"),
        },
        "score_delta": round(
            float(after.get("score") or 0) - float(before.get("score") or 0), 1
        ),
        "changed": changed,
    }
