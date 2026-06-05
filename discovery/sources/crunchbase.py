"""Crunchbase investor discovery via Google site: search.

Searches Google/DuckDuckGo for Crunchbase person/organization pages
related to Israeli investors. Extracts investor names, organizations,
and investment activity from search results and page snippets.

Rate limited: low volume (Crunchbase is aggressive on anti-scraping).
"""

from rich.console import Console

from discovery.base import BaseScraper

_console = Console()

# Search queries for Crunchbase investor discovery
CRUNCHBASE_QUERIES = [
    'site:crunchbase.com/person "investor" "Israel"',
    'site:crunchbase.com/person "venture" "Israel"',
    'site:crunchbase.com/person "angel" "Israel" "Tel Aviv"',
    'site:crunchbase.com/organization "venture capital" "Israel"',
    'site:crunchbase.com/organization "fund" "Israel" "Tel Aviv"',
    'site:crunchbase.com/person "partner" "Israel" "venture"',
    'site:crunchbase.com/person "managing director" "Israel" fund',
]


class CrunchbaseScraper(BaseScraper):
    """Discover Israeli investors via Crunchbase public data through search engines."""

    source_name = "crunchbase"

    async def discover(self) -> list[dict]:
        """Search for Crunchbase investor profiles via DuckDuckGo."""
        _console.print("[cyan]Searching Crunchbase via DuckDuckGo...[/cyan]")

        all_records = []

        for query in CRUNCHBASE_QUERIES:
            _console.print(f"  [dim]{query}[/dim]")
            records = await self._search_and_extract(query)
            all_records.extend(records)
            await self._delay(min_s=3, max_s=7)

        total, new = self._save_discovered(all_records)
        _console.print(f"[green]Crunchbase complete: {new} new from {total} found[/green]")
        return all_records

    async def _search_and_extract(self, query: str) -> list[dict]:
        """Run a search query and extract investors from results."""
        html = await self._search_duckduckgo(query)

        if not html:
            return []

        text = self._extract_text(html)

        prompt = (
            "Extract all investor/VC names from these Crunchbase search results. "
            "Return a JSON array of objects with these fields:\n"
            '- "name": full name of the investor (string)\n'
            '- "organization": firm/fund name (string)\n'
            '- "title": role or title if shown (string)\n'
            '- "bio": brief description from snippet (string, max 200 chars)\n\n'
            "Only include people who are investors, VCs, or fund managers.\n"
            "If no investors are found, return an empty array: []"
        )

        return self._extract_with_llm(text, prompt)
