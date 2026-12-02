"""Voice-loop logic that needs no microphone, speakers or Whisper."""
import numpy as np
import pytest

import voice_assistant as va

SPOKEN = "Your RAM usage is at about 87 percent, which is about 14 gigabytes used."


@pytest.mark.parametrize("heard, expected", [
    # The user interrupting
    ("Stop.", "stop"),
    ("Okay, stop!", "stop"),
    ("Be quiet", "stop"),
    ("That's enough.", "stop"),
    ("about 87 percent stop", "stop"),                         # user's word mixed with echo
    ("Jarvis, what's my CPU?", "Jarvis, what's my CPU?"),
    ("gigabytes used. Hey Javis, open calculator", "Javis, open calculator"),
    ("Jarvis", "Jarvis"),
    ("Jarvis, stop.", "stop"),
    ("Hey Jarvis be quiet", "stop"),
    ("Jarvis, stop the timer and open calculator", "Jarvis, stop the timer and open calculator"),
    # JARVIS's own voice picked up by the mic
    ("Your RAM usage is at about 87 percent", None),
    ("which is about 14 gigabytes used", None),
    ("about 87%", None),
    # Other speech that is not an interruption
    ("what a nice day", None),
])
def test_interruption(heard, expected):
    assert va.interruption(heard, SPOKEN) == expected


def test_jarvis_in_jarvis_own_speech_is_echo():
    spoken = "Hello, I'm JARVIS, your desktop assistant."
    assert va.interruption("I'm Jarvis, your desktop", spoken) is None
    assert va.interruption("I'm Javis your desktop", spoken) is None


def test_stop_in_jarvis_own_speech_is_echo():
    spoken = "To stop the timer, open the clock app."
    assert va.interruption("to stop the timer", spoken) is None


class QuietMic:
    noise_floor = 100.0
    speech_threshold = va.Microphone.speech_threshold
    track_noise = va.Microphone.track_noise


def chunks(level, seconds):
    n = int(seconds / va.CHUNK_SECONDS)
    rng = np.random.default_rng(1)
    return [(rng.normal(0, level, va.CHUNK_SIZE)).astype(np.int16) for _ in range(n)]


def run(detector, audio_chunks):
    return [p for p in (detector.feed(c) for c in audio_chunks) if p is not None]


def test_phrase_ends_after_pause():
    d = va.PhraseDetector(QuietMic())
    phrases = run(d, chunks(20, 1) + chunks(3000, 1.2) + chunks(20, 1))
    assert len(phrases) == 1
    assert 1.2 <= len(phrases[0]) / va.SAMPLE_RATE <= 1.2 + va.PRE_ROLL_SECONDS + 0.9


def test_click_is_ignored():
    d = va.PhraseDetector(QuietMic())
    assert run(d, chunks(20, 1) + chunks(3000, 0.08) + chunks(20, 1.5)) == []


def test_continuous_speech_is_cut_into_slices_while_jarvis_talks():
    d = va.PhraseDetector(QuietMic(), end_silence=va.BARGE_IN_END_SILENCE_SECONDS,
                          max_phrase=va.BARGE_IN_MAX_PHRASE_SECONDS)
    phrases = run(d, chunks(20, 0.5) + chunks(3000, 6))
    assert len(phrases) == 2          # 6 s of non-stop audio -> two 2.5 s slices so far


def test_voice_names_match_classic_and_newer_voices():
    from types import SimpleNamespace
    from voice.speaker import find_voice, short_name
    token = lambda d: SimpleNamespace(GetDescription=lambda: d)
    tokens = [token("Microsoft Hazel Desktop - English (Great Britain)"),
              token("Microsoft George - English (United Kingdom)"),
              token("Microsoft Mark - English (United States)")]
    assert short_name(tokens[0].GetDescription()) == "Hazel"
    assert find_voice(tokens, "george") is tokens[1]
    assert find_voice(tokens, "United States") is tokens[2]
    assert find_voice(tokens, "Nobody") is None and find_voice(tokens, "") is None
