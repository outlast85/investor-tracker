"""Conference and event speaker list scraper.

Searches for Israeli tech conference speaker lists and extracts investors
who appeared as speakers or panelists. Targets events like OurCrowd Summit,
DLD Tel Aviv, GoForIsrael, Startup Grind TLV, etc.
"""

from rich.console import Console

from discovery.base import BaseScraper

_console = Console()

# Search queries for event speaker lists
EVENT_QUERIES = [
    'OurCrowd summit speaker investor 2026',
    'DLD Tel Aviv speaker investor',
    'GoForIsrael speaker investor VC',
    '"Startup Grind" "Tel Aviv" speaker investor',
    '"Calcalist" conference speaker investor Israel',
    '"Geektime" conference speaker investor',
    '"Israel" "tech conference" speaker investor VC 2026',
    '"Mind the Bridge" Israel speaker investor',
    '"TechCrunch Disrupt" Israel investor speaker',
    '"Web Summit" Israel investor speaker',
    '"Collision" Israel investor speaker',
    'Israeli tech event "keynote" investor VC 2026',
    '"Israel Innovation Summit" speaker',
]


class EventSpeakerScraper(BaseScraper):
    """Discover investors from conference and event speaker lists."""

    source_name = "events"

    async def discover(self) -> list[dict]:
        """Search for event speaker lists and extract investor speakers."""
        _console.print("[cyan]Searching event speaker lists...[/cyan]")

        all_records = []

        for query in EVENT_QUERIES:
            _console.print(f"  [dim]{query}[/dim]")
            records = await self._search_and_extract(query)
            all_records.extend(records)
            await self._delay(min_s=3, max_s=7)

        total, new = self._save_discovered(all_records)
        _console.print(f"[green]Event scraping complete: {new} new from {total} found[/green]")
        return all_records

    async def _search_and_extract(self, query: str) -> list[dict]:
        """Search for event pages and extract investor speakers."""
        html = await self._search_duckduckgo(query)

        if not html:
            return []

        # Try to find and fetch actual event pages
        article_urls = self._extract_ddg_article_urls(html)

        all_investors = []

        if article_urls:
            for url in article_urls[:3]:
                page_html = await self._fetch_page(url)
                if page_html and not self._is_captcha(page_html):
                    text = self._extract_text(page_html)
                    investors = self._extract_speakers(text, source_url=url)
                    all_investors.extend(investors)
                await self._delay(min_s=1, max_s=3)
        else:
            # Extract from search results directly
            text = self._extract_text(html)
            all_investors = self._extract_speakers(text)

        return all_investors

    def _extract_speakers(self, text: str, source_url: str = "") -> list[dict]:
        """Use LLM to extract investor speakers from event page text."""
        if not text or len(text) < 100:
            return []

        prompt = (
            "Extract all investors, VCs, and fund managers mentioned as speakers, "
            "panelists, or judges at this event. Return a JSON array of objects:\n"
            '- "name": full name (string)\n'
            '- "organization": their firm/fund (string)\n'
            '- "title": role or title (string)\n'
            '- "bio": brief description or event context (string, max 200 chars)\n\n'
            "Only include people who are investors, VCs, angels, or fund managers.\n"
            "Exclude startup founders, journalists, and non-investor speakers.\n"
            "If no investors are found, return an empty array: []"
        )

        records = self._extract_with_llm(text, prompt)
        for rec in records:
            rec["source_url"] = source_url
        return records
