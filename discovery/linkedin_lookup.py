"""LinkedIn name lookup: resolve discovered investor names to LinkedIn profiles.

For each discovered investor without a linkedin_url, searches DuckDuckGo
for '"First Last" site:linkedin.com/in' to find their profile. On match,
updates discovered_investors and merges into the main investors table.

Rate limited to ~50 lookups/day spread across sessions to look like
normal user behavior.
"""

import asyncio
import random
import re
from urllib.parse import quote_plus

from rich.console import Console

from core.config import load_config
from core.database import (
    add_investor,
    get_connection,
    get_discovered_investors,
    get_investor_by_url,
    get_investors_by_name_like,
    log_activity,
    update_discovered_investor,
    update_investor,
)
from discovery.dedup import names_match
from intelligence.scorer import score_all_investors

_console = Console()


async def batch_linkedin_lookup(limit: int = 50, config: dict | None = None) -> dict:
    """Look up LinkedIn profiles for pending discovered investors.

    Args:
        limit: Max number of lookups this session.
        config: Optional config dict (loads from file if not provided).

    Returns:
        Stats dict: {looked_up, found, merged, failed}.
    """
    if config is None:
        config = load_config()

    lookup_config = config.get("discovery", {}).get("linkedin_lookup", {})
    delay_min = lookup_config.get("delay_min", 3)
    delay_max = lookup_config.get("delay_max", 8)

    # Get pending investors without linkedin_url
    pending = get_discovered_investors(status="pending")
    to_lookup = [p for p in pending if not p.get("linkedin_url")][:limit]

    if not to_lookup:
        _console.print("[dim]No pending investors need LinkedIn lookup.[/dim]")
        return {"looked_up": 0, "found": 0, "merged": 0, "failed": 0}

    _console.print(f"[cyan]Looking up {len(to_lookup)} investors on LinkedIn...[/cyan]")

    stats = {"looked_up": 0, "found": 0, "merged": 0, "failed": 0}

    from linkedin.web_search import _get_browser

    browser = await _get_browser()
    page = await browser.new_page()

    try:
        for i, disc in enumerate(to_lookup):
            name = disc["name"]
            org = disc.get("organization") or ""
            _console.print(f"  [{i+1}/{len(to_lookup)}] {name} ({org})...")

            linkedin_url = await _lookup_single(page, name, org)
            stats["looked_up"] += 1

            if linkedin_url:
                stats["found"] += 1
                _console.print(f"    [green]Found: {linkedin_url}[/green]")

                # Update discovered investor
                update_discovered_investor(
                    disc["id"],
                    linkedin_url=linkedin_url,
                    status="linkedin_found",
                )

                # Merge into main investors table
                merged = _merge_to_main(disc, linkedin_url)
                if merged:
                    stats["merged"] += 1
                    update_discovered_investor(
                        disc["id"],
                        status="merged",
                        matched_investor_id=merged,
                    )
            else:
                stats["failed"] += 1
                update_discovered_investor(disc["id"], status="failed")
                _console.print(f"    [dim]Not found[/dim]")

            # Rate limiting delay
            await asyncio.sleep(random.uniform(delay_min, delay_max))

    finally:
        await page.close()

    _console.print(
        f"\n[green]LinkedIn lookup complete:[/green] "
        f"{stats['found']}/{stats['looked_up']} found, "
        f"{stats['merged']} merged to main pipeline"
    )

    # Score newly added investors
    if stats["merged"] > 0:
        _console.print("[dim]Scoring new investors...[/dim]")
        score_all_investors()
        _console.print("[green]Scoring complete.[/green]")

    return stats


async def _lookup_single(page, name: str, organization: str = "") -> str:
    """Search DuckDuckGo for a single person's LinkedIn profile.

    Returns the LinkedIn URL if found, or empty string.
    """
    # Try with organization first for more precise match
    if organization:
        url = await _ddg_search(page, f'"{name}" "{organization}" site:linkedin.com/in')
        if url:
            return url

    # Fallback: name only
    url = await _ddg_search(page, f'"{name}" site:linkedin.com/in')
    return url


