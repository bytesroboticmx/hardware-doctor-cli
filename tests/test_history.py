from __future__ import annotations

import sqlite3

import pytest

from hwdoctor.core import history
from hwdoctor.core.models import Status


@pytest.fixture
def db_path(tmp_path, monkeypatch):
    path = tmp_path / "hwdoctor.db"
    monkeypatch.setattr(history.config, "db_path", lambda: path)
    return path


def test_save_get_and_list(db_path, report_factory) -> None:
    report = report_factory()

    assert history.save_report(report) == report.run.id
    assert db_path.exists()

    data = history.get_report(report.run.id)
    assert data["verdict"] == "APTO"
    assert data["run"]["id"] == report.run.id

    runs = history.list_runs()
    assert runs[0]["id"] == report.run.id
    assert runs[0]["machine_label"] == "Fabrico Modelo X"

    assert history.latest_for_machine(report.machine.machine_id)["run"]["id"] == report.run.id
    assert history.get_report("no-existe") is None
    assert history.list_runs(machine_id="otra") == []


def test_compare_reports(report_factory, make_check) -> None:
    before = report_factory(checks=[make_check("cpu.temp", Status.OK)]).to_dict()
    after = report_factory(checks=[make_check("cpu.temp", Status.FAIL)]).to_dict()

    result = history.compare_reports(before, after)

    assert result["score_delta"] == 0.0
    assert result["changed"] == [
        {
            "id": "cpu.temp",
            "title": "cpu.temp",
            "before": "OK",
            "after": "FAIL",
            "severity": "medium",
        }
    ]


def test_compare_reports_without_changes(report_factory) -> None:
    report = report_factory().to_dict()
    assert history.compare_reports(report, report)["changed"] == []


def test_connections_are_closed(db_path, report_factory, monkeypatch) -> None:
    created: list[sqlite3.Connection] = []
    real_connect = history.sqlite3.connect

    def tracked_connect(*args, **kwargs):
        conn = real_connect(*args, **kwargs)
        created.append(conn)
        return conn

    monkeypatch.setattr(history.sqlite3, "connect", tracked_connect)
    report = report_factory()
    history.save_report(report)
    history.get_report(report.run.id)
    history.list_runs()

    assert created
    for conn in created:
        with pytest.raises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")
