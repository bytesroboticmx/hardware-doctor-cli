from __future__ import annotations

from datetime import datetime

from rich.text import Text
from textual.app import App, ComposeResult
from textual.widgets import DataTable, Footer, Header, Static

from ..core.config import exports_dir
from ..core.models import Report
from ..core.orchestrator import run_scan
from ..report import html_report, json_report

STATUS_STYLE = {
    "OK": "green",
    "WARN": "yellow",
    "FAIL": "bold red",
    "UNAVAILABLE": "dim",
    "SKIP": "cyan",
}
VERDICT_STYLE = {
    "APTO": "bold green",
    "APTO_CON_AVISOS": "bold yellow",
    "REVISAR": "bold dark_orange",
    "NO_APTO": "bold red",
    "INCOMPLETO": "bold blue",
}


class HwDoctorApp(App):
    TITLE = "hwdoctor"
    SUB_TITLE = "Diagnostico de hardware (solo lectura)"
    CSS = """
    #summary {
        height: auto;
        padding: 1 2;
        background: $panel;
        border-bottom: solid $accent;
    }
    #checks {
        height: 1fr;
    }
    #detail {
        height: 8;
        padding: 1 2;
        border-top: solid $accent;
        background: $surface;
    }
    """
    BINDINGS = [
        ("r", "rescan", "Reescanear"),
        ("e", "export_json", "JSON"),
        ("h", "export_html", "HTML"),
        ("q", "quit", "Salir"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.report: Report | None = None
        self._checks = {}

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Static("Preparando diagnostico...", id="summary")
        yield DataTable(id="checks", cursor_type="row", zebra_stripes=True)
        yield Static("Selecciona un check para ver el detalle.", id="detail")
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one(DataTable)
        table.add_columns("Componente", "Check", "Estado", "Severidad")
        self.run_worker(self._scan, thread=True)

    def _scan(self) -> None:
        try:
            report = run_scan(mode="quick", save=True)
        except Exception as exc:  # pragma: no cover - defensa en TUI
            self.call_from_thread(self._show_error, exc)
            return
        self.call_from_thread(self._populate, report)

    def _show_error(self, exc: Exception) -> None:
        self.query_one("#summary", Static).update(
            Text(f"Error durante el escaneo: {exc}", style="bold red")
        )

    def _populate(self, report: Report) -> None:
        self.report = report
        table = self.query_one(DataTable)
        table.clear()
        self._checks.clear()
        for check in report.checks:
            key = check.id
            self._checks[key] = check
            table.add_row(
                check.component,
                check.title,
                Text(check.status.value, style=STATUS_STYLE.get(check.status.value, "")),
                Text(check.severity.value),
                key=key,
            )

        verdict = report.verdict.value
        summary = Text()
        summary.append(f"{report.machine.vendor} {report.machine.model}\n", style="bold")
        summary.append(f"Perfil {report.run.profile} | {report.run.id}\n", style="dim")
        summary.append("Veredicto: ", style="bold")
        summary.append(verdict, style=VERDICT_STYLE.get(verdict, "bold"))
        summary.append(
            f"   Puntuacion {report.score:.1f}/100"
            f"   Completitud {report.completeness * 100:.0f}%"
            f"   {report.run.duration_s:.1f}s"
        )
        self.query_one("#summary", Static).update(summary)
        self.notify(
            f"Diagnostico completado: {verdict}",
            severity="information" if verdict.startswith("APTO") else "warning",
        )

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        key = str(event.row_key.value) if event.row_key is not None else ""
        check = self._checks.get(key)
        detail = self.query_one("#detail", Static)
        if not check:
            detail.update("Selecciona un check para ver el detalle.")
            return
        text = Text()
        text.append(f"{check.title}\n", style="bold")
        text.append(f"{check.evidence}\n")
        if check.recommendation:
            text.append(f"-> {check.recommendation}", style="italic cyan")
        detail.update(text)

    def action_rescan(self) -> None:
        table = self.query_one(DataTable)
        table.clear()
        self._checks.clear()
        self.query_one("#detail", Static).update("Escaneando...")
        self.run_worker(self._scan, thread=True)

    def action_export_json(self) -> None:
        if not self.report:
            self.notify("Aun no hay informe.", severity="warning")
            return
        target = exports_dir() / f"{self.report.run.id}.json"
        json_report.write(self.report, target)
        self.notify(f"JSON: {target}")

    def action_export_html(self) -> None:
        if not self.report:
            self.notify("Aun no hay informe.", severity="warning")
            return
        target = exports_dir() / f"{self.report.run.id}.html"
        html_report.write(self.report, target)
        self.notify(f"HTML: {target}")
