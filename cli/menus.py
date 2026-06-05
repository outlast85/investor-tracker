"""Main menu system and navigation for the CLI interface.

Provides the interactive menu loop with options for search, enrichment,
HTML report generation, and settings.
"""

import asyncio

import questionary
from rich.console import Console

from cli.display import (
    print_error,
    print_header,
    print_info,
    print_success,
    print_warning,
)
from cli.setup import edit_founder_profile, edit_preferences, edit_startup_info, edit_pitch_deck, edit_llm_provider
from core.config import load_config
from core.database import (
    get_all_investors,
    get_enriched_investor_ids,
)
from crm.html_report import generate_html_report
from intelligence.scorer import score_all_investors, rescore_all_investors
from linkedin.web_search import generate_google_queries, search_google

console = Console()


def main_menu():
    """Main menu loop — primary entry point for user interaction."""
    while True:
        print_header()

        choice = questionary.select(
            "What would you like to do?",
            choices=[
                questionary.Choice("1. Search for investors", value="search"),
                questionary.Choice("2. Enrich investor data", value="enrich"),
                questionary.Choice("3. HTML report", value="html_report"),
                questionary.Choice("4. Rescore all investors", value="rescore"),
                questionary.Choice("5. Settings", value="settings"),
                questionary.Choice("0. Exit", value="exit"),
            ],
        ).ask()

        if choice == "exit" or choice is None:
            console.print("[dim]Goodbye![/dim]")
            break
        elif choice == "search":
            _search_menu()
        elif choice == "enrich":
            _enrichment_menu()
        elif choice == "html_report":
            path = generate_html_report()
            print_success(f"HTML report saved to {path}")
        elif choice == "rescore":
            _rescore_menu()
        elif choice == "settings":
            _settings_menu()


def _search_menu():
    """Unified search: DuckDuckGo + multi-source discovery, round-robin, target-based."""
    from discovery.orchestrator import get_enabled_sources

    config = load_config()
    before_count = len(get_all_investors())

    queries = generate_google_queries(config)
    all_sources = get_enabled_sources(config)

    sources = list(all_sources)
    source_names = [s.source_name for s in sources] if sources else []

    console.print(f"\n[cyan]Investor Search[/cyan]")
    console.print(f"  Currently in DB: {before_count}")
    console.print(f"  Search queries: {len(queries)} unique (each used once)")
    if source_names:
        console.print(f"  Background discovery: {', '.join(source_names)}")
    console.print(f"  Mode: browser search queries back-to-back, all discovery sources in background\n")

    target_str = questionary.text(
        "How many NEW investors do you want to find?",
        default="200",
    ).ask()
    target = int(target_str) if target_str and target_str.isdigit() else 200

    confirm = questionary.confirm(f"Search for {target} new investors?", default=True).ask()
    if not confirm:
        return

    asyncio.get_event_loop().run_until_complete(
        _run_unified_search(config, queries, sources, target, before_count)
    )


