"""AngelList/Wellfound Israeli investor discovery.

Searches Wellfound (formerly AngelList) filtered by Israel location
to discover angel investors and early-stage VCs. Extracts investor
profiles from search results.
"""

from rich.console import Console

from discovery.base import BaseScraper

_console = Console()

# Search queries for Wellfound/AngelList Israel
ANGELLIST_QUERIES = [
    'site:wellfound.com "investor" "Israel"',
    'site:wellfound.com "angel" "Tel Aviv"',
    'site:wellfound.com/u "Israel" investor',
    'site:angel.co "investor" "Israel" "Tel Aviv"',
    'site:wellfound.com "venture partner" "Israel"',
    'site:wellfound.com "fund manager" "Israel"',
]


class AngelListScraper(BaseScraper):
    """Discover Israeli investors via AngelList/Wellfound."""

    source_name = "angellist"

    async def discover(self) -> list[dict]:
        """Search for Wellfound investor profiles via DuckDuckGo."""
        _console.print("[cyan]Searching AngelList/Wellfound...[/cyan]")

        all_records = []

        for query in ANGELLIST_QUERIES:
            _console.print(f"  [dim]{query}[/dim]")
            records = await self._search_and_extract(query)
            all_records.extend(records)
            await self._delay(min_s=3, max_s=7)

        total, new = self._save_discovered(all_records)
        _console.print(f"[green]AngelList complete: {new} new from {total} found[/green]")
        return all_records

    async def _search_and_extract(self, query: str) -> list[dict]:
        """Run a search query and extract investors from results."""
        html = await self._search_duckduckgo(query)

        if not html:
            return []

        text = self._extract_text(html)

        prompt = (
            "Extract all investor names from these AngelList/Wellfound search results. "
            "Return a JSON array of objects with these fields:\n"
            '- "name": full name of the investor (string)\n'
            '- "organization": firm/fund name if shown (string)\n'
            '- "title": role or title if shown (string)\n'
            '- "bio": brief description or interests (string, max 200 chars)\n\n'
            "Only include people who are investors, angels, or fund managers.\n"
            "If no investors are found, return an empty array: []"
        )

        return self._extract_with_llm(text, prompt)
