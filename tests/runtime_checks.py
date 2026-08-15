import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.update(
    {
        "BOT_TOKEN": "123456789:AA_test_token",
        "ADMIN_TELEGRAM_ID": "123456789",
        "STORAGE_CHANNEL_ID": "-1001234567890",
        "SUPABASE_URL": "https://example.supabase.co",
        "SUPABASE_KEY": "test-service-key",
        "PUBLIC_URL": "",
        "WEBHOOK_SECRET": "",
    }
)

from bot import build_application  # noqa: E402
from config import load_settings  # noqa: E402


settings = load_settings()
application = build_application(settings)
assert application.bot_data["settings"].admin_telegram_id == 123456789
assert application.bot_data["settings"].storage_channel_id == -1001234567890
assert application.handlers
print("offline application construction: ok")
