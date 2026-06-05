"""Base scraper class with shared HTTP, rate limiting, logging, and LLM extraction.

All discovery source scrapers inherit from BaseScraper to get common
functionality: page fetching (httpx for simple pages, Playwright for JS-heavy),
rate limiting, CAPTCHA detection, retry logic, and LLM-based data extraction.
"""

import asyncio
import json
import random
import re
import sqlite3
from abc import ABC, abstractmethod

import httpx
from bs4 import BeautifulSoup
from rich.console import Console

from core.config import load_config
from core.database import get_connection
from intelligence.llm import get_llm

_console = Console()

# Titles that clearly indicate someone is NOT an investor
_NON_INVESTOR_TITLES = [
    "software engineer", "software developer", "frontend", "backend",
    "full stack", "fullstack", "devops", "sre", "data engineer",
    "machine learning engineer", "ml engineer", "qa engineer",
    "product designer", "ux designer", "ui designer", "graphic designer",
    "marketing manager", "marketing director", "head of marketing",
    "content manager", "social media", "community manager",
    "hr manager", "human resources", "talent acquisition", "recruiter",
    "office manager", "executive assistant", "administrative",
    "accountant", "bookkeeper", "controller", "payroll",
    "sales representative", "account executive", "sdr", "bdr",
    "customer success", "support engineer", "customer support",
    "legal counsel", "compliance officer", "paralegal",
    "project manager", "scrum master", "program manager",
    "data analyst", "business analyst",
]

# Titles/keywords that indicate someone IS an investor
_INVESTOR_TITLE_SIGNALS = [
    "partner", "investor", "venture", "angel", "fund", "capital",
    "managing director", "principal", "investment", "portfolio",
    "vc", "lp", "general partner", "limited partner", "gp",
    "board member", "board director", "chairman",
    "mentor", "advisor", "venture partner", "entrepreneur in residence",
    "eir", "scout", "dealflow", "deal flow",
]


def _is_likely_investor(title: str, bio: str = "") -> bool:
    """Check if a person's title/bio suggests they're an investor.

    Returns True only if there's a positive investor signal or no info at all.
    Ambiguous profiles (no signal either way) are rejected — better to miss an
    edge case than pollute the DB with hundreds of non-investors.
    """
    text = f"{title} {bio}".lower()
    if not text.strip():
        return False  # No info at all — don't save blind entries

    # If any investor signal is present, keep them
    if any(signal in text for signal in _INVESTOR_TITLE_SIGNALS):
        return True

    # If a clear non-investor title matches, reject
    if any(t in text for t in _NON_INVESTOR_TITLES):
        return False

    # Ambiguous with no investor signal — reject to keep DB clean
    return False


