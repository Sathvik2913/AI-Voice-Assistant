
import sounddevice as sd
import numpy as np
from openwakeword.model import Model

SAMPLE_RATE = 16000
CHUNK_SIZE = 1280
THRESHOLD = 0.5

print("Loading Hey JARVIS model...")

model = Model(
    wakeword_models=["hey_jarvis"],
    inference_framework="onnx"
)

print("\nJARVIS is listening...")
print("Say: Hey JARVIS")
print("Press CTRL+C to stop.\n")

try:
    with sd.InputStream(
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="int16",
        blocksize=CHUNK_SIZE
    ) as stream:

        while True:
            audio, overflowed = stream.read(CHUNK_SIZE)

            audio = np.squeeze(audio)

            prediction = model.predict(audio)

            score = prediction.get("hey_jarvis", 0)

            print(
                f"\rWake-word confidence: {score:.3f}",
                end="",
                flush=True
            )

            if score >= THRESHOLD:
                print("\n\nHEY JARVIS DETECTED!")
                model.reset()

except KeyboardInterrupt:
    print("\nWake-word detection stopped.")
