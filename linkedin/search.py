"""LinkedIn search functionality with dynamic query generation.

Searches LinkedIn for investor profiles using configurable queries built
from the user's startup industry, stage, and geography settings. Also
retains hardcoded fallback queries for broad discovery.

LEGACY — not used by the current pipeline. The active path is
`linkedin/web_search.py` (DuckDuckGo). See the README. Kept for reference only.
"""

import re
from pathlib import Path
from urllib.parse import quote_plus

from playwright.async_api import Page
from rich.console import Console

from core.config import load_config
from core.database import add_investor, get_investor_by_url, get_investors_by_name_like, log_activity
from discovery.dedup import names_match
from linkedin.browser import get_page, human_scroll
from linkedin.rate_limiter import RateLimiter

_console = Console()

# Fallback queries used when config is incomplete
DEFAULT_QUERIES = [
    "angel investor Israel SaaS",
    "venture capital Israel B2B",
    "micro VC Israel startup",
    "seed investor Israel technology",
    "pre-seed fund Israel",
    # Niche-focused
    "AdTech investor Israel",
    "AI Marketing investor Israel",
    "video tech investor Israel seed",
    "creator economy investor Israel",
    "generative AI investor Israel",
]

# Israeli VC-specific patterns for deeper search
_ISRAELI_VC_QUERIES = [
    # Hebrew investor types
    "משקיע אנג'ל ישראל",  # angel investor Israel
    "קרן הון סיכון ישראל",  # venture capital fund Israel
    "משקיע פריסיד",  # pre-seed investor
    "משקיע סיד",  # seed investor
    "משקיע מוקדם",  # early-stage investor
    "משקיע סטארטאפים",  # startup investor
    "שותף בקרן",  # fund partner
    "השקעות הייטק",  # high-tech investments
    # Hebrew region terms
    "משקיע ישראל",  # investor Israel
    "אנג'ל ישראלי",  # Israeli angel
    # English Israel-focused
    "investor Tel Aviv startup fund",
    "Israel venture partner seed",
    "Israeli VC early stage",
    # Title-based queries
    "Managing Partner fund Israel",
    "General Partner venture Israel",
    "Venture Partner startup Israel",
    "Operator Investor Israel",
]


def generate_search_queries(config: dict | None = None) -> list[str]:
    """Build targeted LinkedIn search queries from the user's config.

    Combines startup industry, stage, geography, and investor type preferences
    to generate specific queries. Falls back to DEFAULT_QUERIES if config
    fields are empty. Includes Israeli VC-specific queries when geography is Israel.
    """
    if config is None:
        config = load_config()

    prefs = config.get("investor_preferences", {})
    startup = config.get("startup", {})

    industry = startup.get("industry", "").strip()
    stage = startup.get("funding_stage", "").strip()
    geography = prefs.get("geography", "Israel").strip()
    types = prefs.get("types", ["angel", "vc", "micro-vc"])
    stage_focus = prefs.get("stage_focus", ["pre-seed", "seed"])
    industries = prefs.get("industries", [])

    # If we don't have enough config data, return defaults
    if not industry and not stage and not industries:
        return DEFAULT_QUERIES

    queries = []

    # Type-based queries: "{investor_type} {industry} {geography}"
    type_labels = {
        "angel": "angel investor",
        "vc": "venture capital",
        "micro-vc": "micro VC",
        "angel_group": "angel syndicate",
        "syndicate": "angel syndicate",
        "family_office": "family office investor",
        "corporate_vc": "corporate venture capital",
    }
    for inv_type in types:
        label = type_labels.get(inv_type, inv_type)
        if industry:
            queries.append(f"{label} {industry} {geography}")
        for ind in industries[:3]:
            if ind.lower() != industry.lower():
                queries.append(f"{label} {ind} {geography}")

    # Stage-based queries: "{stage} investor {geography} {industry}"
    for s in stage_focus:
        if industry:
            queries.append(f"{s} investor {geography} {industry}")
        queries.append(f"{s} fund {geography}")

    # Specific stage + geography
    if stage:
        queries.append(f"{stage} investor {geography}")

    # Israeli-specific queries when targeting Israel
    if geography.lower() in ("israel", "il"):
        # Major city variants
        for city in ["Tel Aviv", "Herzliya"]:
            if industry:
                queries.append(f"{industry} investor {city}")
            if stage:
                queries.append(f"{stage} fund {city}")
        queries.extend(_ISRAELI_VC_QUERIES)

    # Deduplicate while preserving order
    seen = set()
    unique = []
    for q in queries:
        q_lower = q.lower()
        if q_lower not in seen:
            seen.add(q_lower)
            unique.append(q)

    return unique if unique else DEFAULT_QUERIES


