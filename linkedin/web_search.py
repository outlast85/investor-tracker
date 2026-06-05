"""Web-based investor discovery via DuckDuckGo, Bing, and Google.

Searches multiple engines for investor LinkedIn profiles, rotating between
them to maximize results and avoid rate limits. Extracts profile URLs,
names, and headlines from search results.
"""

import asyncio
import random
import re
from urllib.parse import quote_plus

from playwright.async_api import async_playwright
from rich.console import Console

from core.config import get_serpapi_key, load_config
from core.database import (
    add_investor,
    get_discovered_by_name_like,
    get_investor_by_url,
    get_investors_by_name_like,
    log_activity,
    update_discovered_investor,
)
from discovery.base import _is_likely_investor
from discovery.dedup import names_match

_pw = None
_browser = None

_console = Console()


async def close_search_browser():
    """Clean up the standalone web search browser and playwright instance."""
    global _pw, _browser
    if _browser is not None:
        try:
            await _browser.close()
        except Exception:
            pass
        _browser = None
    if _pw is not None:
        try:
            await _pw.stop()
        except Exception:
            pass
        _pw = None


def generate_web_queries(config: dict | None = None) -> list[str]:
    """Build a large pool of unique search queries for investor LinkedIn profiles.

    Generates 150-250+ queries by combining investor roles, geographies, industries,
    stages, fund types, and ecosystem terms. Each query is unique so none need to be
    reused — the search loop runs through them once and stops.
    """
    if config is None:
        config = load_config()

    prefs = config.get("investor_preferences", {})
    startup = config.get("startup", {})

    industry = startup.get("industry", "").strip()
    stage = startup.get("funding_stage", "").strip()
    geography = prefs.get("geography", "Israel").strip()
    industries = prefs.get("industries", [])
    inv_types = prefs.get("types", ["angel", "vc"])
    stage_focus = prefs.get("stage_focus", [])

    queries = []
    site = "site:linkedin.com/in"

    # Expand compound industries: "AI/ML" → ["AI", "ML"]
    industry_parts = []
    for ind in industries:
        if "/" in ind:
            for part in ind.split("/"):
                part = part.strip()
                if part:
                    industry_parts.append(part)
        else:
            industry_parts.append(ind)
    # Also split the startup industry
    startup_industry_parts = []
    if industry:
        for part in industry.split("/"):
            part = part.strip()
            if part:
                startup_industry_parts.append(part)

    # --- Role terms (the actual titles people use on LinkedIn) ---
    role_terms = [
        "angel investor",
        "venture capital partner",
        "micro VC",
        "Managing Partner",
        "General Partner",
        "Venture Partner",
        "Investment Director",
        "Founding Partner",
        "Partner at",
        "investor",
        "fund manager",
        "venture capitalist",
        "Principal",
        "seed investor",
        "early stage investor",
        "startup investor",
        "pre-seed investor",
        "investment manager",
        "venture fund",
        "angel fund",
        "syndicate lead",
        "scout",
        "EIR",
        "entrepreneur in residence",
    ]

    # --- Geography terms ---
    geo_terms = [geography]
    if geography.lower() in ("israel", "il"):
        geo_terms += ["Tel Aviv", "Herzliya", "Raanana", "Jerusalem", "Haifa",
                      "Israel startup", "Israeli VC", "Israeli investor"]

    # --- 1. Role × Geography (core queries) ---
    for role in role_terms:
        for geo in geo_terms:
            if role.startswith('"') or ' ' not in role:
                queries.append(f'{site} {role} {geo}')
            else:
                queries.append(f'{site} "{role}" {geo}')

    # --- 2. Role × Industry (find investors in our space) ---
    for role in ["investor", "angel investor", "partner", "venture capital", "fund"]:
        for ind in industry_parts:
            queries.append(f'{site} {role} {ind} {geography}')
            # Also without geography for broader reach
            queries.append(f'{site} {role} {ind}')

    # --- 3. Stage × Geography ---
    for s in stage_focus:
        queries.append(f'{site} "{s}" investor {geography}')
        queries.append(f'{site} "{s}" fund {geography}')
        for geo in geo_terms:
            if geo != geography:
                queries.append(f'{site} "{s}" investor {geo}')

    # --- 4. Stage × Industry combos ---
    if stage:
        for ind in startup_industry_parts:
            queries.append(f'{site} "{stage}" {ind} investor {geography}')
            queries.append(f'{site} "{stage}" {ind} fund {geography}')
        for ind in industry_parts:
            queries.append(f'{site} "{stage}" {ind} investor {geography}')

    # --- 5. Fund/firm type queries ---
    fund_terms = [
        "seed fund", "pre-seed fund", "micro fund", "venture fund",
        "early stage fund", "startup fund", "angel syndicate",
        "first check fund", "emerging manager",
    ]
    for fund in fund_terms:
        queries.append(f'{site} "{fund}" {geography}')
        for geo in geo_terms:
            if geo != geography:
                queries.append(f'{site} "{fund}" {geo}')

    # --- 6. Ecosystem & community queries ---
    ecosystem_terms = [
        "startup nation fund investor",
        "Israeli tech investor",
        "Israel venture ecosystem",
        "Israel angel network",
        "Israel startup investor AI",
        "Israel deep tech investor",
        "Tel Aviv startup ecosystem investor",
        "Israel innovation investor",
        "Israel tech fund partner",
    ]
    if geography.lower() in ("israel", "il"):
        for term in ecosystem_terms:
            queries.append(f'{site} {term}')

    # --- 7. Domain-specific queries (matched to startup industry) ---
    _INDUSTRY_DOMAIN_TERMS = {
        "ai": ["generative AI", "AI startup", "artificial intelligence",
               "machine learning", "deep learning", "AI infrastructure",
               "applied AI", "AI automation", "LLM", "foundation model"],
        "adtech": ["digital advertising", "ad tech", "programmatic",
                   "advertising technology", "ad platform", "media buying"],
        "martech": ["marketing technology", "marketing automation",
                    "marketing platform", "growth marketing tech"],
        "video": ["AI video", "video technology", "video AI",
                  "generative video", "synthetic media", "short-form video"],
        "saas": ["B2B SaaS", "SaaS investor", "vertical SaaS",
                 "SMB SaaS", "enterprise SaaS", "cloud software"],
        "creator": ["creator economy", "creator tools", "content creator platform"],
    }
    industry_lower = industry.lower() if industry else ""
    industries_lower = " ".join(i.lower() for i in industries)
    matched_domains = set()
    for key, terms in _INDUSTRY_DOMAIN_TERMS.items():
        if key in industry_lower or key in industries_lower:
            matched_domains.update(terms)

    for domain_term in matched_domains:
        queries.append(f'{site} investor "{domain_term}" {geography}')
        queries.append(f'{site} fund "{domain_term}" {geography}')
        # Without geography for broader reach
        queries.append(f'{site} investor "{domain_term}"')

    # --- 8. Named fund/accelerator ecosystem queries ---
    if geography.lower() in ("israel", "il"):
        il_fund_names = [
            "OurCrowd", "iAngels", "Aleph", "Pitango", "JVP",
            "Viola Ventures", "Grove Ventures", "Cardumen Capital",
            "TLV Partners", "Entrée Capital", "Vertex Ventures Israel",
            "Magma VC", "Vintage Investment Partners", "Peregrine Ventures",
            "Firstime Ventures", "Arieli Capital", "Crescendo Venture Partners",
            "StageOne Ventures", "Flint Capital", "Innogy Innovation Hub",
        ]
        for fund_name in il_fund_names:
            queries.append(f'{site} "{fund_name}" partner')
            queries.append(f'{site} "{fund_name}" investor')

    # --- Deduplicate (case-insensitive) ---
    seen = set()
    unique = []
    for q in queries:
        normalized = q.lower()
        if normalized not in seen:
            seen.add(normalized)
            unique.append(q)

    return unique


