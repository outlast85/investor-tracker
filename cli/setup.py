"""Onboarding wizard and settings configuration.

Handles first-run setup (founder profile, startup info, preferences),
pitch deck input/loading, and LLM provider selection.
"""

from pathlib import Path

import questionary
from rich.console import Console

from core.config import load_config, save_config, PROJECT_DIR

console = Console()


def run_onboarding():
    """Run the first-run onboarding wizard for all config sections."""
    console.print()
    console.print("[bold cyan]Welcome to Investor Tracker![/bold cyan]")
    console.print("Let's set up your profile and startup info.\n")

    config = load_config()

    config = _edit_founder_profile(config)
    config = _edit_startup_info(config)
    config = _edit_pitch_deck(config)
    config = _edit_investor_preferences(config)
    config = _edit_llm_provider(config)

    save_config(config)
    console.print("\n[green]✓[/green] Setup complete! Your config has been saved.\n")
    return config


def edit_founder_profile():
    """Edit founder profile settings."""
    config = load_config()
    config = _edit_founder_profile(config)
    save_config(config)
    console.print("[green]✓[/green] Founder profile updated.")
    return config


def edit_startup_info():
    """Edit startup information settings."""
    config = load_config()
    config = _edit_startup_info(config)
    save_config(config)
    console.print("[green]✓[/green] Startup info updated.")
    return config


def edit_preferences():
    """Edit investor preference settings."""
    config = load_config()
    config = _edit_investor_preferences(config)
    save_config(config)
    console.print("[green]✓[/green] Preferences updated.")
    return config


def edit_pitch_deck():
    """Edit pitch deck configuration."""
    config = load_config()
    config = _edit_pitch_deck(config)
    save_config(config)
    console.print("[green]✓[/green] Pitch deck updated.")
    return config


def edit_llm_provider():
    """Edit LLM provider configuration."""
    config = load_config()
    config = _edit_llm_provider(config)
    save_config(config)
    console.print("[green]✓[/green] LLM provider updated.")
    return config


def _edit_founder_profile(config: dict) -> dict:
    """Interactive founder profile editor."""
    console.print("[bold]Founder Profile[/bold]")

    founder = config.get("founder", {})

    founder["name"] = questionary.text(
        "Your name:",
        default=founder.get("name", ""),
    ).ask() or founder.get("name", "")

    founder["role"] = questionary.text(
        "Your role (e.g., CEO & Co-founder):",
        default=founder.get("role", ""),
    ).ask() or founder.get("role", "")

    founder["linkedin_url"] = questionary.text(
        "Your LinkedIn URL:",
        default=founder.get("linkedin_url", ""),
    ).ask() or founder.get("linkedin_url", "")

    console.print("[dim]Enter your background/resume (press Enter twice to finish):[/dim]")
    current_bg = founder.get("background", "")
    if current_bg:
        console.print(f"[dim]Current: {current_bg[:100]}...[/dim]")

    bg_input = questionary.text(
        "Background (paste or type, leave empty to keep current):",
        default="",
        multiline=True,
    ).ask()
    if bg_input:
        founder["background"] = bg_input.strip()

    expertise_input = questionary.text(
        "Areas of expertise (comma-separated, e.g., product, engineering, sales):",
        default=", ".join(founder.get("expertise", [])),
    ).ask() or ""
    founder["expertise"] = [e.strip() for e in expertise_input.split(",") if e.strip()]

    config["founder"] = founder
    return config


def _edit_startup_info(config: dict) -> dict:
    """Interactive startup info editor."""
    console.print("\n[bold]Startup Info[/bold]")

    startup = config.get("startup", {})

    startup["name"] = questionary.text(
        "Startup name:",
        default=startup.get("name", ""),
    ).ask() or startup.get("name", "")

    startup["description"] = questionary.text(
        "One-line description:",
        default=startup.get("description", ""),
    ).ask() or startup.get("description", "")

    startup["industry"] = questionary.text(
        "Industry:",
        default=startup.get("industry", "B2B SaaS"),
    ).ask() or startup.get("industry", "B2B SaaS")

    startup["funding_stage"] = questionary.select(
        "Funding stage:",
        choices=["Pre-seed", "Seed", "Series A", "Series B+"],
        default=startup.get("funding_stage") or "Pre-seed",
    ).ask() or startup.get("funding_stage", "")

    startup["pitch_summary"] = questionary.text(
        "Pitch summary (2-3 sentences):",
        default=startup.get("pitch_summary", ""),
        multiline=True,
    ).ask() or startup.get("pitch_summary", "")

    config["startup"] = startup
    return config


