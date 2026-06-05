import asyncio
import random
from datetime import datetime

from core.config import load_config
from core.database import get_today_action_counts


class RateLimiter:
    def __init__(self):
        config = load_config()
        li = config.get("linkedin", {})
        self.daily_connection_limit = li.get("daily_connection_limit", 20)
        self.daily_message_limit = li.get("daily_message_limit", 30)
        self.min_delay = li.get("min_delay_seconds", 30)
        self.max_delay = li.get("max_delay_seconds", 120)

    async def wait_between_actions(self) -> None:
        delay = random.uniform(self.min_delay, self.max_delay)
        await asyncio.sleep(delay)

    async def short_delay(self) -> None:
        delay = random.uniform(2, 8)
        await asyncio.sleep(delay)

    async def page_scroll_delay(self) -> None:
        delay = random.uniform(1, 3)
        await asyncio.sleep(delay)

    def can_send_connection(self) -> bool:
        counts = get_today_action_counts()
        return counts["connects"] < self.daily_connection_limit

    def can_send_message(self) -> bool:
        counts = get_today_action_counts()
        return counts["messages"] < self.daily_message_limit

    def get_remaining_limits(self) -> dict:
        counts = get_today_action_counts()
        return {
            "connections_remaining": self.daily_connection_limit - counts["connects"],
            "messages_remaining": self.daily_message_limit - counts["messages"],
            "connections_sent": counts["connects"],
            "messages_sent": counts["messages"],
        }
