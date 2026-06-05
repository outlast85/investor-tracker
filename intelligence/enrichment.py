"""Investor data enrichment from profile text and web search.

Extracts structured data (portfolio companies, fund size, check sizes,
investment count, thesis keywords) from raw profile text using LLM parsing,
and optionally enriches via SerpAPI web search or direct browser-based search.
"""

import asyncio
import json
import random
import re
from urllib.parse import quote_plus

from rich.console import Console

from core.config import get_serpapi_key, load_config
from core.database import get_investor, log_activity, update_investor, get_enrichment_sources, update_enrichment_sources
from intelligence.llm import get_llm

_console = Console()

# Prompt for LLM-based profile parsing
_ENRICHMENT_SYSTEM_PROMPT = """You are an analyst extracting structured investor data from LinkedIn profile text.
Return ONLY valid JSON with these fields (use empty string or 0 if unknown):
{
  "about_summary": "",
  "portfolio_companies": ["Company1", "Company2"],
  "fund_name": "",
  "fund_size_estimate": "",
  "check_size_range": "",
  "investment_count": 0,
  "thesis_keywords": ["keyword1", "keyword2"],
  "is_actively_investing": true/false,
  "email": "",
  "website": ""
}

Rules:
- about_summary: a factual 1-3 sentence description of who they are as an investor — only if the text contains enough info
- portfolio_companies: list company names explicitly mentioned as investments or board seats
- fund_name: name of fund they manage/partner at (not employer unless it IS the fund)
- fund_size_estimate: only if mentioned or strongly implied (e.g. "$50M fund")
- check_size_range: only if mentioned (e.g. "$100K-$500K", "$250K")
- investment_count: number of investments mentioned or implied
- thesis_keywords: investment themes, sectors, and focus areas
- is_actively_investing: true if signals suggest current active investing
- email: professional/public email address if explicitly shown (NOT guessed)
- website: personal or fund website URL if explicitly shown (NOT LinkedIn)"""


def enrich_from_profile(investor_id: int, config: dict | None = None) -> dict:
    """Parse structured investor data from profile text using LLM.

    Extracts portfolio companies, fund info, check sizes, investment count,
    and thesis keywords from the investor's about/headline/company fields.
    Updates the database with enriched data.

    Returns the extracted structured data dict.
    """
    if config is None:
        config = load_config()

    investor = get_investor(investor_id)
    if not investor:
        return {}

    # Build text from available profile fields
    parts = []
    for field in ("full_name", "headline", "company", "about", "investment_focus", "experience"):
        val = investor.get(field, "")
        if val:
            parts.append(f"{field}: {val}")

    profile_text = "\n".join(parts)
    if not profile_text.strip():
        return {}

    llm = get_llm(config)

    user_prompt = f"Extract structured investor data from this LinkedIn profile:\n\n{profile_text[:3000]}"

    try:
        raw_response = llm.generate(
            system_prompt=_ENRICHMENT_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            max_tokens=800,
            temperature=0.2,
        )
        data = _parse_json_response(raw_response)
    except Exception:
        data = {}

    if not data:
        return {}

    # Update database with enriched fields
    updates = {}

    if data.get("about_summary") and not investor.get("about"):
        updates["about"] = data["about_summary"]

    portfolio_companies = data.get("portfolio_companies", [])
    if portfolio_companies:
        # Merge with existing portfolio
        existing = _parse_portfolio(investor.get("portfolio", "[]"))
        merged = list(set(existing + portfolio_companies))
        updates["portfolio"] = merged

    fund_name = data.get("fund_name", "")
    thesis_keywords = data.get("thesis_keywords", [])
    if fund_name or thesis_keywords:
        focus_parts = []
        if fund_name:
            focus_parts.append(fund_name)
        if thesis_keywords:
            focus_parts.append(", ".join(thesis_keywords))
        existing_focus = investor.get("investment_focus", "") or ""
        new_focus = " | ".join(focus_parts)
        if existing_focus and new_focus not in existing_focus:
            updates["investment_focus"] = f"{existing_focus} | {new_focus}"
        elif not existing_focus:
            updates["investment_focus"] = new_focus

    if data.get("fund_size_estimate") and not investor.get("fund_size"):
        updates["fund_size"] = data["fund_size_estimate"]

    if data.get("check_size_range") and not investor.get("check_size"):
        updates["check_size"] = data["check_size_range"]

    inv_count = data.get("investment_count", 0)
    if inv_count and inv_count > (investor.get("past_investments_count") or 0):
        updates["past_investments_count"] = inv_count

    if data.get("email") and not investor.get("email"):
        updates["email"] = data["email"]

    if data.get("website") and not investor.get("website"):
        updates["website"] = data["website"]

    if updates:
        update_investor(investor_id, **updates)
        source_tags = {field: "profile_parsing" for field in updates}
        update_enrichment_sources(investor_id, source_tags)
        log_activity("enriched_from_profile", investor_id=investor_id, details={"fields": list(updates.keys())})

    return data


