import os
from pathlib import Path
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent
load_dotenv(PROJECT_ROOT / ".env")

class Settings:
    app_name = os.getenv("APP_NAME", "JARVIS")
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8000"))
    gemini_api_key = os.getenv("GEMINI_API_KEY", "")
    gemini_model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    max_tool_rounds = int(os.getenv("MAX_TOOL_ROUNDS", "4"))
    # Start listening for "Hey JARVIS" as soon as the dashboard server starts.
    voice_autostart = os.getenv("VOICE_AUTOSTART", "false").strip().lower() in ("1", "true", "yes")
    # Wikipedia's API policy requires contact details (an email or URL) in the
    # User-Agent; Wikipedia lookups are disabled until this is set.
    wikipedia_contact = os.getenv("WIKIPEDIA_CONTACT", "").strip()

    @property
    def database_path(self):
        raw = Path(os.getenv("DATABASE_PATH", "../data/jarvis.db"))
        return raw if raw.is_absolute() else (PROJECT_ROOT / raw).resolve()

settings = Settings()
