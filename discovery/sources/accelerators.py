"""Israeli accelerator/incubator mentor and investor page scraper.

Scrapes mentor, judge, and investor listing pages from Israeli accelerators
and incubators. Extracts names and details of people involved as mentors
or investors in these programs.
"""

from rich.console import Console

from discovery.base import BaseScraper

_console = Console()

# Hardcoded Israeli accelerator pages with mentor/investor listings
ACCELERATOR_PAGES = [
    ("8200 EISP", "https://www.8200eisp.com/mentors"),
    ("8200 EISP", "https://www.8200eisp.com/investors"),
    ("Techstars TLV", "https://www.techstars.com/mentors?program=tel-aviv"),
    ("MassChallenge Israel", "https://masschallenge.org/programs/israel/mentors"),
    ("SOSA", "https://www.sosa.co/people"),
    ("The Junction", "https://www.junction.co.il/mentors"),
    ("TAU Ventures", "https://www.tauventures.com/team"),
    ("Yazamut 360", "https://www.yazamut360.com/mentors"),
]

# Search queries for finding more accelerator mentor pages
ACCELERATOR_SEARCH_QUERIES = [
    '"Israel" accelerator mentors investors list',
    '"Tel Aviv" startup accelerator "our mentors"',
    '"Israel" incubator "advisory board" investor',
    'site:8200eisp.com mentor investor',
    '"startup program" Israel "mentors" list 2026',
]


class AcceleratorScraper(BaseScraper):
    """Discover investors from Israeli accelerator and incubator programs."""

    source_name = "accelerators"

    async def discover(self) -> list[dict]:
        """Scrape accelerator mentor/investor pages."""
        _console.print("[cyan]Scraping accelerator mentor pages...[/cyan]")

        all_records = []

        # Direct page scraping
        for name, url in ACCELERATOR_PAGES:
            _console.print(f"  [dim]{name}: {url}[/dim]")
            records = await self._scrape_page(name, url)
            all_records.extend(records)
            await self._delay()

        # Search-based discovery
        for query in ACCELERATOR_SEARCH_QUERIES:
            _console.print(f"  [dim]Search: {query}[/dim]")
            records = await self._search_and_extract(query)
            all_records.extend(records)
            await self._delay(min_s=3, max_s=7)

        total, new = self._save_discovered(all_records)
        _console.print(f"[green]Accelerator scraping complete: {new} new from {total} found[/green]")
        return all_records

    async def _scrape_page(self, program_name: str, url: str) -> list[dict]:
        """Scrape a single accelerator page for mentors/investors."""
        html = await self._fetch_page(url)

        if not html or self._is_captcha(html) or len(html) < 500:
            html = await self._fetch_page(url, use_playwright=True)

        if not html or self._is_captcha(html):
            return []

        text = self._extract_text(html)
        if not text or len(text) < 100:
            return []

        prompt = (
            f"Extract all mentors, investors, and advisors from this {program_name} page. "
            "Return a JSON array of objects with these fields:\n"
            '- "name": full name (string)\n'
            '- "organization": their company or fund (string)\n'
            '- "title": role or title (string)\n'
            '- "bio": brief description (string, max 200 chars)\n\n'
            "Include people listed as mentors, investors, advisors, or judges.\n"
            "Focus on those who appear to be active investors or from VC/investment firms.\n"
            "If no relevant people are found, return an empty array: []"
        )

        records = self._extract_with_llm(text, prompt)
        for rec in records:
            rec["source_url"] = url
        return records

    async def _search_and_extract(self, query: str) -> list[dict]:
        """Search for accelerator pages and extract investor mentions."""
        html = await self._search_duckduckgo(query)

        if not html:
            return []

        text = self._extract_text(html)

        prompt = (
            "Extract all investor, mentor, and advisor names from these search results "
            "about Israeli accelerator programs. Return a JSON array of objects:\n"
            '- "name": full name (string)\n'
            '- "organization": their company or fund (string)\n'
            '- "title": role or title (string)\n'
            '- "bio": brief context (string, max 200 chars)\n\n'
            "Only include people who appear to be investors or from investment firms.\n"
            "If no investors are found, return an empty array: []"
        )

        return self._extract_with_llm(text, prompt)
