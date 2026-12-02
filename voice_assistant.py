
import sounddevice as sd
import numpy as np
from openwakeword.model import Model
from faster_whisper import WhisperModel

from ai.gemini_client import GeminiAssistant


SAMPLE_RATE = 16000
CHUNK_SIZE = 1280
WAKE_THRESHOLD = 0.5
RECORD_SECONDS = 5


def handle_command(recording, speech_model, assistant):
    # Convert speech to text
    segments, info = speech_model.transcribe(
        recording,
        language="en",
        beam_size=5
    )

    command = " ".join(
        segment.text.strip()
        for segment in segments
    ).strip()

    if not command:
        print("JARVIS: I didn't catch that.")
        return

    print(f"\nYou: {command}")
    print("JARVIS: Thinking...")

    # Send command to existing Gemini assistant
    response, actions = assistant.reply(command)

    print(f"\nJARVIS: {response}")

    if actions:
        print("\nActions performed:")
        for action in actions:
            print(f"- {action['tool']}: {action['result']}")


def main():
    print("Loading JARVIS components...")

    wake_model = Model(
        wakeword_models=["hey_jarvis"],
        inference_framework="onnx"
    )

    speech_model = WhisperModel(
        "base",
        device="cpu",
        compute_type="int8"
    )

    assistant = GeminiAssistant()

    print("\nJARVIS is ready!")
    print("Say 'Hey JARVIS' to activate.")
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

                prediction = wake_model.predict(audio)
                score = prediction.get("hey_jarvis", 0)

                if score >= WAKE_THRESHOLD:
                    print("\n\nJARVIS: Yes? I'm listening.")

                    wake_model.reset()

                    # Record the user's command from the same open stream,
                    # so we never open a second stream on the microphone.
                    print("Speak your command...")

                    command_frames, _ = stream.read(
                        int(RECORD_SECONDS * SAMPLE_RATE)
                    )

                    # Pause the microphone while we transcribe and call Gemini,
                    # so stale audio doesn't pile up and get fed to the
                    # wake-word model afterwards.
                    stream.stop()

                    # Whisper expects float32 audio in the range [-1.0, 1.0]
                    recording = (
                        np.squeeze(command_frames).astype(np.float32) / 32768.0
                    )

                    try:
                        handle_command(recording, speech_model, assistant)
                    except Exception as error:
                        print(f"JARVIS: Something went wrong: {error}")
                    finally:
                        # Resume listening with a clean wake-word state
                        wake_model.reset()
                        stream.start()
                        print("\nListening for 'Hey JARVIS' again...")

    except KeyboardInterrupt:
        print("\nJARVIS voice assistant stopped.")


if __name__ == "__main__":
    main()
