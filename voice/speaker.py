"""Text-to-speech with the Windows built-in speech engine (SAPI) - the last-resort voice.

Free and offline. Uses both the classic desktop voices and the newer Windows
voices (George, Susan, Ravi, Heera, Mark...). Choose one with JARVIS_VOICE in
.env; list them with: python scripts/voices.py
"""

import re

import win32com.client

from config import settings

# Newer Windows voices live here; SAPI can use them but doesn't list them.
ONECORE_VOICES = r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Speech_OneCore\Voices"

# SAPI SpeakFlags
SVSF_ASYNC = 1              # return immediately, speak in the background
SVSF_PURGE = 2              # cancel anything currently being spoken


def clean_for_speech(text):
    """Strip markdown and other symbols that sound bad when read aloud."""
    text = re.sub(r"```.*?```", " ", text, flags=re.S)       # code blocks
    text = re.sub(r"https?://\S+", "a link", text)            # URLs
    text = re.sub(r"[*_`#>|~]+", " ", text)                  # markdown symbols
    text = re.sub(r"^\s*[-•]\s+", "", text, flags=re.M)       # bullet markers
    return re.sub(r"\s+", " ", text).strip()


def voice_tokens(engine=None):
    """All installed voices: classic desktop voices first, then the newer ones."""
    engine = engine or win32com.client.Dispatch("SAPI.SpVoice")
    tokens = list(engine.GetVoices())
    try:
        category = win32com.client.Dispatch("SAPI.SpObjectTokenCategory")
        category.SetId(ONECORE_VOICES, False)
        tokens += list(category.EnumerateTokens())
    except Exception:
        pass                    # older Windows: classic voices only
    return tokens


def short_name(description):
    """'Microsoft George - English (United Kingdom)' -> 'George'"""
    name = description.split(" - ")[0].replace("Microsoft ", "").replace(" Desktop", "")
    return name.strip()


def find_voice(tokens, wanted):
    """Match JARVIS_VOICE against voice names: exact short name first, then any part."""
    wanted = wanted.strip().lower()
    if not wanted:
        return None
    for token in tokens:
        if short_name(token.GetDescription()).lower() == wanted:
            return token
    for token in tokens:
        if wanted in token.GetDescription().lower():
            return token
    return None


class WindowsSpeaker:
    def __init__(self, voice=None, rate=None):
        self.engine = win32com.client.Dispatch("SAPI.SpVoice")
        self.engine.Rate = max(-10, min(10, settings.voice_rate if rate is None else rate))
        wanted = settings.voice_name if voice is None else voice
        token = find_voice(voice_tokens(self.engine), wanted)
        if token is not None:
            try:
                self.engine.Voice = token
            except Exception as error:
                print(f"  (voice '{wanted}' could not be used: {error}; using the default)")
        elif wanted:
            print(f"  (voice '{wanted}' is not installed; using the default. "
                  "See: python scripts/voices.py)")

    @property
    def voice_name(self):
        return self.engine.Voice.GetDescription()

    def say(self, text):
        """Speak text and block until finished. Never raises: a speech-engine
        problem is printed, and the text is still visible in the terminal."""
        text = clean_for_speech(text)
        if not text:
            return
        try:
            self.engine.Speak(text)
        except Exception as error:
            print(f"  (text-to-speech failed: {error})")

    # --- Background speech, so JARVIS can listen (and be interrupted) while talking ---

    def start(self, text):
        """Start speaking in the background. Returns False if nothing is being spoken."""
        text = clean_for_speech(text)
        if not text:
            return False
        try:
            self.engine.Speak(text, SVSF_ASYNC | SVSF_PURGE)
            return True
        except Exception as error:
            print(f"  (text-to-speech failed: {error})")
            return False

    def is_speaking(self):
        try:
            return not self.engine.WaitUntilDone(0)
        except Exception:
            return False

    def stop(self):
        """Stop speaking immediately."""
        try:
            self.engine.Speak("", SVSF_PURGE)
        except Exception:
            pass


Speaker = WindowsSpeaker      # old name
