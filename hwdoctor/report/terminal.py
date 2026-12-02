from __future__ import annotations

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from ..core.models import Report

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

SEVERITY_STYLE = {
    "info": "dim",
    "low": "cyan",
    "medium": "yellow",
    "high": "red",
    "critical": "bold red",
}


def render(report: Report, console: Console | None = None, show_all: bool = False) -> None:
    console = console or Console()
    data = report.to_dict()
    machine = data["machine"]
    run = data["run"]
    summary = data["summary"]
    verdict = data["verdict"]

    header = Text()
    header.append(f"{machine['vendor']} {machine['model']}\n", style="bold")
    header.append(
        f"{machine['os_name']} | kernel {machine['kernel']} | "
        f"perfil {run['profile']} | {'root' if run['root'] else 'usuario'}\n",
        style="dim",
    )
    header.append("Veredicto: ", style="bold")
    header.append(verdict, style=VERDICT_STYLE.get(verdict, "bold"))
    header.append(
        f"   Puntuacion: {data['score']:.1f}/100"
        f"   Completitud: {data['completeness'] * 100:.0f}%"
        f"   Duracion: {run['duration_s']:.1f}s"
    )
    console.print(Panel(header, title="hwdoctor", border_style="blue"))

    if show_all:
        table = Table(title="Todos los checks", expand=True)
        table.add_column("Componente", style="cyan", no_wrap=True)
        table.add_column("Check", ratio=2)
        table.add_column("Estado", no_wrap=True)
        table.add_column("Sev.", no_wrap=True)
        for check in data["checks"]:
            status = check["status"]
            table.add_row(
                check["component"],
                check["title"],
                Text(status, style=STATUS_STYLE.get(status, "")),
                Text(check["severity"], style=SEVERITY_STYLE.get(check["severity"], "")),
            )
        console.print(table)

    issues = [
        check
        for check in data["checks"]
        if check["status"] in ("WARN", "FAIL", "UNAVAILABLE")
    ]
    console.print("\n[bold]Hallazgos[/bold]")
    if not issues:
        console.print("  [green]Ninguno: todos los checks disponibles han pasado.[/green]")
    for check in issues:
        line = Text()
        line.append(f"  {check['status']:<11}", style=STATUS_STYLE.get(check["status"], ""))
        line.append(f" {check['component']:<10}", style="cyan")
        line.append(f" {check['title']}", style="bold")
        line.append(f"  ({check['severity']})", style="dim")
        console.print(line)
        console.print(Text(f"      {check['evidence']}", style="dim"))
        if check["recommendation"]:
            console.print(Text(f"      -> {check['recommendation']}", style="cyan"))

    if report.known_issues:
        console.print("\n[bold]Problemas conocidos del perfil[/bold]")
        for issue in report.known_issues:
            console.print(f"  - {issue}")

    counts = summary["by_status"]
    console.print(
        "\n[bold]Resumen:[/bold] "
        f"[green]{counts.get('OK', 0)} OK[/green] | "
        f"[yellow]{counts.get('WARN', 0)} avisos[/yellow] | "
        f"[red]{counts.get('FAIL', 0)} fallos[/red] | "
        f"[dim]{counts.get('UNAVAILABLE', 0)} no disponibles[/dim] | "
        f"[cyan]{counts.get('SKIP', 0)} omitidos[/cyan]"
    )
