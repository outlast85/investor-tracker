"""Hebrew news mining for Israeli investor discovery.

Searches Hebrew-language press (Calcalist, Globes, TheMarker) for articles
about Israeli startup funding rounds. Extracts investor names in both Hebrew
and English transliteration using LLM.
"""

from rich.console import Console

from discovery.base import BaseScraper

_console = Console()

# Search queries for Hebrew news investor extraction
NEWS_HE_QUERIES = [
    'site:calcalist.co.il גיוס הון משקיע',
    'site:globes.co.il קרן הון סיכון ישראל',
    'site:themarker.com השקעה סטארטאפ',
    '"גייס" "מיליון" "דולר" "קרן"',
    '"גיוס הון" "משקיע" "ישראלי" 2026',
    'site:calcalist.co.il "סיבוב גיוס" "הובילה"',
    'site:globes.co.il "משקיע אנג\'ל" ישראל',
    '"הון סיכון" "ישראל" "שותף" קרן',
    'site:geektime.co.il גיוס משקיע',
    '"קרן הון סיכון" "ישראלית" "שותף מנהל"',
    'site:themarker.com "משקיע" "סטארטאפ" "גיוס"',
    '"אנג\'ל" "משקיע" "תל אביב" "סטארטאפ"',
    # Domain-specific Hebrew queries
    '"וידאו AI" OR "בינה מלאכותית" משקיע ישראל',
    '"אדטק" OR "מרקטינג טק" גיוס הון',
    '"אוטומציה שיווקית" משקיע סטארטאפ',
]


class HebrewNewsMiner(BaseScraper):
    """Discover Israeli investors by mining Hebrew-language news."""

    source_name = "news_he"

    async def discover(self) -> list[dict]:
        """Search Hebrew news for mentions of Israeli investors."""
        _console.print("[cyan]Mining Hebrew news for investors...[/cyan]")

        all_records = []

        for query in NEWS_HE_QUERIES:
            _console.print(f"  [dim]{query}[/dim]")
            records = await self._search_and_mine(query)
            all_records.extend(records)
            await self._delay(min_s=3, max_s=8)

        total, new = self._save_discovered(all_records)
        _console.print(f"[green]Hebrew news mining complete: {new} new from {total} found[/green]")
        return all_records

    async def _search_and_mine(self, query: str) -> list[dict]:
        """Search for Hebrew articles and extract investor mentions."""
        html = await self._search_duckduckgo(query)

        if not html:
            return []

        # Extract article URLs
        article_urls = self._extract_ddg_article_urls(html)

        if not article_urls:
            text = self._extract_text(html)
            return self._extract_investors_from_text(text)

        # Fetch top articles and extract
        all_investors = []
        for url in article_urls[:3]:
            article_html = await self._fetch_page(url)
            if article_html and not self._is_captcha(article_html):
                text = self._extract_text(article_html)
                investors = self._extract_investors_from_text(text, source_url=url)
                all_investors.extend(investors)
            await self._delay(min_s=1, max_s=3)

        return all_investors

    def _extract_investors_from_text(self, text: str, source_url: str = "") -> list[dict]:
        """Use LLM to extract investor names from Hebrew article text."""
        if not text or len(text) < 100:
            return []

        prompt = (
            "Extract all investor and VC names mentioned in this Hebrew article about Israeli startups. "
            "Return a JSON array of objects with these fields:\n"
            '- "name": full name in English (transliterate from Hebrew if needed) (string)\n'
            '- "name_hebrew": full name in Hebrew if present (string or null)\n'
            '- "organization": their firm/fund name in English (string)\n'
            '- "title": role or title if mentioned (string)\n'
            '- "bio": brief context of the investment in English (string, max 200 chars)\n\n'
            "Only include actual investors (people), not the startups or their founders.\n"
            "Always provide the English transliteration of Hebrew names.\n"
            "If no investors are found, return an empty array: []"
        )

        records = self._extract_with_llm(text, prompt)
        for rec in records:
            rec["source_url"] = source_url
        return records
