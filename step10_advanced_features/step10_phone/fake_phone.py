"""A pretend phone: your mic and speaker instead of Twilio. USE HEADPHONES."""
import asyncio
import base64
import json
import os
import re

import httpx
import pyaudio
import websockets
from dotenv import load_dotenv
from twilio.request_validator import RequestValidator

from audio import mulaw_to_pcm, pcm_to_mulaw

load_dotenv()
SERVER = "localhost:8010"


async def main():
    # Ring the server exactly like Twilio does (signed request)
    url = os.environ["PUBLIC_BASE_URL"].rstrip("/") + "/twilio/voice"
    form = {"From": os.environ["PHONE_ALLOWED_CALLERS"].split(",")[0].strip(), "CallSid": "CAtest"}
    signature = RequestValidator(os.environ["TWILIO_AUTH_TOKEN"]).compute_signature(url, form)
    r = httpx.post(f"http://{SERVER}/twilio/voice", data=form, headers={"X-Twilio-Signature": signature})
    r.raise_for_status()
    token = re.search(r'name="token" value="([^"]+)"', r.text).group(1)

    pa = pyaudio.PyAudio()
    mic = pa.open(format=pyaudio.paInt16, channels=1, rate=8000, input=True, frames_per_buffer=160)
    speaker = pa.open(format=pyaudio.paInt16, channels=1, rate=8000, output=True)
    queue = asyncio.Queue()

    async with websockets.connect(f"ws://{SERVER}/twilio/stream", max_size=None) as ws:
        await ws.send(json.dumps({"event": "start", "start": {
            "streamSid": "MZtest", "callSid": "CAtest", "customParameters": {"token": token}}}))
        print("Call started. Speak! Ctrl+C to hang up.")

        async def send_mic():
            while True:
                pcm = await asyncio.to_thread(mic.read, 160, exception_on_overflow=False)
                payload = base64.b64encode(pcm_to_mulaw(pcm)).decode()
                await ws.send(json.dumps({"event": "media", "media": {"payload": payload}}))

        async def play():
            while True:
                kind, value = await queue.get()
                if kind == "audio":
                    await asyncio.to_thread(speaker.write, value)
                else:  # mark: everything before it has been played
                    await ws.send(json.dumps({"event": "mark", "mark": {"name": value}}))

        async def receive():
            async for raw in ws:
                m = json.loads(raw)
                if m["event"] == "media":
                    pcm = mulaw_to_pcm(base64.b64decode(m["media"]["payload"]))
                    for i in range(0, len(pcm), 1600):        # 100 ms pieces, so we can stop fast
                        queue.put_nowait(("audio", pcm[i:i + 1600]))
                elif m["event"] == "mark":
                    queue.put_nowait(("mark", m["mark"]["name"]))
                elif m["event"] == "clear":
                    while not queue.empty():
                        queue.get_nowait()
                    print("** bot interrupted **")

        await asyncio.gather(send_mic(), play(), receive())


if __name__ == "__main__":
    asyncio.run(main())