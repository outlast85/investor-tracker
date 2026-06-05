"""LinkedIn profile scraping with full experience/education extraction.

Scrapes investor profiles for structured data including full work history,
education, about section, and company info. Extracts portfolio company
mentions from experience titles (e.g. "Board Member at CompanyX").
Auto-triggers LLM enrichment after scraping.
"""

import json
import re

from playwright.async_api import Page

from core.database import update_investor, log_activity
from linkedin.browser import get_page, human_scroll
from linkedin.rate_limiter import RateLimiter

INVESTMENT_KEYWORDS = [
    "investor", "angel", "venture", "vc", "fund", "portfolio",
    "seed", "pre-seed", "series", "startup", "invest", "capital",
    "partner", "managing", "founding partner", "general partner",
]

# Experience titles that suggest portfolio/board involvement
_BOARD_TITLE_PATTERNS = [
    r"board\s*(member|director|observer|advisor)",
    r"advisor\s*(to|at|for)",
    r"mentor\s*(at|for)",
    r"venture\s*partner",
]


async def scrape_profile(linkedin_url: str, investor_id: int) -> dict:
    """Scrape a LinkedIn profile and update the database with extracted data.

    Extracts: name, headline, location, about, company, full experience list,
    education, investment focus, and portfolio companies from board/advisor roles.
    After scraping, triggers LLM-based enrichment to extract structured data.
    """
    page = await get_page()
    rate_limiter = RateLimiter()

    await page.goto(linkedin_url, wait_until="domcontentloaded", timeout=30000)
    await rate_limiter.short_delay()
    await human_scroll(page, scrolls=2)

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

    # About section
    about = await _get_about_section(page)
    if about:
        data["about"] = about

    # Full experience list
    experience_entries = await _get_experience_list(page)
    if experience_entries:
        data["experience"] = json.dumps(experience_entries)

    # Current company (first experience entry or dedicated extraction)
    company = await _get_current_company(page)
    if company:
        data["company"] = company
    elif experience_entries:
        data["company"] = experience_entries[0].get("company", "")

    # Education
    education = await _get_education(page)

    # Parse investment focus from about + headline
    investment_focus = _parse_investment_focus(
        data.get("about", ""),
        data.get("headline", ""),
    )
    if investment_focus:
        data["investment_focus"] = investment_focus

    # Extract portfolio companies from board/advisor roles in experience
    portfolio_companies = _extract_portfolio_from_experience(experience_entries)
    if portfolio_companies:
        data["portfolio"] = portfolio_companies

    # Update DB
    update_investor(investor_id, **data)
    log_activity("profile_scraped", investor_id=investor_id, details={"url": linkedin_url})

    # Auto-trigger LLM enrichment
    try:
        from intelligence.enrichment import enrich_from_profile
        enrich_from_profile(investor_id)
    except Exception:
        pass  # Enrichment is optional — don't fail the scrape

    return data


async def _get_about_section(page: Page) -> str:
    """Extract the about/summary section, expanding 'see more' if needed."""
    see_more = await page.query_selector("section.pv-about-section button.inline-show-more-text__button")
    if see_more:
        await see_more.click()
        await page.wait_for_timeout(500)

    about_el = await page.query_selector("section.pv-about-section div.inline-show-more-text")
    if about_el:
        return (await about_el.inner_text()).strip()

    about_section = await page.query_selector("div#about ~ div.display-flex div.inline-show-more-text")
    if about_section:
        return (await about_section.inner_text()).strip()

    return ""


async def _get_experience_list(page: Page) -> list[dict]:
    """Extract full work history from the experience section.

    Returns a list of dicts with 'title', 'company', 'duration', and 'description' keys.
    """
    entries = []

    # Try to find experience section items
    exp_items = await page.query_selector_all(
        "section#experience ~ div ul li.artdeco-list__item"
    )

    if not exp_items:
        # Alternative selector
        exp_items = await page.query_selector_all(
            "div#experience ~ div li.pvs-list__paged-list-item"
        )

    for item in exp_items:
        try:
            entry = {}

            # Title
            title_el = await item.query_selector("div.display-flex.align-items-center span[aria-hidden='true']")
            if title_el:
                entry["title"] = (await title_el.inner_text()).strip()

            # Company name
            company_el = await item.query_selector("span.t-14.t-normal span[aria-hidden='true']")
            if company_el:
                entry["company"] = (await company_el.inner_text()).strip()

            # Duration/dates
            date_el = await item.query_selector("span.t-14.t-normal.t-black--light span[aria-hidden='true']")
            if date_el:
                entry["duration"] = (await date_el.inner_text()).strip()

            # Description (if expanded)
            desc_el = await item.query_selector("div.inline-show-more-text span[aria-hidden='true']")
            if desc_el:
                entry["description"] = (await desc_el.inner_text()).strip()

            if entry.get("title") or entry.get("company"):
                entries.append(entry)
        except Exception:
            continue

    return entries


async def _get_current_company(page: Page) -> str:
    """Extract the current/most recent company name."""
    exp_el = await page.query_selector(
        "section#experience ~ div li.artdeco-list__item div.display-flex span[aria-hidden='true']"
    )
    if exp_el:
        return (await exp_el.inner_text()).strip()
    return ""


async def _get_education(page: Page) -> list[dict]:
    """Extract education entries from the profile."""
    entries = []

    edu_items = await page.query_selector_all(
        "section#education ~ div ul li.artdeco-list__item"
    )

    if not edu_items:
        edu_items = await page.query_selector_all(
            "div#education ~ div li.pvs-list__paged-list-item"
        )

    for item in edu_items:
        try:
            entry = {}
            school_el = await item.query_selector("div.display-flex span[aria-hidden='true']")
            if school_el:
                entry["school"] = (await school_el.inner_text()).strip()

            degree_el = await item.query_selector("span.t-14.t-normal span[aria-hidden='true']")
            if degree_el:
                entry["degree"] = (await degree_el.inner_text()).strip()

            if entry.get("school"):
                entries.append(entry)
        except Exception:
            continue

    return entries


def _extract_portfolio_from_experience(experience: list[dict]) -> list[str]:
    """Extract portfolio company names from board/advisor experience titles.

    Looks for patterns like 'Board Member at CompanyX', 'Advisor to CompanyY',
    'Venture Partner at FundZ' to identify portfolio involvement.
    """
    companies = []

    for entry in experience:
        title = (entry.get("title") or "").lower()
        company = entry.get("company", "")

        for pattern in _BOARD_TITLE_PATTERNS:
            if re.search(pattern, title, re.IGNORECASE) and company:
                companies.append(company)
                break

    return companies


def _parse_investment_focus(about: str, headline: str) -> str:
    """Extract investment focus areas from about and headline text.

    Identifies funding stage mentions (Pre-Seed, Seed, Series A) and
    industry keywords (SaaS, B2B, Fintech, etc.).
    """
    text = f"{about} {headline}".lower()

    focus_areas = []

    if any(s in text for s in ["pre-seed", "preseed"]):
        focus_areas.append("Pre-Seed")
    if "seed" in text and "pre-seed" not in text:
        focus_areas.append("Seed")
    if "series a" in text:
        focus_areas.append("Series A")

    industry_keywords = {
        "saas": "SaaS", "b2b": "B2B", "fintech": "Fintech",
        "healthtech": "HealthTech", "devtools": "DevTools",
        "cybersecurity": "Cybersecurity", "ai": "AI/ML",
        "enterprise": "Enterprise",
    }
    for kw, label in industry_keywords.items():
        if kw in text:
            focus_areas.append(label)

    return ", ".join(focus_areas) if focus_areas else ""