_ENGINES = ["duckduckgo", "bing", "google"]


async def web_search(query: str, max_pages: int = 0) -> list[dict]:
    """Search for investor profiles via DuckDuckGo and add new ones to DB.

    Paginates until DDG runs out of results (max_pages=0 means unlimited).
    """
    serpapi_key = get_serpapi_key()
    if serpapi_key:
        return await _search_via_serpapi(query, serpapi_key, max_results=50)

    # DDG only — Google and Bing always hit CAPTCHA with automated searches
    try:
        return await _search_via_duckduckgo(query, max_pages=max_pages)
    except Exception as e:
        _console.print(f"  [red]DuckDuckGo error: {e}[/red]")
        return []


async def _get_browser():
    """Get or launch a standalone Chromium browser for web search."""
    global _pw, _browser
    if _browser is not None:
        try:
            _ = _browser.contexts
            return _browser
        except Exception:
            _browser = None

    if _pw is None:
        _pw = await async_playwright().start()

    _browser = await _pw.chromium.launch(
        headless=False,
        args=["--disable-blink-features=AutomationControlled"],
    )
    return _browser


async def _search_via_duckduckgo(query: str, max_pages: int = 0) -> list[dict]:
    """Search DuckDuckGo via Playwright, clicking 'More Results' until exhausted.

    DDG appends results to the same DOM when "More Results" is clicked.
    We track how many result links we've already processed so each page
    iteration only looks at the new elements. max_pages=0 means unlimited.
    """
    browser = await _get_browser()
    page = await browser.new_page()
    results = []
    seen_urls = set()
    processed_link_count = 0

    try:
        encoded = quote_plus(query)
        url = f"https://duckduckgo.com/?q={encoded}"

        _console.print(f"  [dim]Searching DuckDuckGo (all available pages)...[/dim]")
        await page.goto(url, wait_until="load", timeout=30000)
        await page.wait_for_timeout(4000)

        page_num = -1
        while True:
            page_num += 1
            if max_pages > 0 and page_num >= max_pages:
                break
            # Scroll to load lazy content
            for _ in range(3):
                await page.evaluate(f"window.scrollBy(0, {random.randint(300, 600)})")
                await page.wait_for_timeout(random.randint(500, 1200))
            await page.wait_for_timeout(2000)

            if page_num == 0:
                page_content = await page.content()
                if page_content.lower().count("linkedin.com/in") == 0:
                    import os
                    if os.environ.get("INVESTOR_DEBUG"):
                        try:
                            from pathlib import Path
                            debug_path = str(Path(__file__).resolve().parent.parent / "debug_ddg.html")
                            with open(debug_path, "w", encoding="utf-8") as f:
                                f.write(page_content)
                            _console.print(f"  [yellow]No results. Debug saved to debug_ddg.html[/yellow]")
                        except Exception:
                            pass
                    break

            # Only process NEW result links (skip ones we already handled)
            all_links = await page.query_selector_all("a[data-testid='result-title-a']")
            new_links = all_links[processed_link_count:]
            processed_link_count = len(all_links)

            page_results = await _extract_from_links(new_links, seen_urls)
            results.extend(page_results)
            _console.print(f"  [dim]Page {page_num + 1}: {len(page_results)} new profiles (total: {len(results)})[/dim]")

            # If this page had zero new profiles, no point continuing
            if not page_results and page_num > 0:
                _console.print(f"  [dim]No new profiles on this page, stopping.[/dim]")
                break

            # Try to load more results
            loaded_more = await _ddg_next_page(page, processed_link_count)
            if not loaded_more:
                _console.print(f"  [dim]No more results available.[/dim]")
                break

        # Fallback: regex on raw HTML if no structured results found at all
        if not results:
            _console.print(f"  [dim]Fallback: extracting URLs from HTML...[/dim]")
            page_content = await page.content()
            url_matches = re.findall(
                r'https?://[a-z]{2,3}\.linkedin\.com/in/[a-zA-Z0-9_-]+',
                page_content,
            )
            for match_url in url_matches:
                clean = _extract_linkedin_url(match_url)
                if clean and clean not in seen_urls:
                    seen_urls.add(clean)
                    slug = clean.split("/in/")[-1]
                    name = _slug_to_name(slug)
                    results.append({
                        "full_name": name,
                        "linkedin_url": clean,
                        "headline": "",
                        "location": "",
                    })
            _console.print(f"  [dim]Regex found {len(results)} URLs[/dim]")

    except Exception as e:
        _console.print(f"  [red]Search error: {e}[/red]")
    finally:
        await page.close()

    return _dedupe_and_save(results, query)