async def _run_unified_search(config, queries, sources, target, before_count):
    """Search loop with all discovery sources running in the background.

    Main loop: DDG + Bing + Google queries back-to-back (no gaps).
    Background: all discovery sources run concurrently via asyncio tasks.
    """
    import random
    import time
    from discovery.orchestrator import run_single_source
    from discovery.dedup import dedup_all
    from discovery.linkedin_lookup import batch_linkedin_lookup, merge_all_found
    from discovery.vc_firms import seed_vc_firms
    from linkedin.browser import close_browser
    from linkedin.web_search import close_search_browser
    from discovery.base import BaseScraper

    start_time = time.time()
    random.shuffle(queries)

    # Seed VC firms once (needed by vc_team_pages source)
    if sources:
        console.print("[dim]Seeding VC firm list...[/dim]")
        seed_vc_firms()

    # Launch ALL discovery sources in background (they use httpx, not the browser)
    # Semaphore limits concurrent sources to avoid memory/CPU spikes
    bg_tasks = []
    bg_semaphore = asyncio.Semaphore(3)
    if sources:
        console.print(f"[magenta]Background:[/magenta] launching {len(sources)} discovery sources (max 3 concurrent)")

        async def _run_source_bg(source):
            async with bg_semaphore:
                try:
                    results = await asyncio.wait_for(
                        run_single_source(source), timeout=300
                    )
                    console.print(f"  [magenta]Background done:[/magenta] {source.source_name} — {len(results)} records")
                    return results
                except asyncio.TimeoutError:
                    console.print(f"  [yellow]Background timeout:[/yellow] {source.source_name} (5 min cap)")
                    return []
                except Exception as e:
                    console.print(f"  [red]Background error:[/red] {source.source_name}: {e}")
                    return []

        for source in sources:
            bg_tasks.append(asyncio.create_task(_run_source_bg(source)))

    random.shuffle(queries)

    console.print(f"\n[bold]Searching for {target} new investors...[/bold]")
    console.print(f"  {len(queries)} unique queries (each used once, never repeated)")
    if bg_tasks:
        console.print(f"  {len(bg_tasks)} discovery sources running in background\n")
    else:
        console.print()

    queries_done = 0
    dry_streak = 0  # consecutive queries with 0 new investors
    max_dry_streak = 15  # stop early if 15 queries in a row find nothing new

    for query in queries:
        # Check target
        current_count = len(get_all_investors())
        new_found = current_count - before_count

        if new_found >= target:
            console.print(f"\n[green]Target reached! {new_found}/{target}[/green]")
            break

        console.print(f"[cyan]Query {queries_done + 1}/{len(queries)}:[/cyan] {query[:80]}")
        try:
            results = await search_google(query)
            new_in_query = sum(1 for r in results if r.get("is_new"))
            console.print(f"  Found {len(results)} ({new_in_query} new)")
            queries_done += 1

            if new_in_query > 0:
                dry_streak = 0
            else:
                dry_streak += 1
        except Exception as e:
            console.print(f"  [red]Error: {e}[/red]")
            dry_streak += 1

        # Stop early if queries keep returning nothing new
        if dry_streak >= max_dry_streak:
            console.print(f"\n[yellow]{max_dry_streak} queries in a row with 0 new investors — stopping search.[/yellow]")
            break

        # Progress update every 5 queries
        if queries_done % 5 == 0:
            elapsed = time.time() - start_time
            current_count = len(get_all_investors())
            new_found = current_count - before_count
            rate = new_found / (elapsed / 60) if elapsed > 60 else new_found
            bg_done = sum(1 for t in bg_tasks if t.done())
            console.print(
                f"  [dim]Progress: {new_found}/{target} new | "
                f"{queries_done}/{len(queries)} queries | "
                f"bg: {bg_done}/{len(bg_tasks)} done | "
                f"{rate:.0f}/min | {elapsed/60:.1f}min[/dim]"
            )

    if queries_done >= len(queries):
        console.print(f"\n[yellow]All {len(queries)} queries used.[/yellow]")

    # Cancel remaining background tasks if target already met
    current_count = len(get_all_investors())
    new_found = current_count - before_count
    running = [t for t in bg_tasks if not t.done()]
    if running:
        if new_found >= target:
            console.print(f"\n[magenta]Target reached — cancelling {len(running)} background source(s).[/magenta]")
            for t in running:
                t.cancel()
            await asyncio.gather(*running, return_exceptions=True)
        else:
            console.print(f"\n[magenta]Waiting for {len(running)} background source(s) to finish...[/magenta]")
            await asyncio.gather(*running, return_exceptions=True)

    # After discovery sources ran, resolve names to LinkedIn profiles
    bg_completed = sum(1 for t in bg_tasks if t.done() and not t.cancelled())
    if bg_completed > 0:
        console.print(f"\n[bold]Resolving discovered names to LinkedIn profiles...[/bold]")
        try:
            dedup_all()
        except Exception:
            pass
        try:
            lookup_limit = config.get("discovery", {}).get("linkedin_lookup", {}).get("daily_limit", 50)
            await batch_linkedin_lookup(limit=lookup_limit, config=config)
            merge_all_found()
        except Exception as e:
            console.print(f"  [red]LinkedIn lookup error: {e}[/red]")

    # Final scoring + summary
    elapsed = time.time() - start_time
    console.print("\n[dim]Scoring all investors...[/dim]")
    scored = score_all_investors()
    current_count = len(get_all_investors())
    new_found = current_count - before_count

    console.print(f"\n[bold green]Search complete![/bold green]")
    console.print(f"  Duration: {elapsed/60:.1f} minutes")
    console.print(f"  New investors: {new_found}")
    console.print(f"  Total in database: {current_count}")
    console.print(f"  DuckDuckGo queries: {queries_done}")
    console.print(f"  Discovery sources: {bg_completed}/{len(bg_tasks)} completed")
    if scored:
        console.print(f"\n  Top 5 by fit score:")
        for inv in scored[:5]:
            console.print(f"    {inv['fit_score']:5.1f}  {inv['full_name']} — {(inv.get('headline') or '')[:50]}")

    # Clean up browser resources to free memory
    try:
        await close_search_browser()
        await close_browser()
        await BaseScraper.cleanup()
    except Exception:
        pass


def _rescore_menu():
    """Rescore all investors with current config and scoring weights."""
    all_investors = get_all_investors()
    if not all_investors:
        print_info("No investors in database. Run a search first.")
        return

    console.print(f"\n[cyan]Rescore investors[/cyan]")
    console.print(f"  Total in database: {len(all_investors)}")

    confirm = questionary.confirm(
        f"Rescore all {len(all_investors)} investors with current weights?",
        default=True,
    ).ask()
    if not confirm:
        return

    console.print("[dim]Rescoring all investors (no deletions)...[/dim]")
    scored = rescore_all_investors()
    console.print(f"\n[bold green]Rescoring complete![/bold green]")
    console.print(f"  Scored: {len(scored)} investors")
    if scored:
        console.print(f"\n  Top 5 by fit score:")
        for inv in scored[:5]:
            console.print(
                f"    {inv['fit_score']:5.1f}  {inv['full_name']} — "
                f"{(inv.get('headline') or '')[:50]}"
            )


