"""Playwright browser automation and session management.

Manages a Chromium browser with anti-detection measures (randomized viewport,
disabled automation flags). Provides login detection and human-like scrolling.
Cleans up stale lock files from previous sessions automatically.
"""

import random
from pathlib import Path

from playwright.async_api import Browser, BrowserContext, Page, async_playwright

from core.config import BROWSER_DATA_DIR

_browser: Browser | None = None
_context: BrowserContext | None = None
_playwright = None


def _clean_stale_locks():
    """Remove stale Chromium lock files that prevent browser from launching."""
    for lock_file in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
        lock_path = BROWSER_DATA_DIR / lock_file
        if lock_path.exists() or lock_path.is_symlink():
            try:
                lock_path.unlink()
            except Exception:
                pass


async def get_browser_context() -> BrowserContext:
    """Get or create a browser context with anti-detection settings.

    Uses a persistent user data dir for LinkedIn login persistence,
    but cleans stale lock files first to avoid silent launch failures.
    """
    global _context, _playwright

    if _context is not None:
        return _context

    BROWSER_DATA_DIR.mkdir(parents=True, exist_ok=True)
    _clean_stale_locks()

    _playwright = await async_playwright().start()

    # Randomize viewport for anti-detection
    width = random.randint(1200, 1440)
    height = random.randint(800, 900)

    _context = await _playwright.chromium.launch_persistent_context(
        user_data_dir=str(BROWSER_DATA_DIR),
        headless=False,
        viewport={"width": width, "height": height},
        locale="en-US",
        timezone_id="Asia/Jerusalem",
        args=[
            "--disable-blink-features=AutomationControlled",
        ],
    )

    return _context


async def get_browser() -> Browser:
    """Get or create a standalone browser (no persistent context).

    Use this for web searches (DuckDuckGo, Google) where LinkedIn
    login state is not needed.
    """
    global _browser, _playwright

    if _browser is not None:
        try:
            # Check if browser is still alive
            _ = _browser.contexts
            return _browser
        except Exception:
            _browser = None

    if _playwright is None:
        _playwright = await async_playwright().start()

    _browser = await _playwright.chromium.launch(
        headless=False,
        args=["--disable-blink-features=AutomationControlled"],
    )

    return _browser


async def get_page() -> Page:
    """Get the first open page, or create a new one."""
    context = await get_browser_context()
    pages = context.pages
    if pages:
        return pages[0]
    return await context.new_page()


async def new_page() -> Page:
    """Create and return a new browser page/tab."""
    context = await get_browser_context()
    return await context.new_page()


async def close_browser() -> None:
    """Cleanly shut down the browser context and playwright instance."""
    global _context, _browser, _playwright
    if _context:
        await _context.close()
        _context = None
    if _browser:
        await _browser.close()
        _browser = None
    if _playwright:
        await _playwright.stop()
        _playwright = None


async def is_logged_in(page: Page) -> bool:
    """Check if the browser session is logged into LinkedIn."""
    try:
        await page.goto("https://www.linkedin.com/feed/", wait_until="domcontentloaded", timeout=15000)
        # If redirected to login page, not logged in
        if "/login" in page.url or "/authwall" in page.url:
            return False
        # Check for feed elements
        feed = await page.query_selector("div.feed-shared-update-v2")
        nav = await page.query_selector("nav.global-nav")
        return feed is not None or nav is not None
    except Exception:
        return False


async def manual_login() -> bool:
    """Prompt the user to manually log in to LinkedIn in the browser window."""
    page = await get_page()
    await page.goto("https://www.linkedin.com/login", wait_until="domcontentloaded")

    print("\n[LinkedIn Login] Please log in to LinkedIn in the browser window.")
    print("After logging in, press Enter here to continue...")
    input()

    return await is_logged_in(page)


async def human_scroll(page: Page, scrolls: int = 3) -> None:
    """Simulate human-like scrolling with randomized distances and delays."""
    for _ in range(scrolls):
        scroll_amount = random.randint(300, 700)
        await page.evaluate(f"window.scrollBy(0, {scroll_amount})")
        await page.wait_for_timeout(random.randint(500, 1500))