async def _extract_from_links(links: list, seen_urls: set) -> list[dict]:
    """Extract LinkedIn profiles from a list of DDG result link elements.

    Only processes links not already in seen_urls.
    """
    results = []

    for link in links:
        try:
            href = await link.get_attribute("href")
            if not href or "linkedin.com/in/" not in href:
                continue

            linkedin_url = _extract_linkedin_url(href)
            if not linkedin_url or linkedin_url in seen_urls:
                continue
            seen_urls.add(linkedin_url)

            title_text = (await link.inner_text()).strip()
            title_text = title_text.replace('\u200f', '').replace('\u200e', '')

            name, headline = _parse_ddg_title(title_text)

            snippet = ""
            try:
                snippet_el = await link.evaluate_handle(
                    "el => { let p = el.closest('article') || el.closest('li') || el.parentElement.parentElement.parentElement; "
                    "let s = p ? p.querySelector('[data-result=\"snippet\"]') || p.querySelector('span:last-of-type') : null; "
                    "return s; }"
                )
                if snippet_el:
                    s_text = await snippet_el.inner_text()
                    if s_text and s_text.strip() != title_text:
                        snippet = s_text.strip()
            except Exception:
                pass

            if not headline and snippet:
                headline = snippet[:200]

            results.append({
                "full_name": name,
                "linkedin_url": linkedin_url,
                "headline": headline,
                "location": "",
            })
        except Exception:
            continue

    return results


