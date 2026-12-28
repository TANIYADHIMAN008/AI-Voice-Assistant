
"""The page is served, /ui-config is safe, and the earlier steps' endpoints still work."""

import re
from pathlib import Path

from conftest import N8nReply

STATIC = Path(__file__).resolve().parents[1] / "web_ui" / "static"


def test_root_redirects_to_the_page(client):
    response = client.get("/", follow_redirects=False)
    assert response.status_code in (302, 307) and response.headers["location"] == "/app/"


def test_page_and_scripts_are_served_with_the_right_content_types(client):
    page = client.get("/app/")
    assert page.status_code == 200 and "Voice Assistant" in page.text and 'type="module"' in page.text

    for name in ("app.js", "ws-client.js", "chat-state.js", "audio-queue.js", "vad.js"):
        response = client.get(f"/app/{name}")
        assert response.status_code == 200, name
        assert response.headers["content-type"].startswith("text/javascript"), name

    assert client.get("/app/style.css").headers["content-type"].startswith("text/css")
    assert client.get("/app/nope.js").status_code == 404


def test_every_element_id_used_by_app_js_exists_in_the_html():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    ids = set(
        re.findall(
            r"\$\('([\w-]+)'\)",
            (STATIC / "app.js").read_text(encoding="utf-8"),
        )
    )
    assert ids and all(f'id="{i}"' in html for i in ids), sorted(
        i for i in ids if f'id="{i}"' not in html
    )


def test_every_import_points_to_a_real_file():
    for script in STATIC.glob("*.js"):
        for target in re.findall(
            r"from '\./([\w.-]+)'",
            script.read_text(encoding="utf-8"),
        ):
            assert (STATIC / target).exists(), f"{script.name} imports missing {target}"


def test_ui_config_for_the_n8n_setup(client):
    config = client.get("/ui-config").json()
    assert config["chat"] == {"engine": "n8n", "configured": True}
    assert config["auth_required"] is False and config["languages"] == ["en", "hi"]
    assert config["stt"]["configured"] is True and config["max_recording_seconds"] == 30


def test_ui_config_without_n8n_reports_the_llm_state(make_client, monkeypatch):
    # Remove all supported LLM credentials so this test checks the
    # unconfigured state independently of the developer's .env file.
    for var in (
        "ANTHROPIC_API_KEY",
        "OPENAI_API_KEY",
        "GEMINI_API_KEY",
        "LLM_PROVIDER",
    ):
        monkeypatch.delenv(var, raising=False)

    from voice_api.config import Settings
    from voice_api.services import Services
    from web_ui.app import create_app
    from n8n_api.app import N8nSettings
    from fastapi.testclient import TestClient

    settings = Settings()
    client = TestClient(
        create_app(
            settings,
            Services(settings),
            n8n_settings=N8nSettings(),
            load_env=False,
        )
    )

    chat = client.get("/ui-config").json()["chat"]
    assert chat["engine"] == "direct"
    assert chat["configured"] is False
    assert "GEMINI_API_KEY" in chat["detail"]


def test_ui_config_never_leaks_the_access_key(make_client):
    client = make_client(access_key="s3cret-value")
    response = client.get("/ui-config")
    assert response.json()["auth_required"] is True and "s3cret-value" not in response.text


def test_earlier_endpoints_still_work(client, fakes):
    fakes.n8n.script = [N8nReply("From n8n.", "none")]
    assert client.get("/health").status_code == 200

    chat = client.post("/chat", json={"message": "hi"}).json()
    assert chat["reply"] == "From n8n." and chat["action"] == "none"

    assert {"/ui-config", "/chat", "/transcribe", "/speak", "/n8n/status"} <= set(
        client.get("/openapi.json").json()["paths"]
    )
