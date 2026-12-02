from __future__ import annotations

from typer.testing import CliRunner

from hwdoctor import cli
from hwdoctor.core.models import Status, Verdict

runner = CliRunner()


def test_version() -> None:
    result = runner.invoke(cli.app, ["version"])
    assert result.exit_code == 0
    assert "hwdoctor 0.1.0" in result.output


def test_profiles_lists_builtins() -> None:
    result = runner.invoke(cli.app, ["profiles"])
    assert result.exit_code == 0
    assert "google-treeya" in result.output
    assert "default" in result.output


def test_scan_exports_json_and_uses_exit_code(monkeypatch, tmp_path, report_factory) -> None:
    seen: dict = {}

    def fake_run_scan(**kwargs):
        seen.update(kwargs)
        return report_factory(verdict=Verdict.REVISAR)

    monkeypatch.setattr(cli, "run_scan", fake_run_scan)
    target = tmp_path / "informe.json"

    result = runner.invoke(cli.app, ["scan", "--no-save", "--json", str(target)])

    assert result.exit_code == 2, result.output
    assert target.exists()
    assert seen["mode"] == "quick"
    assert seen["save"] is False


def test_scan_apto_returns_zero(monkeypatch, report_factory) -> None:
    monkeypatch.setattr(cli, "run_scan", lambda **kwargs: report_factory())
    assert runner.invoke(cli.app, ["scan", "--no-save"]).exit_code == 0


def test_report_command_exports_json(monkeypatch, tmp_path, report_factory) -> None:
    report = report_factory()
    monkeypatch.setattr(cli.history, "get_report", lambda run_id: report.to_dict())
    target = tmp_path / "informe.json"

    result = runner.invoke(cli.app, ["report", "r-test", "-f", "json", "-o", str(target)])

    assert result.exit_code == 0, result.output
    assert target.exists()


def test_history_without_runs(monkeypatch) -> None:
    monkeypatch.setattr(cli.history, "list_runs", lambda **kwargs: [])
    result = runner.invoke(cli.app, ["history"])
    assert result.exit_code == 0
    assert "Sin ejecuciones guardadas" in result.output


def test_compare_shows_changes(monkeypatch, report_factory, make_check) -> None:
    before = report_factory(checks=[make_check("cpu.temp", Status.OK)]).to_dict()
    after = report_factory(checks=[make_check("cpu.temp", Status.FAIL)]).to_dict()
    monkeypatch.setattr(
        cli.history, "get_report", lambda run_id: before if run_id == "a" else after
    )

    result = runner.invoke(cli.app, ["compare", "a", "b"])

    assert result.exit_code == 0, result.output
    assert "Delta de puntuacion" in result.output
    assert "cpu.temp" in result.output


def test_doctor_checks_dependencies(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(cli, "db_path", lambda: tmp_path / "hwd.db")
    monkeypatch.setattr(cli.history, "list_runs", lambda **kwargs: [])

    result = runner.invoke(cli.app, ["doctor"])

    assert result.exit_code == 0, result.output
    assert "yaml (pyyaml)" in result.output
    assert "Historial accesible" in result.output