async def _ddg_search(page, query: str) -> str:
    """Run a DuckDuckGo search and return the first LinkedIn /in/ URL found."""
    encoded = quote_plus(query)
    url = f"https://duckduckgo.com/?q={encoded}"

    try:
        await page.goto(url, wait_until="load", timeout=20000)
        await page.wait_for_timeout(random.randint(2000, 4000))

        # Scroll to load lazy content
        for _ in range(2):
            await page.evaluate(f"window.scrollBy(0, {random.randint(200, 400)})")
            await page.wait_for_timeout(random.randint(500, 1000))

        # Try structured result links first
        links = await page.query_selector_all("a[data-testid='result-title-a']")
        for link in links[:5]:  # Only check top 5 results
            href = await link.get_attribute("href")
            if href and "linkedin.com/in/" in href:
                clean = _extract_linkedin_url(href)
                if clean:
                    return clean

        # Fallback: regex on HTML
        content = await page.content()
        matches = re.findall(
            r'https?://[a-z]{2,3}\.linkedin\.com/in/[a-zA-Z0-9_-]+',
            content,
        )
        for match in matches[:3]:
            clean = _extract_linkedin_url(match)
            if clean:
                return clean

    except Exception as e:
        _console.print(f"    [yellow]Search error: {e}[/yellow]")

    return ""


def _extract_linkedin_url(href: str) -> str:
    """Extract and normalize a LinkedIn profile URL."""
    # Handle DDG redirects
    if "uddg=" in href:
        match = re.search(r'uddg=(https?[^&]+)', href)
        if match:
            from urllib.parse import unquote
            href = unquote(match.group(1))

    match = re.search(r"https?://[a-z]{2,3}\.linkedin\.com/in/([^/?#&\s]+)", href)
    if match:
        return f"https://www.linkedin.com/in/{match.group(1)}"
    return ""


def _merge_to_main(discovered: dict, linkedin_url: str) -> int | None:
    """Merge a discovered investor into the main investors table.

    If the investor already exists (by URL or name match), fills any empty
    fields with richer data from the discovered record. Otherwise adds a
    new investor.

    Returns the investor ID if successfully merged or created.
    """
    # Check if this LinkedIn URL already exists in main table
    existing = get_investor_by_url(linkedin_url)
    if existing:
        _enrich_existing_from_discovered(existing, discovered)
        return existing["id"]

    # Fuzzy name check against main investors table
    name = discovered.get("name", "")
    if name:
        candidates = get_investors_by_name_like(name)
        for cand in candidates:
            if names_match(name, cand["full_name"] or "", discovered.get("organization", ""), cand.get("company", "")):
                _console.print(f"    [dim]≈ name match:[/dim] {name} → existing #{cand['id']} ({cand['full_name']})")
                _enrich_existing_from_discovered(cand, discovered)
                return cand["id"]

    # Add new investor to main pipeline
    inv_id = add_investor(
        linkedin_url=linkedin_url,
        full_name=discovered.get("name", ""),
        headline=discovered.get("title", ""),
        company=discovered.get("organization", ""),
        about=discovered.get("bio", ""),
    )

    log_activity(
        "investor_discovered",
        investor_id=inv_id,
        details={
            "source": discovered.get("source", "discovery"),
            "discovery_id": discovered.get("id"),
        },
    )

    return inv_id


def _enrich_existing_from_discovered(existing: dict, discovered: dict) -> None:
    """Fill empty fields on an existing investor with data from a discovered record."""
    field_map = {
        "company": "organization",
        "headline": "title",
        "about": "bio",
        "email": "email",
    }
    updates = {}
    for main_field, disc_field in field_map.items():
        if not existing.get(main_field) and discovered.get(disc_field):
            updates[main_field] = discovered[disc_field]

    if updates:
        update_investor(existing["id"], **updates)
        _console.print(f"    [dim]Enriched existing #{existing['id']} with: {', '.join(updates.keys())}[/dim]")


def merge_all_found() -> dict:
    """Merge all discovered investors with linkedin_found status into the main table.

    Returns stats: {merged, already_existed}.
    """
    found = get_discovered_investors(status="linkedin_found")
    stats = {"merged": 0, "already_existed": 0}

    for disc in found:
        linkedin_url = disc.get("linkedin_url")
        if not linkedin_url:
            continue

        existing = get_investor_by_url(linkedin_url)
        if existing:
            update_discovered_investor(
                disc["id"],
                status="merged",
                matched_investor_id=existing["id"],
            )
            stats["already_existed"] += 1
        else:
            inv_id = _merge_to_main(disc, linkedin_url)
            if inv_id:
                update_discovered_investor(
                    disc["id"],
                    status="merged",
                    matched_investor_id=inv_id,
                )
                stats["merged"] += 1

    if stats["merged"] > 0:
        _console.print("[dim]Scoring new investors...[/dim]")
        score_all_investors()

    return stats
