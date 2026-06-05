"""VC firm team page scraper with LLM-based extraction.

For each firm in the vc_firms table, fetches their website's team page
and uses an LLM to extract investment professionals (partners, principals,
associates, VPs). Saves results to discovered_investors.

Expected yield: 500-1,000 investors from team pages alone.
"""

import re
from datetime import datetime
from urllib.parse import urljoin, urlparse

from rich.console import Console

from core.database import get_all_vc_firms, update_vc_firm
from discovery.base import BaseScraper

_console = Console()


class VCTeamPageScraper(BaseScraper):
    """Scrape VC firm websites for team/people pages and extract investors."""

    source_name = "vc_team_page"

    async def discover(self) -> list[dict]:
        """Scrape team pages for all VC firms with websites."""
        firms = get_all_vc_firms()
        if not firms:
            _console.print("[yellow]No VC firms in database. Seed the list first.[/yellow]")
            return []

        # Filter to firms with websites that haven't been scraped recently
        to_scrape = [
            f for f in firms
            if f.get("website") and not f.get("last_scraped")
        ]

        if not to_scrape:
            # If all have been scraped, re-scrape all with websites
            to_scrape = [f for f in firms if f.get("website")]

        _console.print(f"[cyan]Scraping team pages for {len(to_scrape)} firms...[/cyan]")

        all_records = []
        for i, firm in enumerate(to_scrape):
            _console.print(f"  [{i+1}/{len(to_scrape)}] {firm['name']}...")

            records = await self._scrape_firm(firm)
            if records:
                all_records.extend(records)
                _console.print(f"    Found {len(records)} team members")

            # Mark as scraped
            update_vc_firm(firm["id"], last_scraped=datetime.now().isoformat())

            await self._delay()

        total, new = self._save_discovered(all_records)
        return all_records

    async def _scrape_firm(self, firm: dict) -> list[dict]:
        """Scrape a single firm's team page and extract investors."""
        website = firm.get("website", "").rstrip("/")
        if not website:
            return []

        # If team_page_url is already known, use it directly
        team_url = firm.get("team_page_url")
        if team_url:
            return await self._extract_team_from_url(team_url, firm)

        # Step 1: Fetch homepage and look for real team page links
        html = await self._fetch_page(website)
        if html and not self._is_captcha(html):
            # Check if homepage itself is a team page
            if self._looks_like_team_page(html):
                update_vc_firm(firm["id"], team_page_url=website)
                return await self._extract_team_from_html(html, website, firm)

            # Look for actual team/people links in the navigation
            team_url = self._find_team_link(html, website)
            if team_url:
                team_html = await self._fetch_page(team_url)
                if team_html and not self._is_captcha(team_html) and self._looks_like_team_page(team_html):
                    update_vc_firm(firm["id"], team_page_url=team_url)
                    return await self._extract_team_from_html(team_html, team_url, firm)

        # Step 2: Fallback — try common team page URL patterns
        for pattern in ["/team", "/team/", "/people", "/our-team", "/about-us",
                        "/about", "/partners", "/investment-team", "/who-we-are",
                        "/about/team", "/about/people"]:
            url = f"{website}{pattern}"
            fallback_html = await self._fetch_page(url)
            if fallback_html and not self._is_captcha(fallback_html) and self._looks_like_team_page(fallback_html):
                update_vc_firm(firm["id"], team_page_url=url)
                return await self._extract_team_from_html(fallback_html, url, firm)

        # Step 3: Last resort — try Playwright for JS-heavy sites
        html = await self._fetch_page(website, use_playwright=True)
        if html and not self._is_captcha(html):
            team_url = self._find_team_link(html, website)
            if team_url:
                team_html = await self._fetch_page(team_url, use_playwright=True)
                if team_html and not self._is_captcha(team_html) and self._looks_like_team_page(team_html):
                    update_vc_firm(firm["id"], team_page_url=team_url)
                    return await self._extract_team_from_html(team_html, team_url, firm)

        return []

    async def _extract_team_from_url(self, url: str, firm: dict) -> list[dict]:
        """Fetch and extract team members from a specific URL."""
        html = await self._fetch_page(url)
        if not html or self._is_captcha(html):
            return []
        return await self._extract_team_from_html(html, url, firm)

    async def _extract_team_from_html(self, html: str, url: str, firm: dict) -> list[dict]:
        """Extract team members from HTML using LLM."""
        text = self._extract_text(html)
        if not text or len(text) < 100:
            return []

        prompt = (
            "Extract all investment team members from this VC/investment firm's team page. "
            "Return a JSON array of objects with these fields:\n"
            '- "name": full name (string)\n'
            '- "title": job title (string)\n'
            '- "bio": brief bio or description (string, max 200 chars)\n'
            '- "linkedin_url": LinkedIn URL if present (string or null)\n'
            '- "email": email address if present on the page (string or null)\n\n'
            "Only include investment professionals: partners, managing directors, principals, "
            "associates, VPs, analysts, venture partners, and anyone with 'partner' in their title.\n"
            "Exclude admin, operations, marketing, legal, accounting staff unless they have "
            "'partner' or 'director' in their title.\n"
            "If no team members are found, return an empty array: []"
        )

        records = self._extract_with_llm(text, prompt)

        # Enrich with firm info
        result = []
        for rec in records:
            name = (rec.get("name") or "").strip()
            if not name or len(name) < 3:
                continue
            result.append({
                "name": name,
                "organization": firm["name"],
                "title": (rec.get("title") or "").strip(),
                "bio": (rec.get("bio") or "").strip()[:500],
                "source_url": url,
                "linkedin_url": self._clean_linkedin_url(rec.get("linkedin_url") or ""),
                "email": (rec.get("email") or "").strip(),
            })

        return result

    def _looks_like_team_page(self, html: str) -> bool:
        """Heuristic check if an HTML page contains a team listing."""
        lower = html.lower()
        # Must have team-related content
        team_signals = [
            "team", "people", "partners", "our team", "leadership",
            "who we are", "investment team", "our people", "the team",
            "managing partner", "general partner", "venture partner",
        ]
        has_team_signal = any(s in lower for s in team_signals)
        if not has_team_signal:
            return False
        # Must have multiple person indicators (headings, name classes, images, or LinkedIn links)
        name_count = (
            lower.count("</h") +
            lower.count("class=\"name") +
            lower.count("class='name") +
            lower.count("linkedin.com/in/") +
            lower.count("class=\"team") +
            lower.count("class='team")
        )
        return name_count >= 2

    def _find_team_link(self, html: str, base_url: str) -> str:
        """Find a team/people page link in the homepage HTML."""
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(html, "html.parser")
        base_netloc = urlparse(base_url).netloc

        # Prioritized keyword groups: team-specific first, then generic
        _team_keywords = ["team", "people", "partners", "leadership", "who we are", "who-we-are", "our-team", "our team"]
        _about_keywords = ["about"]

        # First pass: look for strong team-specific links
        for link in soup.find_all("a", href=True):
            href = link.get("href", "").lower()
            text = link.get_text(strip=True).lower()
            if any(kw in href or kw in text for kw in _team_keywords):
                full_url = urljoin(base_url, link["href"])
                if urlparse(full_url).netloc == base_netloc:
                    return full_url

        # Second pass: fall back to "about" links (may contain team info)
        for link in soup.find_all("a", href=True):
            href = link.get("href", "").lower()
            text = link.get_text(strip=True).lower()
            if any(kw in href or kw in text for kw in _about_keywords):
                full_url = urljoin(base_url, link["href"])
                if urlparse(full_url).netloc == base_netloc:
                    return full_url

        return ""

    def _clean_linkedin_url(self, url: str) -> str:
        """Normalize a LinkedIn URL if present."""
        if not url:
            return ""
        match = re.search(r"https?://[a-z]{2,3}\.linkedin\.com/in/([^/?#&\s]+)", url)
        if match:
            return f"https://www.linkedin.com/in/{match.group(1)}"
        return ""