async def search_investors(query: str, max_pages: int = 3) -> list[dict]:
    """Search LinkedIn for people matching the query, add new ones to DB.

    Navigates through search result pages, parses profile cards, deduplicates
    against the database, and adds new investors. Returns list of found profiles
    with an 'is_new' flag.
    """
    page = await get_page()
    rate_limiter = RateLimiter()
    results = []

    encoded = quote_plus(query)

    for page_num in range(1, max_pages + 1):
        url = f"https://www.linkedin.com/search/results/people/?keywords={encoded}&origin=GLOBAL_SEARCH_HEADER&page={page_num}"

        await page.goto(url, wait_until="load", timeout=30000)
        await page.wait_for_timeout(2000)  # Let JS render results
        await rate_limiter.short_delay()
        await human_scroll(page, scrolls=3)

        profiles = await _parse_search_results(page)
        _console.print(f"  [dim]Page {page_num}: parsed {len(profiles)} profiles[/dim]")

        # Debug: if no profiles found on first page, dump HTML for diagnosis
        if page_num == 1 and not profiles:
            try:
                html = await page.content()
                debug_path = str(Path(__file__).resolve().parent.parent / "debug_search.html")
                with open(debug_path, "w", encoding="utf-8") as f:
                    f.write(html)
                _console.print(f"  [yellow]DEBUG: 0 profiles parsed. HTML saved to {debug_path}[/yellow]")
            except Exception:
                pass

        for profile in profiles:
            if not profile.get("linkedin_url"):
                continue

            existing = get_investor_by_url(profile["linkedin_url"])
            if existing:
                profile["id"] = existing["id"]
                profile["is_new"] = False
            else:
                # Fuzzy name check against main investors table
                name = profile.get("full_name", "")
                name_match = None
                if name:
                    candidates = get_investors_by_name_like(name)
                    for cand in candidates:
                        if names_match(name, cand["full_name"] or ""):
                            name_match = cand
                            break

                if name_match:
                    profile["id"] = name_match["id"]
                    profile["is_new"] = False
                    _console.print(f"    [dim]≈ name match:[/dim] {name} → existing #{name_match['id']} ({name_match['full_name']})")
                else:
                    inv_id = add_investor(
                        linkedin_url=profile["linkedin_url"],
                        full_name=name,
                        headline=profile.get("headline", ""),
                        location=profile.get("location", ""),
                    )
                    profile["id"] = inv_id
                    profile["is_new"] = True
                    _console.print(f"    [green]+[/green] {name or 'Unknown'} — {profile.get('headline', '')[:60]}")
                    log_activity("investor_found", investor_id=inv_id, details={"query": query})

            results.append(profile)

        await rate_limiter.short_delay()

    return results


async def _parse_search_results(page: Page) -> list[dict]:
    """Parse LinkedIn search result cards by clicking into each profile.

    LinkedIn's current HTML does not include profile URLs or names in the
    search results DOM. Instead, each result is a clickable div that navigates
    via JavaScript. This function:
    1. Finds all result cards via data-view-name='people-search-result'
    2. Extracts headline and location from each card's HTML
    3. Clicks each card to navigate to the profile page
    4. Captures the profile URL and name from the profile page
    5. Navigates back to continue with the next card
    """
    results = []

    # Find result cards
    cards = await page.query_selector_all("div[data-view-name='people-search-result']")

    if not cards:
        _console.print("  [yellow]No result cards found on page[/yellow]")
        return results

    _console.print(f"  [dim]Found {len(cards)} result cards, extracting profiles...[/dim]")

    # First pass: extract headline and location from the HTML (these are present)
    card_data = []
    for card in cards:
        try:
            data = {"headline": "", "location": ""}

            # Get all <p> tags inside the card — headline and location are in <p> elements
            p_tags = await card.query_selector_all("p")
            texts = []
            for p in p_tags:
                text = (await p.inner_text()).strip()
                if text:
                    texts.append(text)

            # Filter out the "חברי LinkedIn" / "LinkedIn Member" label
            texts = [t for t in texts if t not in ("חברי LinkedIn", "LinkedIn Member", "LinkedIn member")]

            # First remaining text is headline, second is location
            if len(texts) >= 1:
                data["headline"] = texts[0]
            if len(texts) >= 2:
                data["location"] = texts[1]

            card_data.append(data)
        except Exception:
            card_data.append({"headline": "", "location": ""})

    # Second pass: click each card to get the profile URL and name
    current_url = page.url
    for i, data in enumerate(card_data):
        try:
            # Re-query cards since DOM may have changed after navigation
            cards = await page.query_selector_all("div[data-view-name='people-search-result']")
            if i >= len(cards):
                break

            # Find the clickable button inside the card
            button = await cards[i].query_selector("div[role='button']")
            if not button:
                button = cards[i]

            # Click and wait for navigation
            await button.click()
            try:
                await page.wait_for_url("**/in/**", timeout=8000)
            except Exception:
                # If we didn't navigate to a profile, skip
                if "/in/" not in page.url:
                    await page.goto(current_url, wait_until="domcontentloaded", timeout=15000)
                    await page.wait_for_timeout(1500)
                    continue

            profile_url = page.url.split("?")[0]  # Clean URL
            if not profile_url.endswith("/"):
                profile_url += "/"

            # Get the name from the profile page
            name = ""
            name_el = await page.query_selector("h1")
            if name_el:
                name = (await name_el.inner_text()).strip()

            if "/in/" in profile_url:
                results.append({
                    "full_name": name,
                    "linkedin_url": _clean_linkedin_url(profile_url),
                    "headline": data["headline"],
                    "location": data["location"],
                })
                _console.print(f"    [dim]{i+1}/{len(card_data)}[/dim] {name or 'Unknown'} — {data['headline'][:50]}")

            # Go back to search results
            await page.goto(current_url, wait_until="domcontentloaded", timeout=15000)
            await page.wait_for_timeout(1500)
            await human_scroll(page, scrolls=1)

        except Exception as e:
            _console.print(f"    [yellow]Card {i+1} error: {e}[/yellow]")
            # Try to get back to search results
            try:
                await page.goto(current_url, wait_until="domcontentloaded", timeout=15000)
                await page.wait_for_timeout(1500)
            except Exception:
                pass

    return results


def _clean_linkedin_url(url: str) -> str:
    """Extract and normalize a LinkedIn profile URL.

    Normalizes all subdomains (il.linkedin.com, uk.linkedin.com, etc.)
    to www.linkedin.com to prevent duplicate investor records.
    """
    match = re.search(r"https?://[a-z]{2,3}\.linkedin\.com/in/([^/?#&\s]+)", url)
    if match:
        return f"https://www.linkedin.com/in/{match.group(1)}"
    return url.split("?")[0]