async def _ddg_next_page(page, link_count_before: int) -> bool:
    """Click DuckDuckGo's 'More Results' button to load the next page.

    Returns True if more result links appeared in the DOM after clicking.
    """
    more_btn = await page.query_selector("button#more-results")
    if not more_btn:
        more_btn = await page.query_selector("a.result--more__btn")
    if not more_btn:
        more_btn = await page.query_selector("button:has-text('More')")

    if not more_btn:
        return False

    try:
        await more_btn.scroll_into_view_if_needed()
        await page.wait_for_timeout(random.randint(500, 1000))
        await more_btn.click()
        await page.wait_for_timeout(random.randint(3000, 5000))

        after_count = len(await page.query_selector_all("a[data-testid='result-title-a']"))
        return after_count > link_count_before
    except Exception:
        return False


async def _search_via_bing(query: str, max_pages: int = 3) -> list[dict]:
    """Search Bing via Playwright and extract LinkedIn profiles."""
    browser = await _get_browser()
    page = await browser.new_page()
    results = []
    seen_urls = set()

    try:
        encoded = quote_plus(query)
        url = f"https://www.bing.com/search?q={encoded}"

        _console.print(f"  [dim]Searching Bing (up to {max_pages} pages)...[/dim]")
        await page.goto(url, wait_until="load", timeout=30000)
        await page.wait_for_timeout(random.randint(3000, 5000))

        # Check for CAPTCHA
        content = await page.content()
        if "captcha" in content[:5000].lower() or "blocked" in content[:5000].lower():
            _console.print(f"  [yellow]Bing CAPTCHA detected, skipping.[/yellow]")
            return []

        for page_num in range(max_pages):
            # Extract result links
            links = await page.query_selector_all("#b_results h2 a")
            page_results = []

            for link in links:
                try:
                    href = await link.get_attribute("href")
                    if not href or "linkedin.com/in/" not in href:
                        continue

                    linkedin_url = _extract_linkedin_url(href)
                    if not linkedin_url or linkedin_url in seen_urls:
                        continue
                    seen_urls.add(linkedin_url)

                    title_text = (await link.inner_text()).strip()
                    name, headline = _parse_ddg_title(title_text)

                    page_results.append({
                        "full_name": name,
                        "linkedin_url": linkedin_url,
                        "headline": headline,
                        "location": "",
                    })
                except Exception:
                    continue

            results.extend(page_results)
            _console.print(f"  [dim]Page {page_num + 1}: {len(page_results)} profiles (total: {len(results)})[/dim]")

            # Try next page
            if page_num < max_pages - 1:
                next_btn = await page.query_selector("a.sb_pagN")
                if not next_btn:
                    break
                try:
                    await next_btn.click()
                    await page.wait_for_timeout(random.randint(3000, 5000))
                except Exception:
                    break

    except Exception as e:
        _console.print(f"  [red]Bing search error: {e}[/red]")
    finally:
        await page.close()

    return _dedupe_and_save(results, query)


