
import sounddevice as sd

print("Available microphones:")

devices = sd.query_devices()

for index, device in enumerate(devices):
    if device["max_input_channels"] > 0:
        print(
            f"{index}: {device['name']} "
            f"(Input channels: {device['max_input_channels']})"
        )

print("\nTesting default microphone for 5 seconds...")

try:
    recording = sd.rec(
        int(5 * 16000),
        samplerate=16000,
        channels=1,
        dtype="int16"
    )

    sd.wait()

    print("Microphone recording successful!")
    print("Captured samples:", len(recording))

except Exception as error:
    print("Microphone error:", error)
