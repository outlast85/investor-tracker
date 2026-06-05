"""Public LinkedIn profile scraping without login.

Visits linkedin.com/in/username in a standalone browser (no cookies/login)
to extract whatever's publicly visible. Falls back to <meta> tags if
the profile is behind an authwall. Never replaces richer existing data.
"""

import asyncio
import random
from typing import Callable

from rich.console import Console

from core.database import get_investor, log_activity, update_investor
from linkedin.browser import get_browser, human_scroll

_console = Console()


async def scrape_public_profile(investor_id: int) -> dict:
    """Scrape a single investor's public LinkedIn profile (no login).

    Returns dict of extracted fields, or empty dict on failure.
    """
    investor = get_investor(investor_id)
    if not investor:
        return {}

    url = investor.get("linkedin_url", "")
    if not url:
        return {}

    browser = await get_browser()
    page = await browser.new_page()

    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=20000)
        await page.wait_for_timeout(random.randint(2000, 4000))

        if await _is_captcha(page):
            _console.print("  [red]CAPTCHA detected on LinkedIn[/red]")
            return {"_captcha": True}

        page_content = await page.content()
        current_url = page.url

        if _is_authwalled(current_url, page_content):
            _console.print(f"  [yellow]Authwall for {investor.get('full_name', '?')} — extracting meta tags[/yellow]")
            data = await _extract_meta_data(page)
        else:
            await human_scroll(page, scrolls=2)
            await page.wait_for_timeout(random.randint(1000, 2000))
            data = await _extract_public_data(page)

        if data and any(v for k, v in data.items() if not k.startswith("_")):
            _safe_update(investor_id, data, investor)
            log_activity("enriched_public_scrape", investor_id=investor_id,
                         details={"fields": [k for k, v in data.items() if v and not k.startswith("_")]})

        return data

    except Exception as e:
        _console.print(f"  [red]Error scraping {url}: {e}[/red]")
        return {}
    finally:
        await page.close()


async def scrape_public_profiles_batch(
    investor_ids: list[int],
    delay_range: tuple[int, int] = (5, 10),
    batch_size: int = 50,
    progress_callback: Callable | None = None,
) -> dict:
    """Scrape public LinkedIn profiles in batches of batch_size.

    Returns dict with counts: scraped, skipped (authwall), captcha_stopped, errors.
    Stops immediately on CAPTCHA detection.
    """
    stats = {"scraped": 0, "authwalled": 0, "errors": 0, "captcha_stopped": False}
    total = len(investor_ids)

    for i, inv_id in enumerate(investor_ids[:batch_size]):
        investor = get_investor(inv_id)
        name = investor.get("full_name", "?") if investor else "?"
        _console.print(f"  [{i + 1}/{min(batch_size, total)}] Scraping {name}...")

        result = await scrape_public_profile(inv_id)

        if result.get("_captcha"):
            stats["captcha_stopped"] = True
            _console.print(f"  [red]Blocked after {i} investors. Progress saved. Try again later.[/red]")
            break

        if result.get("_authwalled"):
            stats["authwalled"] += 1
        elif result:
            stats["scraped"] += 1
        else:
            stats["errors"] += 1

        if progress_callback:
            progress_callback(i + 1, min(batch_size, total))

        # Human-like delay between profiles
        if i < min(batch_size, total) - 1:
            delay = random.randint(delay_range[0], delay_range[1])
            await asyncio.sleep(delay)

    return stats


