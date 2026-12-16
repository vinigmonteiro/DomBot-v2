import sys
from unittest.mock import MagicMock

# feedparser is a declared runtime dependency; a light stub keeps pure unit tests
# runnable in offline build/audit environments. Network RSS integration is tested separately.
sys.modules.setdefault("feedparser", MagicMock())