class BaseScraper(ABC):
    """Common functionality for all discovery sources."""

    source_name: str = "unknown"

    # Shared browser instance across all scrapers (reused, not per-fetch)
    _shared_pw = None
    _shared_browser = None
    # Shared httpx client (reused across requests)
    _shared_http_client = None

    def __init__(self, config: dict | None = None):
        self.config = config or load_config()
        self._discovery_config = self.config.get("discovery", {})
        self._delays = self._discovery_config.get("delays", {})
        self._llm = None

    @abstractmethod
    async def discover(self) -> list[dict]:
        """Run discovery and return a list of discovered investor records.

        Each record should be a dict with keys:
            name (str, required)
            name_hebrew (str, optional)
            organization (str, optional)
            title (str, optional)
            bio (str, optional)
            source_url (str, optional)
            linkedin_url (str, optional)
        """
        ...

    async def _fetch_page(self, url: str, use_playwright: bool = False) -> str:
        """Fetch a page and return its text content.

        Uses httpx for simple pages, Playwright for JS-heavy pages.
        Includes rate limiting, timeout, and basic retry logic.
        """
        if use_playwright:
            return await self._fetch_with_playwright(url)
        return await self._fetch_with_httpx(url)

    @classmethod
    async def _get_http_client(cls) -> httpx.AsyncClient:
        """Get or create a shared httpx client (reused across all scrapers)."""
        if cls._shared_http_client is None or cls._shared_http_client.is_closed:
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9,he;q=0.8",
            }
            cls._shared_http_client = httpx.AsyncClient(
                follow_redirects=True, timeout=10.0, headers=headers
            )
        return cls._shared_http_client

    async def _fetch_with_httpx(self, url: str) -> str:
        """Fetch a page using httpx (lightweight, no JS rendering)."""
        client = await self._get_http_client()
        for attempt in range(3):
            try:
                resp = await client.get(url)
                resp.raise_for_status()
                return resp.text
            except httpx.HTTPStatusError as e:
                if e.response.status_code < 500:
                    # 4xx errors (404, 403, etc.) are permanent — no retry
                    return ""
                if attempt < 2:
                    wait = random.uniform(2, 5) * (attempt + 1)
                    _console.print(f"  [dim]Retry {attempt + 1} for {url}: {e}[/dim]")
                    await asyncio.sleep(wait)
                else:
                    _console.print(f"  [yellow]Failed to fetch {url}: {e}[/yellow]")
                    return ""
            except httpx.RequestError as e:
                # DNS/connection errors are permanent — no retry
                err_str = str(e)
                if "[Errno -2]" in err_str or "ConnectError" in type(e).__name__:
                    _console.print(f"  [dim]DNS/connection fail for {url}, skipping[/dim]")
                    return ""
                if attempt < 2:
                    wait = random.uniform(2, 5) * (attempt + 1)
                    _console.print(f"  [dim]Retry {attempt + 1} for {url}: {e}[/dim]")
                    await asyncio.sleep(wait)
                else:
                    _console.print(f"  [yellow]Failed to fetch {url}: {e}[/yellow]")
                    return ""

    @classmethod
    async def _get_shared_browser(cls):
        """Get or create a shared headless browser (reused across all scrapers)."""
        if cls._shared_browser is not None:
            try:
                _ = cls._shared_browser.contexts
                return cls._shared_browser
            except Exception:
                cls._shared_browser = None

        from playwright.async_api import async_playwright
        if cls._shared_pw is None:
            cls._shared_pw = await async_playwright().start()

        cls._shared_browser = await cls._shared_pw.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled"],
        )
        return cls._shared_browser

    async def _fetch_with_playwright(self, url: str) -> str:
        """Fetch a JS-heavy page using a shared Playwright browser."""
        try:
            browser = await self._get_shared_browser()
            page = await browser.new_page()
            try:
                await page.goto(url, wait_until="networkidle", timeout=30000)
                content = await page.content()
                return content
            finally:
                await page.close()
        except Exception as e:
            _console.print(f"  [yellow]Playwright fetch failed for {url}: {e}[/yellow]")
            return ""

    @classmethod
    async def cleanup(cls):
        """Clean up shared browser and httpx client resources."""
        if cls._shared_browser:
            try:
                await cls._shared_browser.close()
            except Exception:
                pass
            cls._shared_browser = None
        if cls._shared_pw:
            try:
                await cls._shared_pw.stop()
            except Exception:
                pass
            cls._shared_pw = None
        if cls._shared_http_client and not cls._shared_http_client.is_closed:
            try:
                await cls._shared_http_client.aclose()
            except Exception:
                pass
            cls._shared_http_client = None

    def _extract_text(self, html: str) -> str:
        """Extract readable text from HTML using BeautifulSoup."""
        if not html:
            return ""
        soup = BeautifulSoup(html, "html.parser")
        # Remove script and style elements
        for tag in soup(["script", "style", "nav", "footer", "header"]):
            tag.decompose()
        return soup.get_text(separator="\n", strip=True)

    def _get_llm(self):
        """Get or create a cached LLM provider instance."""
        if self._llm is None:
            self._llm = get_llm(self.config)
        return self._llm

    def _extract_with_llm(self, text: str, prompt: str, max_tokens: int = 2000) -> list[dict]:
        """Send text to LLM for structured extraction. Returns parsed JSON list."""
        if not text.strip():
            return []

        # Truncate to avoid token limits
        text = text[:8000]

        llm = self._get_llm()
        system = (
            "You are a data extraction assistant. Extract structured data from the provided text. "
            "Always respond with valid JSON only — no markdown, no explanation, no code fences. "
            "If no relevant data is found, return an empty JSON array: []"
        )
        try:
            raw = llm.generate(system, f"{prompt}\n\nText:\n{text}", max_tokens=max_tokens, temperature=0.1)
            # Strip markdown code fences if present
            raw = re.sub(r'^```(?:json)?\s*', '', raw.strip())
            raw = re.sub(r'\s*```$', '', raw.strip())
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return parsed
            if isinstance(parsed, dict):
                return [parsed]
            return []
        except (json.JSONDecodeError, Exception) as e:
            _console.print(f"  [yellow]LLM extraction error: {e}[/yellow]")
            return []

    def _save_discovered(self, records: list[dict]) -> tuple[int, int]:
        """Dedup and insert records into discovered_investors table.

        Returns (total_processed, newly_inserted).
        """
        if not records:
            return 0, 0

        conn = get_connection()
        total = len(records)
        new = 0

        skipped = 0
        for rec in records:
            name = (rec.get("name") or "").strip()
            if not name:
                continue

            title = (rec.get("title") or "").strip()
            bio = (rec.get("bio") or "").strip()

            if not _is_likely_investor(title, bio):
                skipped += 1
                continue

            org = (rec.get("organization") or "").strip()

            try:
                conn.execute(
                    """INSERT INTO discovered_investors
                       (name, name_hebrew, organization, title, bio, source, source_url, linkedin_url, email)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        name,
                        (rec.get("name_hebrew") or "").strip(),
                        org,
                        (rec.get("title") or "").strip(),
                        (rec.get("bio") or "").strip(),
                        self.source_name,
                        (rec.get("source_url") or "").strip(),
                        (rec.get("linkedin_url") or "").strip(),
                        (rec.get("email") or "").strip(),
                    ),
                )
                new += 1
            except sqlite3.IntegrityError:
                # UNIQUE constraint on (name, organization) — already exists
                pass
            except Exception as e:
                _console.print(f"  [yellow]Unexpected error saving {name}: {e}[/yellow]")

        conn.commit()
        conn.close()

        if skipped:
            _console.print(
                f"  [dim]{self.source_name}: skipped {skipped} non-investor(s)[/dim]"
            )
        _console.print(
            f"  [green]{self.source_name}:[/green] {new} new / {total} total"
        )
        return total, new

    # Class-level semaphore: only 1 DDG search at a time across all sources
    _ddg_semaphore = None

    @classmethod
    def _get_ddg_semaphore(cls):
        if cls._ddg_semaphore is None:
            cls._ddg_semaphore = asyncio.Semaphore(1)
        return cls._ddg_semaphore

    async def _search_duckduckgo(self, query: str) -> str:
        """Search DuckDuckGo with proper scrolling and rate limiting.

        Returns the rendered HTML with search results loaded.
        Uses a class-level semaphore so only one source searches DDG at a time.
        """
        from urllib.parse import quote_plus

        sem = self._get_ddg_semaphore()
        async with sem:
            browser = await self._get_shared_browser()
            page = await browser.new_page()
            try:
                url = f"https://duckduckgo.com/?q={quote_plus(query)}"
                await page.goto(url, wait_until="load", timeout=30000)
                await page.wait_for_timeout(random.randint(3000, 5000))

                # Check for CAPTCHA
                content = await page.content()
                if self._is_captcha(content):
                    _console.print(f"  [yellow]DDG CAPTCHA for: {query[:50]}[/yellow]")
                    return ""

                # Scroll to load lazy results (DDG appends on scroll)
                for _ in range(3):
                    await page.evaluate(f"window.scrollBy(0, {random.randint(300, 600)})")
                    await page.wait_for_timeout(random.randint(500, 1200))
                await page.wait_for_timeout(2000)

                return await page.content()
            except Exception as e:
                _console.print(f"  [yellow]DDG search error: {e}[/yellow]")
                return ""
            finally:
                await page.close()

    def _extract_ddg_article_urls(self, html: str) -> list[str]:
        """Extract non-LinkedIn article URLs from DuckDuckGo search results HTML."""
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(html, "html.parser")
        urls = []
        for link in soup.select("a[data-testid='result-title-a']"):
            href = link.get("href", "")
            if href and "linkedin.com" not in href and "duckduckgo.com" not in href:
                urls.append(href)
        return urls[:5]

    async def _delay(self, min_s: float | None = None, max_s: float | None = None):
        """Sleep for a random delay between pages (anti-detection)."""
        delays = self._delays.get("between_pages", [2, 5])
        min_d = min_s if min_s is not None else delays[0]
        max_d = max_s if max_s is not None else delays[1]
        await asyncio.sleep(random.uniform(min_d, max_d))

    def _is_captcha(self, html: str) -> bool:
        """Detect if the page is showing a CAPTCHA or block."""
        if not html:
            return False
        lower = html.lower()
        signals = [
            "captcha", "unusual traffic", "robot", "blocked",
            "verify you are human", "too many requests", "rate limit",
            "access denied", "please verify",
        ]
        return any(s in lower for s in signals)
