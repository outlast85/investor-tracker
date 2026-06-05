"""Curated list scraper: blog posts and articles listing Israeli investors.

Searches for blog posts, articles, and curated lists of Israeli VCs,
angel investors, and investment firms. These "Top Israeli VCs" type articles
are a rich source of investor names.
"""

from rich.console import Console

from discovery.base import BaseScraper

_console = Console()

# Search queries for curated investor lists
CURATED_LIST_QUERIES = [
    '"best Israeli VCs" list',
    '"top Israeli investors" list',
    '"Israeli venture capital firms" list',
    '"top VC firms in Israel" 2026',
    '"Israeli angel investors" list',
    '"Israel" "VC landscape" investors',
    '"Israeli startup ecosystem" "top investors"',
    '"Tel Aviv" "best VCs" list',
    '"Israel VC" "who to know" investors',
    '"Israeli investors to watch" 2026',
    '"pre-seed" "investors" "Israel" list',
    '"seed stage" "Israeli VC" firms list',
    'blog "Israeli VCs" "you should know"',
    '"Israel" "most active investors" startup',
    # Niche list queries
    '"AdTech investors Israel" list',
    '"AI marketing investors" list',
    '"Israeli video tech investors" list',
]


class CuratedListScraper(BaseScraper):
    """Discover investors from curated blog posts and "Top Israeli VCs" articles."""

    source_name = "curated_lists"

    async def discover(self) -> list[dict]:
        """Search for curated investor lists and extract names."""
        _console.print("[cyan]Searching curated investor lists...[/cyan]")

        all_records = []

        for query in CURATED_LIST_QUERIES:
            _console.print(f"  [dim]{query}[/dim]")
            records = await self._search_and_extract(query)
            all_records.extend(records)
            await self._delay(min_s=3, max_s=7)

        total, new = self._save_discovered(all_records)
        _console.print(f"[green]Curated list scraping complete: {new} new from {total} found[/green]")
        return all_records

    async def _search_and_extract(self, query: str) -> list[dict]:
        """Search for curated list articles and extract investor names."""
        html = await self._search_duckduckgo(query)

        if not html:
            return []

        # Find article URLs
        article_urls = self._extract_ddg_article_urls(html)

        all_investors = []

        if article_urls:
            for url in article_urls[:3]:
                page_html = await self._fetch_page(url)
                if page_html and not self._is_captcha(page_html):
                    text = self._extract_text(page_html)
                    investors = self._extract_investors(text, source_url=url)
                    all_investors.extend(investors)
                await self._delay(min_s=1, max_s=3)
        else:
            text = self._extract_text(html)
            all_investors = self._extract_investors(text)

        return all_investors

    def _extract_investors(self, text: str, source_url: str = "") -> list[dict]:
        """Use LLM to extract investor names from curated list articles."""
        if not text or len(text) < 100:
            return []

        prompt = (
            "Extract all investors, VCs, and fund managers mentioned in this article "
            "about Israeli investors or VC firms. Return a JSON array of objects:\n"
            '- "name": full name of the investor (string)\n'
            '- "organization": their firm/fund name (string)\n'
            '- "title": role or title (string)\n'
            '- "bio": investment focus or description (string, max 200 chars)\n\n'
            "Include all named investors: VC partners, angels, fund managers.\n"
            "Also include firm names and key people from each firm.\n"
            "If no investors are found, return an empty array: []"
        )

        records = self._extract_with_llm(text, prompt)
        for rec in records:
            rec["source_url"] = source_url
        return records
