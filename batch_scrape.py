#!/usr/bin/env python3
"""Batch scrape and enrich all investors — fast mode with short delays."""

import asyncio
import random
import sys
from pathlib import Path
from functools import partial

# Force unbuffered output
print = partial(print, flush=True)

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core.database import init_db, get_all_investors, update_investor
from linkedin.browser import get_browser_context, get_page, is_logged_in, manual_login, close_browser, human_scroll
from linkedin.profile import scrape_profile


async def fast_scrape_profile(page, linkedin_url, investor_id):
    """Scrape a profile using an existing page — no new browser context."""
    await page.goto(linkedin_url, wait_until="domcontentloaded", timeout=20000)
    await asyncio.sleep(1)
    await human_scroll(page, scrolls=1)

    data = {}

    # Full name
    name_el = await page.query_selector("h1.text-heading-xlarge")
    if name_el:
        data["full_name"] = (await name_el.inner_text()).strip()

    # Headline
    headline_el = await page.query_selector("div.text-body-medium.break-words")
    if headline_el:
        data["headline"] = (await headline_el.inner_text()).strip()

    # Location
    location_el = await page.query_selector("span.text-body-small.inline.t-black--light.break-words")
    if location_el:
        data["location"] = (await location_el.inner_text()).strip()

    # About section — click "see more" first if present, then grab text
    see_more = await page.query_selector("div#about ~ div button.inline-show-more-text__button")
    if not see_more:
        see_more = await page.query_selector("div#about ~ div button[aria-expanded='false']")
    if see_more:
        try:
            await see_more.click()
            await asyncio.sleep(0.5)
        except Exception:
            pass

    about_el = await page.query_selector("div#about ~ div div.display-flex")
    if not about_el:
        about_el = await page.query_selector("section:has(#about) div.display-flex")
    if about_el:
        text = (await about_el.inner_text()).strip()
        # Clean up — remove the "About" / "על אודות" header if present
        for prefix in ["About\n", "על אודות\n"]:
            if text.startswith(prefix):
                text = text[len(prefix):].strip()
        if len(text) > 10:
            data["about"] = text

    # Current company from experience
    exp_el = await page.query_selector("section#experience ~ div li.artdeco-list__item div.display-flex span[aria-hidden='true']")
    if not exp_el:
        exp_el = await page.query_selector("div#experience ~ div li.pvs-list__paged-list-item div.display-flex span[aria-hidden='true']")
    if exp_el:
        data["company"] = (await exp_el.inner_text()).strip()

    # Parse investment focus from headline + about
    text = f"{data.get('about', '')} {data.get('headline', '')}".lower()
    focus_areas = []
    if any(s in text for s in ["pre-seed", "preseed"]):
        focus_areas.append("Pre-Seed")
    if "seed" in text and "pre-seed" not in text:
        focus_areas.append("Seed")
    if "series a" in text:
        focus_areas.append("Series A")
    for kw, label in {"saas": "SaaS", "b2b": "B2B", "fintech": "Fintech", "ai": "AI/ML", "enterprise": "Enterprise", "cybersecurity": "Cybersecurity"}.items():
        if kw in text:
            focus_areas.append(label)
    if focus_areas:
        data["investment_focus"] = ", ".join(focus_areas)

    # Update DB
    update_investor(investor_id, **data)
    return data


async def batch_scrape():
    init_db()

    investors = get_all_investors()
    # Re-scrape anyone missing the about section
    unscraped = [inv for inv in investors if not inv.get("about")]
    print(f"Total investors: {len(investors)}, unscraped: {len(unscraped)}")

    if not unscraped:
        print("All investors already scraped!")
        # Just re-score
        from intelligence.scorer import score_all_investors
        scored = score_all_investors()
        print(f"Top 5:")
        for inv in scored[:5]:
            print(f"  {inv['full_name']}: {inv['fit_score']}")
        return

    page = await get_page()
    if not await is_logged_in(page):
        print("Not logged in to LinkedIn. Please log in in the browser window.")
        logged_in = await manual_login()
        if not logged_in:
            print("Login failed. Exiting.")
            return

    print(f"Logged in. Fast-scraping {len(unscraped)} profiles (5-10s delays)...")

    success = 0
    failed = 0

    for i, inv in enumerate(unscraped, 1):
        name = inv.get("full_name", "Unknown")
        url = inv.get("linkedin_url", "")
        print(f"[{i}/{len(unscraped)}] {name}", end=" ... ")

        try:
            data = await fast_scrape_profile(page, url, inv["id"])
            fields = [k for k, v in data.items() if v]
            print(f"OK ({', '.join(fields)})")
            success += 1
        except Exception as e:
            print(f"FAIL ({e})")
            failed += 1

        # Short delay between profiles
        if i < len(unscraped):
            await asyncio.sleep(random.uniform(2, 4))

    print(f"\nDone! Scraped: {success}, Failed: {failed}")

    # Run LLM enrichment on all scraped profiles
    print("\nEnriching profiles via LLM...")
    from intelligence.enrichment import enrich_from_profile
    enriched = 0
    for inv in get_all_investors():
        if inv.get("about") or inv.get("location"):
            try:
                result = enrich_from_profile(inv["id"])
                if result:
                    enriched += 1
            except Exception:
                pass
    print(f"Enriched: {enriched}")

    # Re-score
    print("\nRe-scoring all investors...")
    from intelligence.scorer import score_all_investors
    scored = score_all_investors()
    print(f"Scoring complete. Top 10:")
    for inv in scored[:10]:
        print(f"  {inv['full_name']}: {inv['fit_score']}")

    await close_browser()


if __name__ == "__main__":
    asyncio.run(batch_scrape())