def _enrichment_menu():
    """Run web search enrichment on investors."""
    all_investors = get_all_investors()
    if not all_investors:
        print_info("No investors in database. Run a search first.")
        return

    all_ids = [inv["id"] for inv in all_investors]

    already_searched = get_enriched_investor_ids(("enriched_via_web_search",))
    search_ids = [i for i in all_ids if i not in already_searched]
    if search_ids:
        console.print(f"\n[cyan]Web search enrichment:[/cyan] {len(search_ids)} remaining ({len(already_searched)} already done)")
        confirm = questionary.confirm(f"Enrich all {len(search_ids)} investors via web search?", default=True).ask()
        if confirm:
            asyncio.get_event_loop().run_until_complete(_run_web_search_enrichment(search_ids))
    else:
        print_info("All investors already enriched via web search.")

    # Offer to re-enrich investors missing key fields
    missing_ids = [
        inv["id"] for inv in all_investors
        if not inv.get("email") or not inv.get("website") or not inv.get("about")
    ]
    if missing_ids:
        console.print(f"\n[cyan]Missing data:[/cyan] {len(missing_ids)} investors missing email, website, or about")
        confirm = questionary.confirm(f"Re-enrich {len(missing_ids)} investors to fill missing fields?", default=False).ask()
        if confirm:
            asyncio.get_event_loop().run_until_complete(_run_web_search_enrichment(missing_ids))


async def _run_web_search_enrichment(investor_ids: list[int]):
    """Run web search enrichment on ALL investors, in batches of 100."""
    from intelligence.enrichment import enrich_batch_web_search

    batch_size = 100
    total = len(investor_ids)
    total_enriched = 0
    total_errors = 0
    batch_num = 0

    console.print(f"\n[bold]Starting web search enrichment: {total} investors (batches of {batch_size}, 10 concurrent)[/bold]\n")

    for offset in range(0, total, batch_size):
        batch = investor_ids[offset:offset + batch_size]
        batch_num += 1
        console.print(f"\n[cyan]Batch {batch_num} — investors {offset + 1}-{offset + len(batch)} of {total}[/cyan]")

        stats = await enrich_batch_web_search(batch, batch_size=batch_size)
        total_enriched += stats["enriched"]
        total_errors += stats["errors"]

        console.print(f"  Batch: {stats['enriched']} enriched, {stats['errors']} errors")
        console.print(f"  Total progress: {total_enriched}/{total} enriched")

        if stats["captcha_stopped"]:
            print_warning(f"CAPTCHA on both engines after {total_enriched} investors. Try again later for the rest.")
            break

    console.print(f"\n[bold green]Enrichment complete![/bold green]")
    console.print(f"  Enriched: {total_enriched}")
    console.print(f"  Errors: {total_errors}")
    done_count = len(get_enriched_investor_ids(("enriched_via_web_search",)))
    remaining = total - total_enriched
    if remaining > 0:
        console.print(f"  Remaining: {remaining} (run again to continue)")
    else:
        console.print(f"  All {done_count} investors enriched!")


def _settings_menu():
    """Settings menu with profile, startup, preferences, pitch deck, LLM, and LinkedIn options."""
    choice = questionary.select(
        "Settings:",
        choices=[
            "Edit founder profile",
            "Edit startup info",
            "Edit investor preferences",
            "Edit pitch deck",
            "Change LLM provider",
            "LinkedIn login",
            "Back",
        ],
    ).ask()

    if choice == "Back" or choice is None:
        return

    if "founder" in choice.lower():
        edit_founder_profile()
    elif "startup" in choice.lower():
        edit_startup_info()
    elif "preferences" in choice.lower():
        edit_preferences()
    elif "pitch deck" in choice.lower():
        edit_pitch_deck()
    elif "llm" in choice.lower():
        edit_llm_provider()
    elif "linkedin" in choice.lower():
        asyncio.get_event_loop().run_until_complete(_linkedin_login())


async def _linkedin_login():
    """Handle LinkedIn login flow."""
    from linkedin.browser import manual_login, is_logged_in, get_page

    page = await get_page()
    if await is_logged_in(page):
        print_success("Already logged in to LinkedIn.")
        relogin = questionary.confirm("Re-login?", default=False).ask()
        if not relogin:
            return

    logged_in = await manual_login()
    if logged_in:
        print_success("Successfully logged in to LinkedIn!")
    else:
        print_error("Login failed. Please try again.")
