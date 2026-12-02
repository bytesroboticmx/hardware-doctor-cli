from __future__ import annotations

import logging
import sys
from pathlib import Path

import typer
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn, TimeElapsedColumn
from rich.table import Table

from . import __version__
from .core import history
from .core.config import db_path, exports_dir
from .core.models import Report, Verdict
from .core.orchestrator import run_scan
from .core.privileges import privilege_hint
from .core.profiles import available_profiles
from .core.registry import component_ids
from .core.utils import which
from .report import html_report, json_report, terminal

app = typer.Typer(
    name="hwd",
    help="Diagnostico de hardware defectuoso (Linux, solo lectura).",
    no_args_is_help=True,
    add_completion=False,
)
console = Console()

EXIT_CODES = {
    Verdict.APTO: 0,
    Verdict.APTO_CON_AVISOS: 0,
    Verdict.REVISAR: 2,
    Verdict.NO_APTO: 2,
    Verdict.INCOMPLETO: 3,
}


def _configure_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )


def _export(report: Report, json_path: str | None, html_path: str | None) -> None:
    if json_path:
        target = json_report.write(report, json_path)
        console.print(f"[green]JSON:[/green] {target}")
    if html_path:
        target = html_report.write(report, html_path)
        console.print(f"[green]HTML:[/green] {target}")