async def _extract_public_data(page) -> dict:
    """Extract profile data from a public (non-authwalled) LinkedIn page.

    Tries DOM selectors for name, headline, about, location.
    Falls back to meta tags if DOM extraction fails.
    """
    data = {}

    # Name
    name_el = await page.query_selector("h1")
    if name_el:
        data["full_name"] = (await name_el.inner_text()).strip()

    # Headline — usually in a div below the name
    headline_el = await page.query_selector("div.text-body-medium")
    if headline_el:
        data["headline"] = (await headline_el.inner_text()).strip()

    # Location
    location_el = await page.query_selector("span.text-body-small.inline.t-black--light.break-words")
    if location_el:
        data["location"] = (await location_el.inner_text()).strip()

    # About section
    about_el = await page.query_selector("section.pv-about-section div.inline-show-more-text")
    if not about_el:
        about_el = await page.query_selector("#about ~ div div.inline-show-more-text")
    if not about_el:
        # Try a broader selector for public profiles
        about_el = await page.query_selector("section:has(#about) div span[aria-hidden='true']")
    if about_el:
        data["about"] = (await about_el.inner_text()).strip()

    # Experience section — grab all role titles
    experience_items = await page.query_selector_all(
        "section:has(#experience) li div div div div span[aria-hidden='true']"
    )
    if experience_items:
        exp_texts = []
        for item in experience_items[:10]:
            text = (await item.inner_text()).strip()
            if text:
                exp_texts.append(text)
        if exp_texts:
            data["experience"] = " | ".join(exp_texts)

    # If DOM extraction got nothing useful, fall back to meta tags
    if not data.get("full_name") and not data.get("headline"):
        meta_data = await _extract_meta_data(page)
        data.update(meta_data)

    return data


async def _extract_meta_data(page) -> dict:
    """Extract partial profile data from <meta> tags (works on authwalled pages).

    LinkedIn always renders og:title, og:description, og:image in <meta> tags
    even on authwalled pages.
    """
    data = {"_authwalled": True}

    # og:title usually has "FirstName LastName - Headline | LinkedIn"
    og_title = await page.query_selector('meta[property="og:title"]')
    if og_title:
        title = await og_title.get_attribute("content") or ""
        title = title.replace(" | LinkedIn", "").strip()
        parts = title.split(" - ", 1)
        if parts:
            data["full_name"] = parts[0].strip()
        if len(parts) > 1:
            data["headline"] = parts[1].strip()

    # og:description often has a snippet of the about section
    og_desc = await page.query_selector('meta[property="og:description"]')
    if og_desc:
        desc = await og_desc.get_attribute("content") or ""
        if desc and len(desc) > 20:
            data["about"] = desc.strip()

    # description meta tag can have location info
    meta_desc = await page.query_selector('meta[name="description"]')
    if meta_desc:
        desc = await meta_desc.get_attribute("content") or ""
        # LinkedIn descriptions often contain "Location: ..."
        if "location" not in data and desc:
            # Try to find location pattern
            for marker in [" · ", " - "]:
                if marker in desc:
                    parts = desc.split(marker)
                    for part in parts:
                        part = part.strip()
                        # Location-like: short, no common non-location words
                        if 2 < len(part) < 40 and not any(w in part.lower() for w in ["experience", "connection", "view", "linkedin"]):
                            data["location"] = part
                            break

    return data


def _is_authwalled(url: str, content: str) -> bool:
    """Detect if LinkedIn redirected to an authwall."""
    if "/authwall" in url or "/login" in url:
        return True
    if "authwall" in content[:5000].lower():
        return True
    return False


async def _is_captcha(page) -> bool:
    """Detect CAPTCHA or rate limit page on LinkedIn."""
    url = page.url.lower()
    if "challenge" in url or "captcha" in url or "checkpoint" in url:
        return True

    content = await page.content()
    content_lower = content[:5000].lower()
    captcha_signals = [
        "captcha",
        "unusual traffic",
        "security verification",
        "verify you are a human",
        "please verify",
        "too many requests",
        "rate limit",
    ]
    return any(signal in content_lower for signal in captcha_signals)


def _safe_update(investor_id: int, new_data: dict, existing: dict) -> None:
    """Update investor fields, never replacing richer existing data with empty/shorter values."""
    updates = {}

    for field in ("full_name", "headline", "location", "about"):
        new_val = new_data.get(field, "")
        if not new_val or field.startswith("_"):
            continue
        existing_val = existing.get(field, "") or ""
        # Only update if existing is empty or new value is longer
        if not existing_val or (len(new_val) > len(existing_val)):
            updates[field] = new_val

    # Experience: merge with existing
    new_exp = new_data.get("experience", "")
    if new_exp:
        existing_exp = existing.get("experience", "") or ""
        if not existing_exp or len(new_exp) > len(existing_exp):
            updates["experience"] = new_exp

    if updates:
        update_investor(investor_id, **updates)
