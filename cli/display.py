"""Rich terminal output formatting for Investor Tracker."""

from rich.console import Console
from rich.panel import Panel

console = Console()


def print_header():
    """Print the application banner."""
    console.print()
    console.print(
        Panel(
            "[bold cyan]Investor Tracker Agent[/bold cyan]\n"
            "[dim]Find & approach Israeli investors via LinkedIn[/dim]",
            border_style="cyan",
        )
    )


def print_success(message: str):
    console.print(f"[green]✓[/green] {message}")


def print_error(message: str):
    console.print(f"[red]✗[/red] {message}")


def print_warning(message: str):
    console.print(f"[yellow]![/yellow] {message}")


def print_info(message: str):
    console.print(f"[cyan]i[/cyan] {message}")
