from __future__ import annotations

import json

from rich.console import Console

from hwdoctor.core.models import Report, Status, Verdict
from hwdoctor.report import html_report, json_report, terminal


def test_json_roundtrip(report_factory, make_check, tmp_path) -> None:
    report = report_factory(
        checks=[make_check("cpu.mce", Status.FAIL, evidence="MCE detectado")],
        verdict=Verdict.NO_APTO,
        known_issues=["problema conocido"],
    )
    path = json_report.write(report, tmp_path / "informe.json")
    restored = Report.from_dict(json.loads(path.read_text(encoding="utf-8")))

    assert path.exists()
    assert restored.verdict is Verdict.NO_APTO
    assert restored.known_issues == ["problema conocido"]
    assert restored.checks[0].evidence == "MCE detectado"


def test_html_report_contains_verdict_checks_and_known_issues(report_factory, make_check) -> None:
    report = report_factory(
        checks=[make_check("cpu.mce", Status.FAIL, evidence="MCE detectado")],
        verdict=Verdict.NO_APTO,
        known_issues=["problema conocido"],
    )
    html = html_report.render(report)

    assert "<!doctype html>" in html
    assert "NO APTO" in html
    assert "cpu.mce" in html or "MCE detectado" in html
    assert "problema conocido" in html
    assert "hwd/1.0" in html


def test_terminal_report_shows_findings_and_known_issues(report_factory, make_check) -> None:
    report = report_factory(
        checks=[make_check("cpu.mce", Status.FAIL, evidence="MCE detectado")],
        verdict=Verdict.NO_APTO,
        known_issues=["problema conocido"],
    )
    console = Console(record=True, width=120)

    terminal.render(report, console=console, show_all=True)
    output = console.export_text()

    assert "NO_APTO" in output
    assert "MCE detectado" in output
    assert "problema conocido" in output
    assert "Resumen:" in output


def test_html_write_creates_parents(report_factory, tmp_path) -> None:
    target = tmp_path / "anidado" / "informe.html"
    html_report.write(report_factory(), target)
    assert target.exists()