async def _search_via_google(query: str, max_pages: int = 3) -> list[dict]:
    """Search Google directly via Playwright and extract LinkedIn profiles."""
    browser = await _get_browser()
    page = await browser.new_page()
    results = []
    seen_urls = set()

    try:
        encoded = quote_plus(query)
        url = f"https://www.google.com/search?q={encoded}&num=20"

        _console.print(f"  [dim]Searching Google (up to {max_pages} pages)...[/dim]")
        await page.goto(url, wait_until="load", timeout=30000)
        await page.wait_for_timeout(random.randint(3000, 5000))

        # Check for CAPTCHA / consent
        content = await page.content()
        content_lower = content[:5000].lower()
        if "captcha" in content_lower or "unusual traffic" in content_lower:
            _console.print(f"  [yellow]Google CAPTCHA detected, skipping.[/yellow]")
            return []

        # Handle cookie consent if present
        consent_btn = await page.query_selector("button:has-text('Accept all')")
        if not consent_btn:
            consent_btn = await page.query_selector("button:has-text('I agree')")
        if consent_btn:
            await consent_btn.click()
            await page.wait_for_timeout(2000)

        for page_num in range(max_pages):
            # Google result links are in <a> tags with href containing linkedin
            links = await page.query_selector_all("a[href*='linkedin.com/in/']")
            page_results = []

            for link in links:
                try:
                    href = await link.get_attribute("href")
                    if not href:
                        continue

                    linkedin_url = _extract_linkedin_url(href)
                    if not linkedin_url or linkedin_url in seen_urls:
                        continue
                    seen_urls.add(linkedin_url)

                    # Get the visible title text
                    title_el = await link.query_selector("h3")
                    title_text = ""
                    if title_el:
                        title_text = (await title_el.inner_text()).strip()
                    if not title_text:
                        title_text = (await link.inner_text()).strip()

                    name, headline = _parse_ddg_title(title_text)

                    page_results.append({
                        "full_name": name,
                        "linkedin_url": linkedin_url,
                        "headline": headline,
                        "location": "",
                    })
                except Exception:
                    continue

            results.extend(page_results)
            _console.print(f"  [dim]Page {page_num + 1}: {len(page_results)} profiles (total: {len(results)})[/dim]")

            # Try next page
            if page_num < max_pages - 1:
                next_btn = await page.query_selector("a#pnnext")
                if not next_btn:
                    next_btn = await page.query_selector("a:has-text('Next')")
                if not next_btn:
                    break
                try:
                    await next_btn.click()
                    await page.wait_for_timeout(random.randint(3000, 5000))
                except Exception:
                    break

    except Exception as e:
        _console.print(f"  [red]Google search error: {e}[/red]")
    finally:
        await page.close()

    return _dedupe_and_save(results, query)


async def _search_via_serpapi(query: str, api_key: str, max_results: int = 20) -> list[dict]:
    """Search Google via SerpAPI and parse results."""
    import httpx

    results = []

    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.get(
                "https://serpapi.com/search",
                params={"q": query, "api_key": api_key, "num": max_results, "engine": "google"},
            )
        data = resp.json()
    except Exception as e:
        _console.print(f"  [yellow]SerpAPI error: {e}[/yellow]")
        return results

    for item in data.get("organic_results", []):
        link = item.get("link", "")
        if "linkedin.com/in/" not in link:
            continue

        linkedin_url = _extract_linkedin_url(link)
        if not linkedin_url:
            continue

        title = item.get("title", "")
        snippet = item.get("snippet", "")
        name, headline = _parse_ddg_title(title)
        if not headline:
            headline = snippet[:200]

        results.append({
            "full_name": name,
            "linkedin_url": linkedin_url,
            "headline": headline,
            "location": "",
        })

    return _dedupe_and_save(results, query)


