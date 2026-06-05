"""Start-Up Nation Central (SNC) Finder scraper.

Scrapes investor/fund listings from finder.startupnationcentral.org.
Extracts investor names, organizations, types, and focus areas.
Also feeds VC firm auto-expansion (adds firms to the vc_firms table).
"""

from rich.console import Console

from discovery.base import BaseScraper
from discovery.vc_firms import add_firm_from_discovery

_console = Console()

# SNC search URLs for investor discovery
SNC_SEARCH_URLS = [
    "https://finder.startupnationcentral.org/investors",
    "https://finder.startupnationcentral.org/investors?type=vc",
    "https://finder.startupnationcentral.org/investors?type=angel",
    "https://finder.startupnationcentral.org/investors?type=accelerator",
    "https://finder.startupnationcentral.org/investors?type=corporate",
]


class SNCFinder(BaseScraper):
    """Scrape Start-Up Nation Central for Israeli investor/fund listings."""

    source_name = "snc"

    async def discover(self) -> list[dict]:
        """Scrape SNC investor listings."""
        _console.print("[cyan]Scraping Start-Up Nation Central...[/cyan]")

        all_records = []

        for url in SNC_SEARCH_URLS:
            _console.print(f"  [dim]Fetching {url}...[/dim]")
            # SNC uses JS rendering, try httpx first, fall back to Playwright
            html = await self._fetch_page(url)

            if not html or self._is_captcha(html) or len(html) < 1000:
                html = await self._fetch_page(url, use_playwright=True)

            if not html or self._is_captcha(html):
                _console.print(f"  [yellow]Could not fetch {url}[/yellow]")
                await self._delay()
                continue

            text = self._extract_text(html)
            records = self._extract_investors(text, url)
            all_records.extend(records)

            # Also extract firm names for auto-expansion
            self._extract_firms(text)

            await self._delay()

        total, new = self._save_discovered(all_records)
        _console.print(f"[green]SNC complete: {new} new investors from {total} found[/green]")
        return all_records

    def _extract_investors(self, text: str, source_url: str) -> list[dict]:
        """Extract investor names and details from SNC page text using LLM."""
        if not text or len(text) < 100:
            return []

        prompt = (
            "Extract all investors and investment professionals from this Start-Up Nation Central page. "
            "Return a JSON array of objects with these fields:\n"
            '- "name": full name of the investor or fund manager (string)\n'
            '- "organization": firm/fund name (string)\n'
            '- "title": role or title (string)\n'
            '- "bio": brief description or focus areas (string, max 200 chars)\n\n'
            "Include VCs, angels, fund managers, and accelerator leaders.\n"
            "If no individual investors are found, return an empty array: []"
        )

        records = self._extract_with_llm(text, prompt)

        # Add source URL to all records
        for rec in records:
            rec["source_url"] = source_url

        return records

    def _extract_firms(self, text: str) -> None:
        """Extract and add firm names to the vc_firms table."""
        prompt = (
            "Extract all investment firm/fund names from this text. "
            "Return a JSON array of objects with these fields:\n"
            '- "name": firm name (string)\n'
            '- "type": one of "vc", "angel_group", "accelerator", "corporate_vc", "family_office" (string)\n'
            '- "focus": investment focus areas (string)\n\n'
            "Only include Israeli investment firms, VCs, angel groups, and accelerators.\n"
            "If no firms are found, return an empty array: []"
        )

        firms = self._extract_with_llm(text, prompt)
        for firm in firms:
            name = (firm.get("name") or "").strip()
            if name and len(name) >= 3:
                add_firm_from_discovery(
                    name=name,
                    firm_type=firm.get("type", "vc"),
                    focus=firm.get("focus", ""),
                    source="snc",
                )
