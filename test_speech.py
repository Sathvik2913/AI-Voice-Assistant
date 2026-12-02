
import sounddevice as sd
import numpy as np
from faster_whisper import WhisperModel

SAMPLE_RATE = 16000
RECORD_SECONDS = 5

print("Loading Whisper model...")

# Small model for CPU-based processing
model = WhisperModel(
    "base",
    device="cpu",
    compute_type="int8"
)

print("Whisper model loaded!")

print("\nSpeak your command after recording starts.")

audio = sd.rec(
    int(RECORD_SECONDS * SAMPLE_RATE),
    samplerate=SAMPLE_RATE,
    channels=1,
    dtype="float32"
)

sd.wait()

audio = np.squeeze(audio)

print("\nConverting speech to text...")

segments, info = model.transcribe(
    audio,
    language="en",
    beam_size=5
)

print("\nJARVIS heard:")

text = " ".join(segment.text.strip() for segment in segments)

print(text if text else "No speech detected.")