@app.command()
def scan(
    mode: str = typer.Option("quick", "--mode", "-m", help="quick o full"),
    json_path: str = typer.Option(None, "--json", help="Exportar el informe a JSON"),
    html_path: str = typer.Option(None, "--html", help="Exportar el informe a HTML"),
    no_save: bool = typer.Option(False, "--no-save", help="No guardar en el historial"),
    show_all: bool = typer.Option(False, "--all", help="Mostrar tambien checks OK"),
    profile: str = typer.Option(None, "--profile", help="Forzar un perfil por id"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """Ejecuta un diagnostico de solo lectura."""
    _configure_logging(verbose)
    if mode not in ("quick", "full"):
        raise typer.BadParameter("mode debe ser 'quick' o 'full'")

    total = len(component_ids())
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        TimeElapsedColumn(),
        console=console,
        transient=True,
    ) as progress:
        task = progress.add_task("Iniciando diagnostico...", total=total)

        def on_progress(component: str, title: str, index: int, total_: int) -> None:
            progress.update(
                task,
                description=f"[cyan]{component}[/cyan] {title}",
                completed=index - 1,
                total=total_,
            )

        report = run_scan(
            mode=mode,
            on_progress=on_progress,
            verbose=verbose,
            save=not no_save,
            profile_id=profile,
        )
        progress.update(task, completed=total, description="Completado")

    terminal.render(report, console=console, show_all=show_all)
    if not no_save:
        console.print(f"[dim]Informe guardado: {report.run.id}[/dim]")
    _export(report, json_path, html_path)
    raise typer.Exit(code=EXIT_CODES.get(report.verdict, 1))


@app.command()
def tui() -> None:
    """Abre el panel interactivo."""
    if not sys.stdout.isatty():
        console.print("[red]La TUI necesita una terminal interactiva.[/red]")
        raise typer.Exit(code=1)
    from .tui.app import HwDoctorApp

    HwDoctorApp().run()


@app.command("report")
def report_cmd(
    run_id: str = typer.Argument(None, help="ID de ejecucion (por defecto, la ultima)"),
    output: str = typer.Option(None, "--output", "-o", help="Ruta de salida para HTML/JSON"),
    fmt: str = typer.Option("terminal", "--format", "-f", help="terminal, json o html"),
    show_all: bool = typer.Option(False, "--all"),
) -> None:
    """Muestra o exporta un informe guardado."""
    runs = history.list_runs(limit=1)
    if run_id is None:
        if not runs:
            console.print("[red]No hay informes guardados.[/red]")
            raise typer.Exit(code=1)
        run_id = runs[0]["id"]
    data = history.get_report(run_id)
    if not data:
        console.print(f"[red]No existe el informe {run_id}.[/red]")
        raise typer.Exit(code=1)
    report = Report.from_dict(data)
    if fmt == "terminal":
        terminal.render(report, console=console, show_all=show_all)
        return
    if not output:
        output = str(exports_dir() / f"{run_id}.{'json' if fmt == 'json' else 'html'}")
    if fmt == "json":
        console.print(f"[green]JSON:[/green] {json_report.write(report, output)}")
    elif fmt == "html":
        console.print(f"[green]HTML:[/green] {html_report.write(report, output)}")
    else:
        raise typer.BadParameter("format debe ser terminal, json o html")


@app.command("history")
def history_cmd(
    limit: int = typer.Option(20, "--limit", "-n"),
    machine: str = typer.Option(None, "--machine", help="Filtrar por machine_id"),
) -> None:
    """Lista las ejecuciones guardadas."""
    runs = history.list_runs(limit=limit, machine_id=machine)
    if not runs:
        console.print("[yellow]Sin ejecuciones guardadas.[/yellow]")
        return
    table = Table(title="Historial de diagnosticos")
    table.add_column("ID", style="cyan")
    table.add_column("Fecha")
    table.add_column("Equipo")
    table.add_column("Modo")
    table.add_column("Veredicto")
    table.add_column("Puntos", justify="right")
    for run in runs:
        table.add_row(
            run["id"],
            run["created_at"],
            run["machine_label"] or run["machine_id"],
            run["mode"],
            run["verdict"],
            f"{run['score']:.1f}",
        )
    console.print(table)


@app.command()
def compare(
    before: str = typer.Argument(..., help="ID de la ejecucion anterior"),
    after: str = typer.Argument(..., help="ID de la ejecucion posterior"),
) -> None:
    """Compara dos ejecuciones y muestra los cambios."""
    data_before = history.get_report(before)
    data_after = history.get_report(after)
    if not data_before or not data_after:
        console.print("[red]Alguna de las ejecuciones no existe.[/red]")
        raise typer.Exit(code=1)
    result = history.compare_reports(data_before, data_after)
    console.print(
        f"[bold]{result['before']['id']}[/bold] ({result['before']['verdict']}, "
        f"{result['before']['score']}) -> [bold]{result['after']['id']}[/bold] "
        f"({result['after']['verdict']}, {result['after']['score']})"
    )
    console.print(f"Delta de puntuacion: {result['score_delta']:+.1f}")
    if not result["changed"]:
        console.print("[green]Sin cambios de estado.[/green]")
        return
    table = Table(title="Cambios")
    table.add_column("Check")
    table.add_column("Antes")
    table.add_column("Ahora")
    table.add_column("Severidad")
    for change in result["changed"]:
        table.add_row(
            change["title"], change["before"], change["after"], change["severity"]
        )
    console.print(table)


@app.command()
def profiles() -> None:
    """Lista los perfiles de hardware disponibles."""
    table = Table(title="Perfiles")
    table.add_column("ID", style="cyan")
    table.add_column("Descripcion")
    table.add_column("Match")
    for profile in available_profiles():
        match = profile.get("match") or {}
        match_text = ", ".join(f"{k}={v}" for k, v in match.items()) or "(generico)"
        table.add_row(
            str(profile.get("id", "?")),
            str(profile.get("description", "")),
            match_text,
        )
    console.print(table)


@app.command()
def catalog() -> None:
    """Muestra componentes y herramientas externas."""
    table = Table(title="Componentes")
    table.add_column("Componente", style="cyan")
    table.add_column("Descripcion")
    for component_id in component_ids():
        table.add_row(component_id, _component_description(component_id))
    console.print(table)

    tools = [
        ("smartctl", "SMART SATA/NVMe"),
        ("nvme", "NVMe nativo"),
        ("mmc", "extcsd eMMC"),
        ("sensors", "sensores lm_sensors"),
        ("lspci", "bus PCI"),
        ("lsusb", "bus USB"),
        ("dmidecode", "DMI/BIOS y modulos RAM"),
        ("ethtool", "red"),
        ("iw", "Wi-Fi"),
        ("upower", "bateria"),
        ("badblocks", "escaneo de superficie (manual)"),
        ("memtester", "test de RAM (manual)"),
        ("stress-ng", "estres (manual)"),
    ]
    tools_table = Table(title="Herramientas del sistema")
    tools_table.add_column("Herramienta", style="cyan")
    tools_table.add_column("Uso")
    tools_table.add_column("Estado")
    for tool, purpose in tools:
        found = which(tool)
        tools_table.add_row(
            tool,
            purpose,
            f"[green]{found}[/green]" if found else "[yellow]no instalada[/yellow]",
        )
    console.print(tools_table)


def _component_description(component_id: str) -> str:
    descriptions = {
        "identity": "DMI, BIOS, serial y virtualizacion",
        "cpu": "modelo, microcodigo, MCE, temperatura y throttling",
        "memory": "ECC, paginas aisladas, modulos y disponibilidad",
        "storage": "SMART SATA/NVMe, eMMC extcsd, errores de E/S",
        "thermal": "sensores, limites y ventiladores",
        "battery": "salud, ciclos y estado de carga",
        "gpu": "driver, errores, temperatura y conectores",
        "network": "errores, enlace y firmware",
        "pci": "AER, enlaces PCIe y estabilidad USB",
    }
    return descriptions.get(component_id, "")


@app.command()
def doctor() -> None:
    """Comprueba que la propia herramienta funciona."""
    console.print(f"[bold]hwdoctor[/bold] {__version__}")
    console.print(f"Python: {sys.version.split()[0]}")
    console.print(f"Base de datos: {db_path()}")
    console.print(f"Privilegios: {privilege_hint()}")

    checks = [
        ("typer", _import_ok("typer")),
        ("rich", _import_ok("rich")),
        ("textual", _import_ok("textual")),
        ("jinja2", _import_ok("jinja2")),
        ("yaml (pyyaml)", _import_ok("yaml")),
    ]
    table = Table(title="Dependencias Python")
    table.add_column("Modulo")
    table.add_column("Estado")
    for name, ok in checks:
        table.add_row(name, "[green]ok[/green]" if ok else "[red]falta[/red]")
    console.print(table)

    try:
        history.list_runs(limit=1)
        console.print("[green]Historial accesible.[/green]")
    except Exception as exc:
        console.print(f"[red]Historial no accesible:[/red] {exc}")

    for tool in ("smartctl", "lspci", "lsusb", "sensors"):
        if not which(tool):
            console.print(f"[yellow]Aviso:[/yellow] {tool} no instalado; algunos checks no estaran disponibles.")


def _import_ok(name: str) -> bool:
    try:
        __import__(name)
        return True
    except ImportError:
        return False


@app.command()
def version() -> None:
    """Muestra la version."""
    console.print(f"hwdoctor {__version__}")


if __name__ == "__main__":
    app()
