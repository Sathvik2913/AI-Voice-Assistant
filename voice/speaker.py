"""Local text-to-speech using the Windows built-in speech engine (SAPI).

Free and offline. Installed voices on this machine: David (US), Zira (US),
Hazel (GB). Swap this module for Piper later if a more natural voice is wanted;
callers only use Speaker.say().
"""

import re

import win32com.client


PREFERRED_VOICE = "Hazel"   # any part of the voice name; falls back to the system default
SPEAKING_RATE = 1           # -10 (slow) .. 10 (fast)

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


class Speaker:
    def __init__(self, voice=PREFERRED_VOICE, rate=SPEAKING_RATE):
        self.engine = win32com.client.Dispatch("SAPI.SpVoice")
        self.engine.Rate = rate
        for token in self.engine.GetVoices():
            if voice.lower() in token.GetDescription().lower():
                self.engine.Voice = token
                break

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