def _edit_pitch_deck(config: dict) -> dict:
    """Interactive pitch deck input — PDF path or pasted text."""
    console.print("\n[bold]Pitch Deck (optional)[/bold]")
    console.print("[dim]Provide a pitch deck PDF for better message personalization.[/dim]")

    startup = config.get("startup", {})
    current_path = startup.get("pitch_deck_path", "")

    if current_path:
        console.print(f"[dim]Current pitch deck: {current_path}[/dim]")

    choice = questionary.select(
        "Pitch deck input:",
        choices=[
            "Provide PDF path",
            "Paste pitch text (into pitch_summary)",
            "Skip / keep current",
        ],
    ).ask()

    if choice == "Provide PDF path":
        path_input = questionary.text(
            "Path to pitch deck PDF:",
            default=current_path,
        ).ask() or ""

        if path_input:
            path = Path(path_input)
            if not path.is_absolute():
                path = PROJECT_DIR / path

            if path.exists() and path.suffix.lower() == ".pdf":
                startup["pitch_deck_path"] = str(path)
                # Try to extract and show a preview
                try:
                    from core.config import _extract_pdf_text
                    text = _extract_pdf_text(str(path))
                    console.print(f"[green]✓[/green] PDF loaded ({len(text)} chars extracted)")
                    if text:
                        console.print(f"[dim]Preview: {text[:200]}...[/dim]")
                except Exception as e:
                    console.print(f"[yellow]![/yellow] Could not extract text: {e}")
                    startup["pitch_deck_path"] = str(path)
            else:
                console.print("[red]✗[/red] File not found or not a PDF.")

    elif choice and "Paste" in choice:
        text = questionary.text(
            "Paste your pitch text:",
            multiline=True,
        ).ask()
        if text:
            startup["pitch_summary"] = text.strip()
            console.print(f"[green]✓[/green] Pitch text saved ({len(text.strip())} chars)")

    config["startup"] = startup
    return config


def _edit_llm_provider(config: dict) -> dict:
    """Interactive LLM provider selection."""
    console.print("\n[bold]LLM Provider[/bold]")

    llm = config.get("llm", {})
    current = llm.get("provider", "openai")

    provider = questionary.select(
        "Choose LLM provider:",
        choices=[
            questionary.Choice("OpenAI (GPT-4)", value="openai"),
            questionary.Choice("Anthropic (Claude)", value="anthropic"),
        ],
        default=current,
    ).ask() or current

    llm["provider"] = provider

    model = questionary.text(
        "Model name (leave empty for auto-select):",
        default=llm.get("model", ""),
    ).ask() or ""
    llm["model"] = model

    config["llm"] = llm
    return config


def _edit_investor_preferences(config: dict) -> dict:
    """Interactive investor preferences editor."""
    console.print("\n[bold]Investor Preferences[/bold]")

    prefs = config.get("investor_preferences", {})

    prefs["geography"] = questionary.text(
        "Target geography:",
        default=prefs.get("geography", "Israel"),
    ).ask() or prefs.get("geography", "Israel")

    types_input = questionary.checkbox(
        "Investor types:",
        choices=[
            questionary.Choice("Angel investors", value="angel", checked="angel" in prefs.get("types", [])),
            questionary.Choice("VCs", value="vc", checked="vc" in prefs.get("types", [])),
            questionary.Choice("Micro-VCs", value="micro-vc", checked="micro-vc" in prefs.get("types", [])),
        ],
    ).ask()
    if types_input:
        prefs["types"] = types_input

    stages_input = questionary.checkbox(
        "Stage focus:",
        choices=[
            questionary.Choice("Pre-seed", value="pre-seed", checked="pre-seed" in prefs.get("stage_focus", [])),
            questionary.Choice("Seed", value="seed", checked="seed" in prefs.get("stage_focus", [])),
            questionary.Choice("Series A", value="series-a", checked="series-a" in prefs.get("stage_focus", [])),
        ],
    ).ask()
    if stages_input:
        prefs["stage_focus"] = stages_input

    industries_input = questionary.text(
        "Target industries (comma-separated):",
        default=", ".join(prefs.get("industries", ["B2B SaaS", "enterprise software", "devtools"])),
    ).ask() or ""
    prefs["industries"] = [i.strip() for i in industries_input.split(",") if i.strip()]

    config["investor_preferences"] = prefs
    return config
