import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from main import guard


class GuardSecurityTests(unittest.TestCase):
    def test_group_chat_is_rejected_before_authorization(self):
        message = SimpleNamespace(reply_text=AsyncMock())
        update = SimpleNamespace(
            effective_chat=SimpleNamespace(type="group"),
            effective_user=SimpleNamespace(id=123),
            message=message,
        )
        self.assertFalse(asyncio.run(guard(update)))
        message.reply_text.assert_awaited_once_with(
            "این ربات فقط در گفت‌وگوی خصوصی قابل استفاده است."
        )

    def test_private_chat_without_owner_id_is_rejected(self):
        message = SimpleNamespace(reply_text=AsyncMock())
        update = SimpleNamespace(
            effective_chat=SimpleNamespace(type="private"),
            effective_user=SimpleNamespace(id=987654321),
            message=message,
        )
        self.assertFalse(asyncio.run(guard(update)))
        message.reply_text.assert_awaited_once_with("دسترسی مجاز نیست.")


if __name__ == "__main__":
    unittest.main()
