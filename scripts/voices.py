"""Choose and test JARVIS's voice.

    python scripts/voices.py --test              hear JARVIS's current voice (from .env)
    python scripts/voices.py --elevenlabs        list voices in your ElevenLabs account (with IDs)
    python scripts/voices.py --download-kokoro   download the offline natural voice (Kokoro, ~120 MB)
    python scripts/voices.py --download-piper    download the simpler offline voice (PIPER_VOICE)
    python scripts/voices.py                     list Windows voices
    python scripts/voices.py --play              hear every Windows voice
    python scripts/voices.py George              hear one Windows voice

Then set the voice in .env (see .env.example) and restart JARVIS.
"""
import argparse
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import settings                                       # noqa: E402
from voice.speaker import WindowsSpeaker, short_name, voice_tokens  # noqa: E402

SAMPLE = "Good evening. All systems are online, and I'm ready when you are."
KOKORO_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/{file}"
PIPER_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/main/{lang}/{locale}/{name}/{quality}/{file}"


def list_windows(play, one, rate):
    names = []
    for token in voice_tokens():
        name = short_name(token.GetDescription())
        if name not in names:                  # David/Hazel/Zira exist in both lists
            names.append(name)
            print(f"{name:10} {token.GetDescription()}")
    for name in (names if play else [one] if one else []):
        speaker = WindowsSpeaker(voice=name, rate=rate)
        print(f"Playing: {speaker.voice_name}")
        speaker.say(SAMPLE)


def list_elevenlabs():
    if not settings.elevenlabs_api_key:
        sys.exit("Set ELEVENLABS_API_KEY in .env first.")
    import httpx
    r = httpx.get("https://api.elevenlabs.io/v2/voices", params={"page_size": 100},
                  headers={"xi-api-key": settings.elevenlabs_api_key}, timeout=15)
    if r.status_code != 200:
        sys.exit(f"ElevenLabs refused ({r.status_code}): {r.text[:300]}\n"
                 "If the key is limited, give it the 'Voices: read' permission, or copy the "
                 "voice ID from the website instead.")
    print(f"{'Voice ID':22} {'Name':28} Type")
    for v in r.json().get("voices", []):
        current = "   <- ELEVENLABS_VOICE_ID" if v["voice_id"] == settings.elevenlabs_voice_id else ""
        print(f"{v['voice_id']:22} {v['name'][:28]:28} {v.get('category', '')}{current}")
    print("\nA voice from the Voice Library must first be added to 'My Voices' on the website.")


def download(url, path):
    if path.exists() and path.stat().st_size > 0:
        print(f"Already downloaded: {path}")
        return
    print(f"Downloading {url}")
    path.parent.mkdir(parents=True, exist_ok=True)
    urllib.request.urlretrieve(url, path)


def download_kokoro():
    for file in (settings.kokoro_model, "voices-v1.0.bin"):
        download(KOKORO_URL.format(file=file), settings.voices_dir / file)
    print("Done.")


def download_piper(name):
    lang_locale, voice, quality = name.split("-", 2)
    target = settings.voices_dir
    target.mkdir(parents=True, exist_ok=True)
    for file in (f"{name}.onnx", f"{name}.onnx.json"):
        path = target / file
        if path.exists() and path.stat().st_size > 0:
            print(f"Already downloaded: {path}")
            continue
        url = PIPER_URL.format(lang=lang_locale.split("_")[0], locale=lang_locale, name=voice,
                               quality=quality, file=file)
        print(f"Downloading {url}")
        urllib.request.urlretrieve(url, path)
    print("Done.")


def test_current():
    from voice.tts import create_speaker
    speaker = create_speaker()
    print(f"Voice: {speaker.voice_name}")
    speaker.say(SAMPLE)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("voice", nargs="?", help="Windows voice to hear")
    parser.add_argument("--play", action="store_true", help="hear every Windows voice")
    parser.add_argument("--rate", type=int, default=None, help="speed, -10 (slow) to 10 (fast)")
    parser.add_argument("--test", action="store_true", help="hear JARVIS's current voice")
    parser.add_argument("--elevenlabs", action="store_true", help="list your ElevenLabs voices")
    parser.add_argument("--download-kokoro", action="store_true", help="download the Kokoro voice")
    parser.add_argument("--download-piper", nargs="?", const=settings.piper_voice, metavar="NAME",
                        help="download a Piper voice (default: PIPER_VOICE)")
    args = parser.parse_args()

    if args.test:
        test_current()
    elif args.elevenlabs:
        list_elevenlabs()
    elif args.download_kokoro:
        download_kokoro()
    elif args.download_piper:
        download_piper(args.download_piper)
    else:
        list_windows(args.play, args.voice, args.rate)


if __name__ == "__main__":
    main()