def enrich_via_search(investor_id: int, config: dict | None = None) -> dict:
    """Enrich investor data via SerpAPI Google search.

    Searches for the investor on Crunchbase and LinkedIn, parses results
    for portfolio data, and updates the database.

    Requires SERPAPI_KEY to be set in .env. Returns empty dict if not available.
    """
    serpapi_key = get_serpapi_key()
    if not serpapi_key:
        return {}

    if config is None:
        config = load_config()

    investor = get_investor(investor_id)
    if not investor:
        return {}

    name = investor.get("full_name", "")
    if not name:
        return {}

    query = f'"{name}" investor portfolio site:crunchbase.com OR site:linkedin.com'

    try:
        import httpx
        with httpx.Client(timeout=15) as client:
            resp = client.get(
                "https://serpapi.com/search",
                params={
                    "q": query,
                    "api_key": serpapi_key,
                    "num": 5,
                },
            )
            resp.raise_for_status()
        results = resp.json()
    except Exception:
        return {}

    # Extract useful text from search snippets
    snippets = []
    for result in results.get("organic_results", [])[:5]:
        title = result.get("title", "")
        snippet = result.get("snippet", "")
        snippets.append(f"{title}: {snippet}")

    if not snippets:
        return {}

    search_text = "\n".join(snippets)

    llm = get_llm(config)
    user_prompt = (
        f"Extract investor data for {name} from these search results:\n\n{search_text[:2000]}"
    )

    try:
        raw_response = llm.generate(
            system_prompt=_ENRICHMENT_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            max_tokens=800,
            temperature=0.2,
        )
        data = _parse_json_response(raw_response)
    except Exception:
        data = {}

    if not data:
        return {}

    # Update database with search-enriched fields
    updates = {}

    portfolio_companies = data.get("portfolio_companies", [])
    if portfolio_companies:
        existing = _parse_portfolio(investor.get("portfolio", "[]"))
        merged = list(set(existing + portfolio_companies))
        updates["portfolio"] = merged

    if data.get("fund_size_estimate") and not investor.get("fund_size"):
        updates["fund_size"] = data["fund_size_estimate"]

    if data.get("check_size_range") and not investor.get("check_size"):
        updates["check_size"] = data["check_size_range"]

    inv_count = data.get("investment_count", 0)
    if inv_count and inv_count > (investor.get("past_investments_count") or 0):
        updates["past_investments_count"] = inv_count

    if updates:
        update_investor(investor_id, **updates)
        log_activity("enriched_via_search", investor_id=investor_id, details={"fields": list(updates.keys())})

    return data


def _parse_json_response(text: str) -> dict:
    """Extract and parse a JSON object from LLM response text."""
    # Try to find JSON block in the response
    json_match = re.search(r"\{[\s\S]*\}", text)
    if json_match:
        try:
            return json.loads(json_match.group())
        except json.JSONDecodeError:
            pass
    return {}


