
"""Step 10: phone calls (Twilio Media Streams) with barge-in."""
import asyncio
import base64
import json
import logging
import os
import secrets
from xml.sax.saxutils import quoteattr

from dotenv import load_dotenv
from fastapi import FastAPI, Request, Response, WebSocket, WebSocketDisconnect
from twilio.request_validator import RequestValidator

import bridge
from audio import SpeechDetector, to_wav

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)
log = logging.getLogger("phone")

app = FastAPI()
BARGE_IN_FRAMES = 12
tokens = set()


@app.post("/twilio/voice")
async def voice(request: Request):
    auth_token = os.getenv("TWILIO_AUTH_TOKEN", "")
    base = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")
    form = dict(await request.form())

    signature = request.headers.get("X-Twilio-Signature", "")

    if not auth_token or not RequestValidator(auth_token).validate(
        f"{base}/twilio/voice", form, signature
    ):
        log.warning("Rejected invalid Twilio signature")
        return Response("Forbidden", status_code=403)

    allowed = [
        n.strip()
        for n in os.getenv("PHONE_ALLOWED_CALLERS", "").split(",")
        if n.strip()
    ]

    if form.get("From") not in allowed:
        log.warning("Rejected caller: %s", form.get("From"))
        return Response(
            "<Response><Reject/></Response>",
            media_type="application/xml"
        )

    token = secrets.token_urlsafe(16)
    tokens.add(token)

    ws_url = base.replace("http", "ws", 1) + "/twilio/stream"

    twiml = (
        f"<Response><Connect><Stream url={quoteattr(ws_url)}>"
        f"<Parameter name=\"token\" value={quoteattr(token)} />"
        "</Stream></Connect></Response>"
    )

    log.info("Accepted call from %s", form.get("From"))
    return Response(twiml, media_type="application/xml")


class Call:
    def __init__(self, ws, stream_sid, session_id):
        self.ws = ws
        self.stream_sid = stream_sid
        self.session_id = session_id

        self.detector = SpeechDetector(
            threshold=float(os.getenv("PHONE_SPEECH_THRESHOLD", "500"))
        )

        self.task = None
        self.playing = set()
        self.count = 0

    async def send(self, event, **data):
        await self.ws.send_text(
            json.dumps({
                "event": event,
                "streamSid": self.stream_sid,
                **data
            })
        )

    def busy(self):
        return bool(self.playing) or (
            self.task is not None and not self.task.done()
        )

    async def say(self, text):
        if not text:
            return

        log.info("TTS START: %s", text)

        try:
            audio = await asyncio.to_thread(bridge.speak, text)

            if not audio:
                log.error("TTS returned empty audio")
                return

            log.info("TTS GENERATED: %d bytes", len(audio))

            self.count += 1
            name = f"reply-{self.count}"

            self.playing.add(name)

            await self.send(
                "media",
                media={
                    "payload": base64.b64encode(audio).decode("ascii")
                }
            )

            log.info("AUDIO MEDIA SENT")

            await self.send("mark", mark={"name": name})

            log.info("AUDIO MARK SENT: %s", name)

        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("TTS or audio sending failed")
            raise

    async def answer(self, pcm):
        try:
            log.info("Transcribing caller audio...")

            text = (await bridge.transcribe(to_wav(pcm))).strip()

            if not text:
                log.info("No speech recognized")
                return

            log.info("Caller: %s", text)

            reply = await bridge.chat(text, self.session_id)

            log.info("Bot: %s", reply)

            await self.say(reply)

        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Could not answer caller")

            try:
                await self.say(
                    "Sorry, something went wrong. Please say that again."
                )
            except Exception:
                log.exception("Could not send fallback audio")

    async def stop_talking(self):
        if self.task and not self.task.done():
            self.task.cancel()

        self.playing.clear()

        await self.send("clear")

        log.info("Interrupted by caller")

    def start(self, coroutine):
        if self.task and not self.task.done():
            self.task.cancel()

        self.task = asyncio.create_task(coroutine)

    async def on_audio(self, frame):
        sentence = self.detector.feed(frame)

        if (
            self.busy()
            and self.detector.speech_run == BARGE_IN_FRAMES
        ):
            await self.stop_talking()

        if sentence:
            log.info("Caller audio sentence complete: %d bytes", len(sentence))
            self.start(self.answer(sentence))


@app.websocket("/twilio/stream")
async def stream(ws: WebSocket):
    await ws.accept()

    call = None

    log.info("WebSocket connected")

    try:
        while True:
            message = json.loads(await ws.receive_text())
            event = message.get("event")

            if event == "start":
                start = message["start"]

                token = start.get(
                    "customParameters", {}
                ).get("token")

                if token not in tokens:
                    log.warning("Invalid or expired WebSocket token")
                    await ws.close(code=1008)
                    return

                tokens.discard(token)

                call = Call(
                    ws,
                    start["streamSid"],
                    f"phone-{start['callSid']}"
                )

                log.info("Call started: %s", start["callSid"])

                call.start(
                    call.say(
                        "Hello! I am your voice assistant. How can I help you?"
                    )
                )

            elif event == "media" and call:
                await call.on_audio(
                    base64.b64decode(message["media"]["payload"])
                )

            elif event == "mark" and call:
                name = message.get("mark", {}).get("name")
                if name:
                    call.playing.discard(name)
                    log.info("Playback completed: %s", name)

            elif event == "stop":
                log.info("Call stopped")
                break

    except WebSocketDisconnect:
        log.info("WebSocket disconnected")

    except Exception:
        log.exception("WebSocket processing failed")

    finally:
        if call and call.task and not call.task.done():
            call.task.cancel()
            try:
                await call.task
            except (asyncio.CancelledError, Exception):
                pass

        log.info("Call cleanup complete")