def _dedupe_and_save(profiles: list[dict], query: str) -> list[dict]:
    """Deduplicate profiles and save new ones to the database."""
    results = []
    seen_urls = set()

    for profile in profiles:
        url = profile.get("linkedin_url", "")
        if not url or url in seen_urls:
            continue
        seen_urls.add(url)

        existing = get_investor_by_url(url)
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
            elif not _is_likely_investor(profile.get("headline", "")):
                profile["is_new"] = False
                _console.print(f"    [dim]⊘ skipped (non-investor):[/dim] {name or '?'} — {profile.get('headline', '')[:60]}")
                continue
            else:
                inv_id = add_investor(
                    linkedin_url=url,
                    full_name=name,
                    headline=profile.get("headline", ""),
                    location=profile.get("location", ""),
                )
                profile["id"] = inv_id
                profile["is_new"] = True
                _console.print(f"    [green]+[/green] {name or '?'} — {profile.get('headline', '')[:60]}")
                log_activity("investor_found", investor_id=inv_id, details={"query": query, "source": "web"})

                # Link any matching discovered investors
                if name:
                    disc_candidates = get_discovered_by_name_like(name)
                    for dc in disc_candidates:
                        if dc["status"] == "pending" and names_match(name, dc["name"] or ""):
                            update_discovered_investor(dc["id"], status="merged", matched_investor_id=inv_id)

        results.append(profile)

    return results


def _extract_linkedin_url(href: str) -> str:
    """Extract a clean LinkedIn profile URL from a search result href."""
    # DDG wraps URLs in redirects
    if "uddg=" in href:
        match = re.search(r'uddg=(https?[^&]+)', href)
        if match:
            from urllib.parse import unquote
            href = unquote(match.group(1))

    if "/url?" in href:
        match = re.search(r'[?&]q=(https?[^&]+)', href)
        if match:
            from urllib.parse import unquote
            href = unquote(match.group(1))

    match = re.search(r"https?://[a-z]{2,3}\.linkedin\.com/in/([^/?#&\s]+)", href)
    if match:
        # Normalize to www.linkedin.com so il.linkedin.com and uk.linkedin.com
        # don't create duplicate investors for the same profile
        return f"https://www.linkedin.com/in/{match.group(1)}"
    return ""


def _parse_ddg_title(title: str) -> tuple[str, str]:
    """Parse a DuckDuckGo result title into (name, headline).

    DDG titles for LinkedIn look like:
    'David Almagor - Serial entrepreneur, Angel investor... | LinkedIn'
    'Nathan Low - Angel Investor & Investment Banker | LinkedIn'
    """
    if not title:
        return "", ""

    # Remove "| LinkedIn" or "- LinkedIn" suffix
    title = re.sub(r'\s*[|–\-]\s*LinkedIn\s*$', '', title, flags=re.IGNORECASE)

    # Split into name and headline on first " - " or " – "
    parts = re.split(r'\s+[-–]\s+', title, maxsplit=1)

    name = parts[0].strip()
    headline = parts[1].strip() if len(parts) > 1 else ""

    # Clean up name
    name = name.strip('\u200f\u200e ')
    # Strip trailing punctuation (commas, semicolons) from parser artifacts
    name = name.rstrip(',;:')

    if name and 1 <= len(name.split()) <= 5 and len(name) < 60:
        return name, headline

    return title[:60].strip(), ""


def _slug_to_name(slug: str) -> str:
    """Convert a LinkedIn URL slug to a rough name guess."""
    # Remove trailing hash/numbers
    slug = re.sub(r'-[a-f0-9]{6,}$', '', slug)
    # Replace hyphens with spaces and title case
    name = slug.replace('-', ' ').title()
    return name if len(name) < 60 else ""


# Backward-compatible aliases
generate_google_queries = generate_web_queries
search_google = web_search