def _parse_portfolio(raw: str) -> list:
    """Parse portfolio JSON string to a list, handling errors."""
    try:
        result = json.loads(raw) if isinstance(raw, str) else raw
        return result if isinstance(result, list) else []
    except (json.JSONDecodeError, TypeError):
        return []


# ---------------------------------------------------------------------------
# Browser-based web search enrichment (no SerpAPI dependency)
# ---------------------------------------------------------------------------

async def enrich_via_web_search(investor_id: int, engine: str = "duckduckgo", config: dict | None = None) -> dict:
    """Enrich investor data by searching the web and extracting info from result pages.

    Uses a standalone browser (no login) to search DuckDuckGo or Bing,
    visits top 3 non-LinkedIn result pages, extracts text, and sends to
    LLM for structured data extraction.

    Args:
        investor_id: ID of the investor to enrich.
        engine: Search engine to use — "duckduckgo" or "bing".
        config: Optional config dict (loaded if None).

    Returns:
        Extracted data dict, or empty dict on failure.
    """
    if config is None:
        config = load_config()

    investor = get_investor(investor_id)
    if not investor:
        return {}

    name = investor.get("full_name", "")
    if not name:
        return {}

    headline = investor.get("headline", "") or ""
    company = investor.get("company", "") or ""

    # Build a context-rich query
    query_parts = [f'"{name}"']
    if company:
        query_parts.append(company)
    query_parts.append("investor portfolio")
    query = " ".join(query_parts)

    page_texts = await _search_and_extract_pages(query, max_pages=3, engine=engine)

    if not page_texts:
        # Log the attempt so we don't retry this investor
        log_activity("enriched_via_web_search", investor_id=investor_id,
                     details={"fields": [], "engine": engine, "result": "no_pages"})
        return {}

    # Propagate CAPTCHA signal to caller (don't log — will be retried)
    if page_texts == [_CAPTCHA_SENTINEL]:
        return {"_captcha": True}

    combined_text = "\n\n---\n\n".join(page_texts)

    llm = get_llm(config)
    user_prompt = (
        f"Extract investor data for {name} ({headline}) from these web pages:\n\n"
        f"{combined_text[:3000]}"
    )

    try:
        raw_response = llm.generate(
            system_prompt=_ENRICHMENT_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            max_tokens=800,
            temperature=0.2,
        )
        data = _parse_json_response(raw_response)
    except Exception:
        data = {}

    if not data:
        # Log the attempt so we don't retry this investor
        log_activity("enriched_via_web_search", investor_id=investor_id,
                     details={"fields": [], "engine": engine, "result": "no_data"})
        return {}

    # Update database — same logic as enrich_via_search (only fill empty fields)
    updates = {}
    source_tags = {}

    if data.get("about_summary") and not investor.get("about"):
        updates["about"] = data["about_summary"]
        source_tags["about"] = "web_search"

    portfolio_companies = data.get("portfolio_companies", [])
    if portfolio_companies:
        existing = _parse_portfolio(investor.get("portfolio", "[]"))
        merged = list(set(existing + portfolio_companies))
        updates["portfolio"] = merged
        source_tags["portfolio"] = "web_search"

    if data.get("fund_size_estimate") and not investor.get("fund_size"):
        updates["fund_size"] = data["fund_size_estimate"]
        source_tags["fund_size"] = "web_search"

    if data.get("check_size_range") and not investor.get("check_size"):
        updates["check_size"] = data["check_size_range"]
        source_tags["check_size"] = "web_search"

    inv_count = data.get("investment_count", 0)
    if inv_count and inv_count > (investor.get("past_investments_count") or 0):
        updates["past_investments_count"] = inv_count
        source_tags["past_investments_count"] = "web_search"

    fund_name = data.get("fund_name", "")
    thesis_keywords = data.get("thesis_keywords", [])
    if fund_name or thesis_keywords:
        focus_parts = []
        if fund_name:
            focus_parts.append(fund_name)
        if thesis_keywords:
            focus_parts.append(", ".join(thesis_keywords))
        existing_focus = investor.get("investment_focus", "") or ""
        new_focus = " | ".join(focus_parts)
        if not existing_focus:
            updates["investment_focus"] = new_focus
            source_tags["investment_focus"] = "web_search"
        elif new_focus and new_focus not in existing_focus:
            updates["investment_focus"] = f"{existing_focus} | {new_focus}"
            source_tags["investment_focus"] = "web_search"

    if data.get("email") and not investor.get("email"):
        updates["email"] = data["email"]
        source_tags["email"] = "web_search"

    if data.get("website") and not investor.get("website"):
        updates["website"] = data["website"]
        source_tags["website"] = "web_search"

    if updates:
        update_investor(investor_id, **updates)
        update_enrichment_sources(investor_id, source_tags)
        log_activity("enriched_via_web_search", investor_id=investor_id,
                     details={"fields": list(updates.keys()), "engine": engine})
    else:
        # No new fields, but still mark as enriched so we don't retry
        log_activity("enriched_via_web_search", investor_id=investor_id,
                     details={"fields": [], "engine": engine, "result": "no_new_fields"})

    return data


