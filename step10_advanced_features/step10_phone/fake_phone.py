
"""Fake phone with automatic caller and Mitra audio recording."""

import asyncio
import audioop
import base64
import json
import os
import re
import time
import wave
from pathlib import Path

import httpx
import pyaudio
import websockets
from dotenv import load_dotenv
from twilio.request_validator import RequestValidator

from audio import mulaw_to_pcm, pcm_to_mulaw

load_dotenv()

SERVER = "localhost:8010"
OUTPUT_DEVICE = 4
OUTPUT_RATE = 44100
SAMPLE_RATE = 8000

RECORDING_DIR = Path("recordings")


def save_wav(path, pcm, channels=1):
    with wave.open(str(path), "wb") as file:
        file.setnchannels(channels)
        file.setsampwidth(2)
        file.setframerate(SAMPLE_RATE)
        file.writeframes(pcm)


def build_track(chunks, start_time, end_time):
    total_samples = max(0, int((end_time - start_time) * SAMPLE_RATE))
    track = bytearray(total_samples * 2)

    for timestamp, pcm in chunks:
        offset = max(0, int((timestamp - start_time) * SAMPLE_RATE))
        position = offset * 2
        available = min(len(pcm), len(track) - position)

        if available > 0:
            track[position:position + available] = pcm[:available]

    return bytes(track)


def save_recordings(caller_chunks, mitra_chunks, start_time):
    end_time = time.monotonic()

    caller = build_track(caller_chunks, start_time, end_time)
    mitra = build_track(mitra_chunks, start_time, end_time)

    RECORDING_DIR.mkdir(parents=True, exist_ok=True)

    save_wav(RECORDING_DIR / "caller_mic.wav", caller)
    save_wav(RECORDING_DIR / "mitra_reply.wav", mitra)

    max_length = max(len(caller), len(mitra))
    caller = caller.ljust(max_length, b"\x00")
    mitra = mitra.ljust(max_length, b"\x00")

    stereo = bytearray()

    for i in range(0, max_length, 2):
        stereo.extend(caller[i:i + 2])
        stereo.extend(mitra[i:i + 2])

    with wave.open(str(RECORDING_DIR / "phone_conversation.wav"), "wb") as file:
        file.setnchannels(2)
        file.setsampwidth(2)
        file.setframerate(SAMPLE_RATE)
        file.writeframes(stereo)

    print("\nRecording saved successfully!")
    print("Folder:", RECORDING_DIR.resolve())
    print("1. caller_mic.wav")
    print("2. mitra_reply.wav")
    print("3. phone_conversation.wav")


async def main():
    RECORDING_DIR.mkdir(parents=True, exist_ok=True)

    url = os.environ["PUBLIC_BASE_URL"].rstrip("/") + "/twilio/voice"

    form = {
        "From": os.environ["PHONE_ALLOWED_CALLERS"].split(",")[0].strip(),
        "CallSid": "CAtest",
    }

    signature = RequestValidator(
        os.environ["TWILIO_AUTH_TOKEN"]
    ).compute_signature(url, form)

    response = httpx.post(
        f"http://{SERVER}/twilio/voice",
        data=form,
        headers={"X-Twilio-Signature": signature},
    )
    response.raise_for_status()

    match = re.search(r'name="token" value="([^"]+)"', response.text)

    if not match:
        raise RuntimeError("Could not obtain phone token")

    token = match.group(1)

    pa = pyaudio.PyAudio()

    mic = None
    speaker = None

    caller_chunks = []
    mitra_chunks = []
    recording_start = time.monotonic()

    try:
        mic = pa.open(
            format=pyaudio.paInt16,
            channels=1,
            rate=8000,
            input=True,
            frames_per_buffer=160,
        )

        speaker = pa.open(
            format=pyaudio.paInt16,
            channels=1,
            rate=OUTPUT_RATE,
            output=True,
            output_device_index=OUTPUT_DEVICE,
            frames_per_buffer=4096,
        )

        queue = asyncio.Queue()
        rate_state = None

        async with websockets.connect(
            f"ws://{SERVER}/twilio/stream",
            max_size=None,
        ) as ws:

            await ws.send(json.dumps({
                "event": "start",
                "start": {
                    "streamSid": "MZtest",
                    "callSid": "CAtest",
                    "customParameters": {"token": token},
                },
            }))

            recording_start = time.monotonic()

            print("\nCall started. Speak to Mitra!")
            print("Recording both sides automatically.")
            print("Press Ctrl+C to end and save recordings.")

            async def send_mic():
                while True:
                    pcm = await asyncio.to_thread(
                        mic.read,
                        160,
                        exception_on_overflow=False,
                    )

                    caller_chunks.append((time.monotonic(), pcm))

                    payload = base64.b64encode(
                        pcm_to_mulaw(pcm)
                    ).decode()

                    await ws.send(json.dumps({
                        "event": "media",
                        "media": {"payload": payload},
                    }))

            async def play():
                nonlocal rate_state

                while True:
                    kind, value = await queue.get()

                    if kind == "audio":
                        converted, rate_state = audioop.ratecv(
                            value,
                            2,
                            1,
                            SAMPLE_RATE,
                            OUTPUT_RATE,
                            rate_state,
                        )

                        await asyncio.to_thread(
                            speaker.write,
                            converted,
                        )

                    elif kind == "mark":
                        await ws.send(json.dumps({
                            "event": "mark",
                            "mark": {"name": value},
                        }))

            async def receive():
                nonlocal rate_state

                async for raw in ws:
                    message = json.loads(raw)
                    event = message["event"]

                    if event == "media":
                        pcm = mulaw_to_pcm(
                            base64.b64decode(
                                message["media"]["payload"]
                            )
                        )

                        mitra_chunks.append((time.monotonic(), pcm))

                        for i in range(0, len(pcm), 1600):
                            queue.put_nowait((
                                "audio",
                                pcm[i:i + 1600],
                            ))

                    elif event == "mark":
                        queue.put_nowait((
                            "mark",
                            message["mark"]["name"],
                        ))

                    elif event == "clear":
                        while not queue.empty():
                            try:
                                queue.get_nowait()
                            except asyncio.QueueEmpty:
                                break

                        rate_state = None
                        print("** bot interrupted **")

            await asyncio.gather(
                send_mic(),
                play(),
                receive(),
            )

    finally:
        if mic:
            mic.stop_stream()
            mic.close()

        if speaker:
            speaker.stop_stream()
            speaker.close()

        pa.terminate()

        save_recordings(
            caller_chunks,
            mitra_chunks,
            recording_start,
        )


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nEnding call and saving recordings...")
