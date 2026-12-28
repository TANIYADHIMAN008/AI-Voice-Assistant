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
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger("phone")

app = FastAPI()
BARGE_IN_FRAMES = 12            # 12 x 20 ms = 240 ms of speech counts as an interruption
tokens = set()                  # one-time passwords for the audio WebSocket


@app.post("/twilio/voice")
async def voice(request: Request):
    """Twilio calls this when the phone rings. We answer with TwiML (XML)."""
    auth_token = os.getenv("TWILIO_AUTH_TOKEN", "")
    base = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")
    form = dict(await request.form())

    # 1. Is this really Twilio?
    signature = request.headers.get("X-Twilio-Signature", "")
    if not auth_token or not RequestValidator(auth_token).validate(f"{base}/twilio/voice", form, signature):
        return Response("Forbidden", status_code=403)

    # 2. Is this caller allowed?
    allowed = [n.strip() for n in os.getenv("PHONE_ALLOWED_CALLERS", "").split(",") if n.strip()]
    if form.get("From") not in allowed:
        return Response("<Response><Reject/></Response>", media_type="application/xml")

    # 3. Connect the call audio to our WebSocket
    token = secrets.token_urlsafe(16)
    tokens.add(token)
    ws_url = base.replace("http", "ws", 1) + "/twilio/stream"
    twiml = (f"<Response><Connect><Stream url={quoteattr(ws_url)}>"
             f"<Parameter name=\"token\" value={quoteattr(token)}/>"
             "</Stream></Connect></Response>")
    return Response(twiml, media_type="application/xml")


class Call:
    """Everything about one phone call."""

    def __init__(self, ws, stream_sid, session_id):
        self.ws, self.stream_sid, self.session_id = ws, stream_sid, session_id
        self.detector = SpeechDetector(threshold=float(os.getenv("PHONE_SPEECH_THRESHOLD", "500")))
        self.task = None        # the reply being prepared
        self.playing = set()    # marks sent but not yet played by Twilio
        self.count = 0

    async def send(self, event, **data):
        await self.ws.send_text(json.dumps({"event": event, "streamSid": self.stream_sid, **data}))

    def busy(self):
        return bool(self.playing) or (self.task is not None and not self.task.done())

    async def say(self, text):
        audio = await asyncio.to_thread(bridge.speak, text)
        self.count += 1
        name = f"reply-{self.count}"
        self.playing.add(name)
        await self.send("media", media={"payload": base64.b64encode(audio).decode()})
        await self.send("mark", mark={"name": name})    # Twilio returns it after playing

    async def answer(self, pcm):
        try:
            text = (await bridge.transcribe(to_wav(pcm))).strip()
            if not text:
                return
            log.info("Caller: %s", text)
            reply = await bridge.chat(text, self.session_id)
            log.info("Bot: %s", reply)
            await self.say(reply)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Could not answer")
            await self.say("Sorry, something went wrong. Please say that again.")

    async def stop_talking(self):
        """BARGE-IN: cancel the reply being made AND flush the audio already sent."""
        if self.task:
            self.task.cancel()
        self.playing.clear()
        await self.send("clear")
        log.info("Interrupted by caller")

    def start(self, coroutine):
        if self.task:
            self.task.cancel()
        self.task = asyncio.create_task(coroutine)

    async def on_audio(self, frame):
        sentence = self.detector.feed(frame)
        if self.busy() and self.detector.speech_run == BARGE_IN_FRAMES:
            await self.stop_talking()
        if sentence:
            self.start(self.answer(sentence))


@app.websocket("/twilio/stream")
async def stream(ws: WebSocket):
    await ws.accept()
    call = None
    try:
        while True:
            message = json.loads(await ws.receive_text())
            event = message.get("event")
            if event == "start":
                start = message["start"]
                token = start.get("customParameters", {}).get("token")
                if token not in tokens:
                    await ws.close(code=1008)
                    return
                tokens.discard(token)
                call = Call(ws, start["streamSid"], f"phone-{start['callSid']}")
                call.start(call.say("Hello! I am your voice assistant. How can I help you?"))
            elif event == "media" and call:
                await call.on_audio(base64.b64decode(message["media"]["payload"]))
            elif event == "mark" and call:
                call.playing.discard(message["mark"]["name"])
            elif event == "stop":
                break
    except WebSocketDisconnect:
        pass
    finally:
        if call and call.task:
            call.task.cancel()