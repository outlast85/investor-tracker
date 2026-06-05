"""Discovery pipeline orchestrator.

Coordinates running all discovery sources, deduplication, LinkedIn lookup,
and merging into the main investor pipeline. Provides both a "run all"
command and individual source execution.
"""

import asyncio
import random

from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn

from core.config import load_config
from discovery.dedup import dedup_all
from discovery.linkedin_lookup import batch_linkedin_lookup, merge_all_found
from intelligence.scorer import score_all_investors

_console = Console()


def get_enabled_sources(config: dict | None = None):
    """Return instantiated scraper objects for all enabled sources."""
    if config is None:
        config = load_config()

    discovery_config = config.get("discovery", {})
    if not discovery_config.get("enabled", True):
        return []

    sources_config = discovery_config.get("sources", {})

    # Import all source scrapers
    from discovery.sources.vc_team_pages import VCTeamPageScraper
    from discovery.sources.snc import SNCFinder
    from discovery.sources.crunchbase import CrunchbaseScraper
    from discovery.sources.angellist import AngelListScraper
    from discovery.sources.news_en import EnglishNewsMiner
    from discovery.sources.news_he import HebrewNewsMiner
    from discovery.sources.accelerators import AcceleratorScraper
    from discovery.sources.events import EventSpeakerScraper
    from discovery.sources.curated_lists import CuratedListScraper

    # Map source names to scraper classes
    source_map = {
        "vc_team_pages": VCTeamPageScraper,
        "snc": SNCFinder,
        "crunchbase": CrunchbaseScraper,
        "angellist": AngelListScraper,
        "news_en": EnglishNewsMiner,
        "news_he": HebrewNewsMiner,
        "accelerators": AcceleratorScraper,
        "events": EventSpeakerScraper,
        "curated_lists": CuratedListScraper,
    }

    enabled = []
    for name, scraper_class in source_map.items():
        source_cfg = sources_config.get(name, {})
        if source_cfg.get("enabled", True):
            enabled.append(scraper_class(config=config))

    return enabled


async def run_single_source(source) -> list[dict]:
    """Run a single discovery source and save results."""
    _console.print(f"\n[bold cyan]Running source: {source.source_name}[/bold cyan]")
    try:
        results = await source.discover()
        _console.print(f"[green]{source.source_name} complete: {len(results)} records[/green]")
        return results
    except Exception as e:
        _console.print(f"[red]{source.source_name} failed: {e}[/red]")
        return []


async def run_full_discovery(config: dict | None = None):
    """Run the full discovery pipeline: all sources → dedup → LinkedIn lookup → merge.

    This is the main entry point for the "Run all" CLI option.
    """
    if config is None:
        config = load_config()

    delays_config = config.get("discovery", {}).get("delays", {})
    between_sources = delays_config.get("between_sources", [5, 15])

    _console.print("\n[bold]Starting full discovery pipeline...[/bold]\n")

    # Step 1: Seed VC firm list (if not already done)
    _console.print("[bold]Step 1/5: Seeding VC firm list...[/bold]")
    from discovery.vc_firms import seed_vc_firms
    seed_stats = seed_vc_firms()
    _console.print(f"  VC firms: {seed_stats['new']} new, {seed_stats['existing']} existing\n")

    # Step 2: Run all enabled source scrapers
    _console.print("[bold]Step 2/5: Running discovery sources...[/bold]\n")
    sources = get_enabled_sources(config)

    if not sources:
        _console.print("[yellow]No discovery sources enabled.[/yellow]")
        return

    total_found = 0
    for i, source in enumerate(sources):
        results = await run_single_source(source)
        total_found += len(results)

        # Delay between sources
        if i < len(sources) - 1:
            delay = random.uniform(between_sources[0], between_sources[1])
            _console.print(f"  [dim]Waiting {delay:.0f}s before next source...[/dim]")
            await asyncio.sleep(delay)

    _console.print(f"\n[bold]Total discovered: {total_found} records[/bold]\n")

    # Step 3: Dedup across all discovered investors
    _console.print("[bold]Step 3/5: Deduplicating...[/bold]")
    dedup_stats = dedup_all()
    _console.print()

    # Step 4: LinkedIn lookup for investors without URL
    _console.print("[bold]Step 4/5: LinkedIn lookup...[/bold]")
    lookup_limit = config.get("discovery", {}).get("linkedin_lookup", {}).get("daily_limit", 50)
    lookup_stats = await batch_linkedin_lookup(limit=lookup_limit, config=config)
    _console.print()

    # Step 5: Merge any remaining linkedin_found to main pipeline and score
    _console.print("[bold]Step 5/5: Merging and scoring...[/bold]")
    merge_stats = merge_all_found()
    score_all_investors()

    # Final summary
    _console.print("\n[bold green]Discovery pipeline complete![/bold green]")
    _console.print(f"  Sources run: {len(sources)}")
    _console.print(f"  Records discovered: {total_found}")
    _console.print(f"  Duplicates merged: {dedup_stats.get('duplicates_merged', 0)}")
    _console.print(f"  Already in pipeline: {dedup_stats.get('already_in_main', 0)}")
    _console.print(f"  LinkedIn found: {lookup_stats.get('found', 0)}/{lookup_stats.get('looked_up', 0)}")
    _console.print(f"  Merged to main: {lookup_stats.get('merged', 0) + merge_stats.get('merged', 0)}")