async def enrich_batch_web_search(
    investor_ids: list[int],
    batch_size: int = 50,
    config: dict | None = None,
) -> dict:
    """Enrich investors via web search, 3 concurrent workers.

    Runs 3 investors in parallel (each on its own browser page).
    If an engine CAPTCHAs, switches to the other. Stops if both blocked.

    Returns dict with counts: enriched, errors, captcha_stopped.
    """
    if config is None:
        config = load_config()

    stats = {"enriched": 0, "errors": 0, "captcha_stopped": False}
    engines = ["duckduckgo", "bing"]
    blocked_engines = set()
    lock = asyncio.Lock()
    counter = [0]  # mutable counter for progress display

    batch = investor_ids[:batch_size]
    total = len(batch)
    semaphore = asyncio.Semaphore(10)

    async def _enrich_one(inv_id: int):
        if stats["captcha_stopped"]:
            return

        async with semaphore:
            if stats["captcha_stopped"]:
                return

            investor = get_investor(inv_id)
            name = investor.get("full_name", "?") if investor else "?"

            async with lock:
                counter[0] += 1
                num = counter[0]
                current_engine = engines[0] if engines[0] not in blocked_engines else engines[1]

            _console.print(f"  [{num}/{total}] Web search for {name} ({current_engine})...")

            try:
                data = await enrich_via_web_search(inv_id, engine=current_engine, config=config)

                if data.get("_captcha"):
                    async with lock:
                        blocked_engines.add(current_engine)
                        _console.print(f"  [yellow]CAPTCHA on {current_engine}, switching...[/yellow]")

                        other = [e for e in engines if e not in blocked_engines]
                        if not other:
                            stats["captcha_stopped"] = True
                            _console.print(f"  [red]Both engines blocked. Progress saved.[/red]")
                            return

                    # Retry with other engine
                    data = await enrich_via_web_search(inv_id, engine=other[0], config=config)
                    if data.get("_captcha"):
                        async with lock:
                            blocked_engines.add(other[0])
                            if len(blocked_engines) >= 2:
                                stats["captcha_stopped"] = True
                                _console.print(f"  [red]Both engines blocked. Progress saved.[/red]")
                        return

                if data and not data.get("_captcha"):
                    async with lock:
                        stats["enriched"] += 1
                else:
                    async with lock:
                        stats["errors"] += 1

            except Exception as e:
                _console.print(f"  [red]Error enriching {name}: {e}[/red]")
                async with lock:
                    stats["errors"] += 1

            # Small stagger so searches don't all hit DDG at the exact same moment
            await asyncio.sleep(random.randint(1, 3))

    # Launch all as tasks, semaphore limits to 3 concurrent
    tasks = [asyncio.create_task(_enrich_one(inv_id)) for inv_id in batch]
    await asyncio.gather(*tasks, return_exceptions=True)

    return stats


