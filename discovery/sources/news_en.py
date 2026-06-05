"""English news mining for Israeli investor discovery.

Searches Google/DuckDuckGo for English news articles about Israeli startup
funding rounds, then extracts investor names from the articles using LLM.
Sources include TechCrunch, Geektime, Calcalistech, and general tech press.
"""

from rich.console import Console

from discovery.base import BaseScraper

_console = Console()

# Search queries for English news investor extraction
NEWS_EN_QUERIES = [
    '"Israeli startup" "raises" "million" investor',
    '"Israel" "funding round" "led by"',
    '"Tel Aviv" VC investor fund 2026',
    '"Israel" "seed round" "million" investor 2026',
    '"Israel" startup "series A" investor 2026',
    'site:techcrunch.com Israel startup funding',
    'site:calcalistech.com investor funding',
    'site:geektime.co.il investor funding english',
    'site:nocamels.com Israeli investor VC',
    'site:globes.co.il/en investor funding Israel',
    '"Israeli VC" investment announcement 2026',
    '"Israel" "pre-seed" investor 2026',
    '"Tel Aviv" "angel investor" startup',
    'Israeli startup "backed by" investor',
    # Niche domain queries
    '"AI video" OR "generative video" investor Israel funding',
    '"AdTech" OR "MarTech" startup Israel investor',
    '"creator economy" startup Israel investor',
    '"AI marketing" startup funding Israel',
]


class EnglishNewsMiner(BaseScraper):
    """Discover Israeli investors by mining English-language tech news."""

    source_name = "news_en"

    async def discover(self) -> list[dict]:
        """Search English news for mentions of Israeli investors."""
        _console.print("[cyan]Mining English news for investors...[/cyan]")

        all_records = []

        for query in NEWS_EN_QUERIES:
            _console.print(f"  [dim]{query}[/dim]")
            records = await self._search_and_mine(query)
            all_records.extend(records)
            await self._delay(min_s=3, max_s=8)

        total, new = self._save_discovered(all_records)
        _console.print(f"[green]English news mining complete: {new} new from {total} found[/green]")
        return all_records

    async def _search_and_mine(self, query: str) -> list[dict]:
        """Search for articles and extract investor mentions."""
        # Step 1: Search DuckDuckGo with proper scrolling
        html = await self._search_duckduckgo(query)

        if not html:
            return []

        # Step 2: Extract article URLs from search results
        article_urls = self._extract_ddg_article_urls(html)

        if not article_urls:
            # Fallback: extract from search results text directly
            text = self._extract_text(html)
            return self._extract_investors_from_text(text)

        # Step 3: Fetch top articles and extract investors
        all_investors = []
        for url in article_urls[:3]:  # Top 3 articles per query
            article_html = await self._fetch_page(url)
            if article_html and not self._is_captcha(article_html):
                text = self._extract_text(article_html)
                investors = self._extract_investors_from_text(text, source_url=url)
                all_investors.extend(investors)
            await self._delay(min_s=1, max_s=3)

        return all_investors

    def _extract_investors_from_text(self, text: str, source_url: str = "") -> list[dict]:
        """Use LLM to extract investor names from article text."""
        if not text or len(text) < 100:
            return []

        prompt = (
            "Extract all investor and VC names mentioned in this article. "
            "Focus on people who invested in or led funding rounds for Israeli startups. "
            "Return a JSON array of objects with these fields:\n"
            '- "name": full name of the investor (string)\n'
            '- "organization": their firm/fund name (string)\n'
            '- "title": role or title if mentioned (string)\n'
            '- "bio": brief context of the investment (string, max 200 chars)\n\n'
            "Only include actual investors (people), not the startups or their founders.\n"
            "If no investors are found, return an empty array: []"
        )

        records = self._extract_with_llm(text, prompt)
        for rec in records:
            rec["source_url"] = source_url
        return records
