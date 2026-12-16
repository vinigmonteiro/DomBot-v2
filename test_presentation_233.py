import sys
import types
import unittest
from unittest.mock import MagicMock
sys.modules.setdefault("feedparser", MagicMock())
from datetime import datetime, timezone
from unittest.mock import patch

# Keep tests runnable in minimal environments without python-telegram-bot installed.
try:
    import telegram  # noqa: F401
except ImportError:
    telegram = types.ModuleType("telegram")
    telegram.Update = object
    telegram_ext = types.ModuleType("telegram.ext")
    telegram_ext.Application = object
    telegram_ext.CommandHandler = object
    telegram_ext.ContextTypes = object
    sys.modules["telegram"] = telegram
    sys.modules["telegram.ext"] = telegram_ext

from app import bot


class Presentation233Tests(unittest.TestCase):
    def test_entry_state_distinguishes_score_passed_but_blocked(self):
        result = {"score": 84, "eligible": False, "pre_entry": False}
        self.assertEqual(bot._entry_state(result), "🟠 SCORE ATINGIDO — BLOQUEADO")

    def test_entry_state_eligible(self):
        result = {"score": 84, "eligible": True, "pre_entry": False}
        self.assertEqual(bot._entry_state(result), "🟢 ELEGÍVEL")

    def test_entry_state_pre_entry(self):
        result = {"score": 70, "eligible": False, "pre_entry": True}
        self.assertEqual(bot._entry_state(result), "🔵 PRÉ-ENTRADA")

    def test_entry_state_observation(self):
        result = {"score": 40, "eligible": False, "pre_entry": False}
        self.assertEqual(bot._entry_state(result), "🟡 EM OBSERVAÇÃO")

    def test_utc_timestamp_is_converted_to_brasilia(self):
        value = datetime(2026, 12, 15, 17, 0, tzinfo=timezone.utc).isoformat()
        with patch.object(bot, "_timezone", return_value=__import__("zoneinfo").ZoneInfo("UTC")):
            self.assertEqual(bot._format_brasilia(value), "15/12/2026 14:00:00")

    def test_naive_timestamp_is_interpreted_as_utc(self):
        with patch.object(bot, "_timezone", return_value=__import__("zoneinfo").ZoneInfo("UTC")):
            self.assertEqual(bot._format_brasilia("2026-12-15T17:00:00"), "15/12/2026 14:00:00")


if __name__ == "__main__":
    unittest.main()