_CAPTCHA_SENTINEL = "_captcha"


async def _search_and_extract_pages(query: str, max_pages: int = 3, engine: str = "duckduckgo") -> list[str]:
    """Search via the specified engine and extract text from top result pages.

    Returns a list of extracted page text strings (up to max_pages).
    Skips LinkedIn URLs (we handle those separately).
    Returns ["_captcha"] if the search engine returned a CAPTCHA.
    """
    from linkedin.browser import get_browser

    browser = await get_browser()
    page = await browser.new_page()
    page_texts = []

    try:
        if engine == "bing":
            result_urls = await _search_bing(page, query)
        else:
            result_urls = await _search_duckduckgo(page, query)

        if not result_urls:
            return []

        # Propagate CAPTCHA signal
        if result_urls == [_CAPTCHA_SENTINEL]:
            return [_CAPTCHA_SENTINEL]

        # Filter out LinkedIn URLs
        result_urls = [u for u in result_urls if "linkedin.com" not in u.lower()]

        for url in result_urls[:max_pages]:
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=15000)
                await page.wait_for_timeout(random.randint(800, 1500))

                # Extract main text content
                text = await page.evaluate("""
                    () => {
                        const sel = document.querySelector('main') || document.querySelector('article') || document.body;
                        return sel ? sel.innerText : '';
                    }
                """)
                if text and len(text.strip()) > 50:
                    page_texts.append(text.strip()[:2000])
            except Exception:
                continue

    except Exception as e:
        _console.print(f"  [red]Search error ({engine}): {e}[/red]")
    finally:
        await page.close()

    return page_texts


async def _search_duckduckgo(page, query: str) -> list[str]:
    """Search DuckDuckGo and return result URLs."""
    encoded = quote_plus(query)
    url = f"https://duckduckgo.com/?q={encoded}"

    await page.goto(url, wait_until="load", timeout=20000)
    await page.wait_for_timeout(random.randint(1500, 3000))

    if await _is_captcha(page, "duckduckgo"):
        return ["_captcha"]

    # Scroll to load more results
    for _ in range(2):
        await page.evaluate(f"window.scrollBy(0, {random.randint(300, 600)})")
        await page.wait_for_timeout(random.randint(300, 700))

    links = await page.query_selector_all("a[data-testid='result-title-a']")
    urls = []
    for link in links:
        href = await link.get_attribute("href")
        if href and href.startswith("http"):
            # DuckDuckGo redirect extraction
            if "uddg=" in href:
                match = re.search(r'uddg=(https?[^&]+)', href)
                if match:
                    from urllib.parse import unquote
                    href = unquote(match.group(1))
            urls.append(href)

    return urls


async def _search_bing(page, query: str) -> list[str]:
    """Search Bing and return result URLs."""
    encoded = quote_plus(query)
    url = f"https://www.bing.com/search?q={encoded}"

    await page.goto(url, wait_until="load", timeout=20000)
    await page.wait_for_timeout(random.randint(1500, 3000))

    if await _is_captcha(page, "bing"):
        return ["_captcha"]

    links = await page.query_selector_all("#b_results h2 a")
    urls = []
    for link in links:
        href = await link.get_attribute("href")
        if href and href.startswith("http"):
            urls.append(href)

    return urls


async def _is_captcha(page, engine: str) -> bool:
    """Detect CAPTCHA or rate limit page for the specified engine."""
    content = await page.content()
    content_lower = content[:5000].lower()

    common_signals = ["captcha", "unusual traffic", "verify you are a human", "too many requests"]
    if any(signal in content_lower for signal in common_signals):
        return True

    if engine == "duckduckgo":
        if "sorry" in content_lower and "robot" in content_lower:
            return True
    elif engine == "bing":
        if "blocked" in content_lower or "captcha" in content_lower:
            return True

    return False
