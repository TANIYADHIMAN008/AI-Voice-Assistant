"""Creates postman_collection.json (import it in Postman).   Run:  python make_postman_collection.py"""
import json


def request(name, method, path, body=None, form=None, tests=None, desc=""):
    item = {"name": name, "request": {
        "method": method, "header": [], "description": desc,
        "url": {"raw": "{{baseUrl}}" + path, "host": ["{{baseUrl}}"], "path": [p for p in path.strip("/").split("/") if p]}}}
    if body is not None:
        item["request"]["header"].append({"key": "Content-Type", "value": "application/json"})
        item["request"]["body"] = {"mode": "raw", "raw": json.dumps(body, indent=2, ensure_ascii=False),
                                   "options": {"raw": {"language": "json"}}}
    if form is not None:
        item["request"]["body"] = {"mode": "formdata", "formdata": form}
    if tests:
        item["event"] = [{"listen": "test", "script": {"type": "text/javascript", "exec": tests}}]
    return item


ITEMS = [
    request("1. Health", "GET", "/health", tests=["pm.test('status 200', () => pm.response.to.have.status(200));"],
            desc="Open to everyone. Shows which providers are configured."),
    request("2. Chat - first message (new session)", "POST", "/chat", {"message": "What is the capital of France?"},
            tests=["pm.test('status 200', () => pm.response.to.have.status(200));",
                   "pm.collectionVariables.set('sessionId', pm.response.json().session_id);"],
            desc="Starts a conversation and saves the returned session_id in the collection variable {{sessionId}}."),
    request("3. Chat - follow-up (uses memory)", "POST", "/chat",
            {"message": "And what is its population?", "session_id": "{{sessionId}}"},
            tests=["pm.test('remembers earlier turns', () => pm.expect(pm.response.json().messages_in_memory).to.be.above(2));"],
            desc="'its' only makes sense if the assistant remembers the first question."),
    request("4. What does the assistant remember?", "GET", "/sessions/{{sessionId}}"),
    request("5. Transcribe (upload a WAV)", "POST", "/transcribe",
            form=[{"key": "file", "type": "file", "src": []}, {"key": "language", "value": "en", "type": "text"},
                  {"key": "provider", "value": "auto", "type": "text", "disabled": True}],
            desc="Pick an audio file in the 'file' row. WAV always works; mp3/webm need ffmpeg on the server."),
    request("6. Speak (text to audio)", "POST", "/speak", {"text": "Hello! How can I help you today?"},
            desc="Use 'Send and Download' to save the returned audio."),
    request("7. Forget the conversation", "DELETE", "/sessions/{{sessionId}}",
            tests=["pm.test('status 204', () => pm.response.to.have.status(204));"]),
    request("8. Error demo - blank message", "POST", "/chat", {"message": "   "},
            tests=["pm.test('standard error shape', () => pm.expect(pm.response.json().error).to.have.keys('code','message','request_id'));"],
            desc="Every error has the same JSON shape."),
]

COLLECTION = {
    "info": {"name": "Voice Assistant API (step 7)",
             "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
             "description": "Import this file in Postman. Start the server first:  uvicorn voice_api.main:app --port 8000"},
    "auth": {"type": "apikey", "apikey": [{"key": "key", "value": "X-API-Key", "type": "string"},
                                           {"key": "value", "value": "{{apiKey}}", "type": "string"},
                                           {"key": "in", "value": "header", "type": "string"}]},
    "variable": [{"key": "baseUrl", "value": "http://localhost:8000"}, {"key": "sessionId", "value": ""},
                 {"key": "apiKey", "value": ""}],
    "item": ITEMS,
}

if __name__ == "__main__":
    with open("postman_collection.json", "w", encoding="utf-8") as fh:
        json.dump(COLLECTION, fh, indent=2, ensure_ascii=False)
    print(f"Wrote postman_collection.json ({len(ITEMS)} requests)")