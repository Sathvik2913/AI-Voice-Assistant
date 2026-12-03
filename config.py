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
    # Voice engine: auto | elevenlabs | kokoro | piper | windows (see voice/tts.py).
    tts_engine = os.getenv("TTS_ENGINE", "auto")
    elevenlabs_api_key = os.getenv("ELEVENLABS_API_KEY", "").strip()
    elevenlabs_voice_id = os.getenv("ELEVENLABS_VOICE_ID", "").strip()
    elevenlabs_model = os.getenv("ELEVENLABS_MODEL", "eleven_flash_v2_5").strip()
    # Offline natural voice (Kokoro), also the backup for ElevenLabs.
    kokoro_voice = os.getenv("KOKORO_VOICE", "bm_fable").strip()
    kokoro_model = os.getenv("KOKORO_MODEL", "kokoro-v1.0.int8.onnx").strip()
    # Simpler offline voice (Piper model name in data/voices), used if Kokoro is missing.
    piper_voice = os.getenv("PIPER_VOICE", "en_GB-alan-medium").strip()
    # Windows voice (any part of its name: George, Hazel, Ravi...) and speed (-10..10).
    voice_name = os.getenv("JARVIS_VOICE", "Hazel")
    voice_rate = int(os.getenv("VOICE_RATE", "1") or 0)
    # Go back to sleep after this many minutes with no speech while awake (0 = never).
    auto_sleep_minutes = float(os.getenv("AUTO_SLEEP_MINUTES", "5") or 0)
    # Internet lookups: default place for weather, news edition and search region.
    home_location = os.getenv("HOME_LOCATION", "").strip()
    news_region = os.getenv("NEWS_REGION", "IN:en").strip()          # Google News edition, COUNTRY:language
    search_region = os.getenv("SEARCH_REGION", "in-en").strip()      # web search region, country-language
    # Wikipedia's API policy requires contact details (an email or URL) in the
    # User-Agent; Wikipedia lookups are disabled until this is set.
    wikipedia_contact = os.getenv("WIKIPEDIA_CONTACT", "").strip()
    # Let paired phones on the home network use JARVIS (listens on all network
    # adapters instead of only this computer). Off by default.
    phone_access = os.getenv("PHONE_ACCESS", "false").strip().lower() in ("1", "true", "yes")
    # Android Debug Bridge for phone control. Empty = look on PATH and in the Android SDK.
    adb_path = os.getenv("ADB_PATH", "").strip()
    adb_serial = os.getenv("ADB_SERIAL", "").strip()   # pick a phone if several are connected

    @property
    def voices_dir(self):
        return self.database_path.parent / "voices"

    @property
    def database_path(self):
        raw = Path(os.getenv("DATABASE_PATH", "../data/jarvis.db"))
        return raw if raw.is_absolute() else (PROJECT_ROOT / raw).resolve()

settings = Settings()
