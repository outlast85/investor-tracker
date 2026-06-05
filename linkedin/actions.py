"""LinkedIn interaction automation — send connections and messages.

Handles the browser automation for sending connection requests (with optional
notes) and direct messages via LinkedIn. Includes rate limit checks, status
updates, and activity logging.

LEGACY — not used by the current pipeline. The tool now stops at research +
HTML report; outreach is manual. See the README. Kept for reference only.
"""

from datetime import datetime

from playwright.async_api import Page

from core.database import (
    log_activity,
    update_action,
    update_investor,
    update_message,
)
from linkedin.browser import get_page
from linkedin.rate_limiter import RateLimiter


async def send_connection_request(
    linkedin_url: str,
    investor_id: int,
    note: str = "",
    action_id: int | None = None,
    message_id: int | None = None,
) -> bool:
    """Send a LinkedIn connection request to an investor's profile.

    Navigates to the profile, finds the Connect button, optionally adds a note,
    and sends the invitation. Updates investor status and action/message records.
    Returns True on success, False on failure.
    """
    page = await get_page()
    rate_limiter = RateLimiter()

    if not rate_limiter.can_send_connection():
        if action_id:
            update_action(action_id, status="failed")
        log_activity("connect_limit_reached", investor_id=investor_id)
        return False

    try:
        await page.goto(linkedin_url, wait_until="domcontentloaded", timeout=30000)
        await rate_limiter.short_delay()

        # Look for Connect button
        connect_btn = await page.query_selector("button.pv-s-profile-actions--connect")
        if not connect_btn:
            # Try the "More" dropdown
            more_btn = await page.query_selector("button.artdeco-dropdown__trigger--placement-bottom")
            if more_btn:
                await more_btn.click()
                await page.wait_for_timeout(1000)
                connect_btn = await page.query_selector("div.artdeco-dropdown__item--is-dropdown span:text('Connect')")

        if not connect_btn:
            # Alternative: try main action button area
            buttons = await page.query_selector_all("main button")
            for btn in buttons:
                text = await btn.inner_text()
                if "Connect" in text:
                    connect_btn = btn
                    break

        if not connect_btn:
            log_activity("connect_button_not_found", investor_id=investor_id, details={"url": linkedin_url})
            if action_id:
                update_action(action_id, status="failed")
            return False

        await connect_btn.click()
        await page.wait_for_timeout(1500)

        # If note provided, add it
        if note:
            add_note_btn = await page.query_selector("button[aria-label='Add a note']")
            if add_note_btn:
                await add_note_btn.click()
                await page.wait_for_timeout(500)

                textarea = await page.query_selector("textarea[name='message']")
                if textarea:
                    await textarea.fill(note[:300])  # LinkedIn limit
                    await page.wait_for_timeout(300)

        # Click Send
        send_btn = await page.query_selector("button[aria-label='Send invitation']")
        if not send_btn:
            send_btn = await page.query_selector("button[aria-label='Send now']")

        if send_btn:
            await send_btn.click()
            await page.wait_for_timeout(1000)

            update_investor(investor_id, status="requested")
            if action_id:
                update_action(action_id, status="done")
            if message_id:
                update_message(message_id, status="sent", sent_at=datetime.now().isoformat())
            log_activity("connection_sent", investor_id=investor_id, details={"note_included": bool(note)})
            return True
        else:
            if action_id:
                update_action(action_id, status="failed")
            return False

    except Exception as e:
        log_activity("connect_error", investor_id=investor_id, details={"error": str(e)})
        if action_id:
            update_action(action_id, status="failed")
        return False


async def send_message(
    linkedin_url: str,
    investor_id: int,
    message_text: str,
    action_id: int | None = None,
    message_id: int | None = None,
) -> bool:
    """Send a direct message to an investor on LinkedIn.

    Navigates to the profile, opens the message dialog, types the message,
    and sends it. Updates investor status and action/message records.
    Returns True on success, False on failure.
    """
    page = await get_page()
    rate_limiter = RateLimiter()

    if not rate_limiter.can_send_message():
        if action_id:
            update_action(action_id, status="failed")
        log_activity("message_limit_reached", investor_id=investor_id)
        return False

    try:
        await page.goto(linkedin_url, wait_until="domcontentloaded", timeout=30000)
        await rate_limiter.short_delay()

        # Click Message button
        msg_btn = await page.query_selector("button.pv-s-profile-actions--message")
        if not msg_btn:
            buttons = await page.query_selector_all("main button")
            for btn in buttons:
                text = await btn.inner_text()
                if "Message" in text:
                    msg_btn = btn
                    break

        if not msg_btn:
            log_activity("message_button_not_found", investor_id=investor_id, details={"url": linkedin_url})
            if action_id:
                update_action(action_id, status="failed")
            return False

        await msg_btn.click()
        await page.wait_for_timeout(2000)

        # Type message
        msg_box = await page.query_selector("div.msg-form__contenteditable[contenteditable='true']")
        if not msg_box:
            msg_box = await page.query_selector("div[role='textbox']")

        if not msg_box:
            if action_id:
                update_action(action_id, status="failed")
            return False

        await msg_box.click()
        await page.wait_for_timeout(300)
        await msg_box.fill(message_text)
        await page.wait_for_timeout(500)

        # Send
        send_btn = await page.query_selector("button.msg-form__send-button")
        if not send_btn:
            send_btn = await page.query_selector("button[type='submit']")

        if send_btn:
            await send_btn.click()
            await page.wait_for_timeout(1000)

            update_investor(investor_id, status="messaged")
            if action_id:
                update_action(action_id, status="done")
            if message_id:
                update_message(message_id, status="sent", sent_at=datetime.now().isoformat())
            log_activity("message_sent", investor_id=investor_id)
            return True
        else:
            if action_id:
                update_action(action_id, status="failed")
            return False

    except Exception as e:
        log_activity("message_error", investor_id=investor_id, details={"error": str(e)})
        if action_id:
            update_action(action_id, status="failed")
        return False
