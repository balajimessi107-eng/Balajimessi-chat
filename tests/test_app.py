"""Tests for the FastAPI chatbot backend and streaming providers."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """Create a TestClient backed by an isolated temporary SQLite database."""
    monkeypatch.setenv("CHATBOT_ENV_FILE", str(tmp_path / ".env"))
    monkeypatch.setenv("CHATBOT_PROVIDER", "auto")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("CHATBOT_ACCESS_PASSWORD", raising=False)
    monkeypatch.setenv("CHATBOT_DB_PATH", str(tmp_path / "test.db"))
    app = create_app(db_path=tmp_path / "test.db")
    return TestClient(app)


def _parse_sse(raw_text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for frame in raw_text.strip().split("\n\n"):
        if not frame.strip():
            continue
        event_name = "message"
        data_raw = ""
        for line in frame.split("\n"):
            if line.startswith("event:"):
                event_name = line[6:].strip()
            elif line.startswith("data:"):
                data_raw += line[5:].strip()
        if data_raw:
            events.append((event_name, json.loads(data_raw)))
    return events


def test_index_serves_html(client: TestClient) -> None:
    resp = client.get("/")
    assert resp.status_code == 200
    assert "Personal AI Chatbot" in resp.text


def test_health_defaults_to_demo_without_keys(client: TestClient) -> None:
    resp = client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["active_provider"] == "demo"
    assert data["configured_providers"]["demo"] is True


def test_conversation_crud(client: TestClient) -> None:
    created = client.post("/api/conversations", json={"title": "Test Thread"})
    assert created.status_code == 201
    conv_id = created.json()["id"]

    listed = client.get("/api/conversations")
    assert listed.status_code == 200
    assert [c["id"] for c in listed.json()["conversations"]] == [conv_id]

    fetched = client.get(f"/api/conversations/{conv_id}")
    assert fetched.status_code == 200
    assert fetched.json()["messages"] == []

    deleted = client.delete(f"/api/conversations/{conv_id}")
    assert deleted.status_code == 200
    assert client.get(f"/api/conversations/{conv_id}").status_code == 404


def test_chat_demo_streams_and_persists_history(client: TestClient) -> None:
    resp = client.post("/api/chat", json={"message": "Hello chatbot!"})
    assert resp.status_code == 200

    events = _parse_sse(resp.text)
    names = [name for name, _ in events]
    assert names[0] == "meta"
    assert "delta" in names
    assert names[-1] == "done"

    conv_id = events[0][1]["conversation_id"]
    conv = client.get(f"/api/conversations/{conv_id}").json()
    assert conv["title"] == "Hello chatbot!"
    assert len(conv["messages"]) == 2
    assert conv["messages"][0]["role"] == "user"
    assert conv["messages"][0]["content"] == "Hello chatbot!"
    assert conv["messages"][1]["role"] == "assistant"
    assert "Demo Mode" in conv["messages"][1]["content"]


def test_chat_rejects_blank_message(client: TestClient) -> None:
    resp = client.post("/api/chat", json={"message": "   "})
    assert resp.status_code == 422


def test_chat_uses_mocked_gemini_stream(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: dict = {}

    async def fake_stream_gemini(messages, system_prompt, model, api_key):
        captured["messages"] = messages
        captured["system_prompt"] = system_prompt
        captured["model"] = model
        captured["api_key"] = api_key
        yield "Hi from "
        yield "Gemini!"

    monkeypatch.setattr("app.providers.stream_gemini", fake_stream_gemini)

    resp = client.post(
        "/api/chat",
        json={
            "message": "Ping",
            "provider": "gemini",
            "model": "gemini-3.5-flash-lite",
            "system_prompt": "Be brief.",
            "api_key": "test-gemini-key",
        },
    )
    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    deltas = "".join(data["text"] for name, data in events if name == "delta")
    assert deltas == "Hi from Gemini!"
    assert captured["model"] == "gemini-3.5-flash-lite"
    assert captured["system_prompt"] == "Be brief."
    assert captured["api_key"] == "test-gemini-key"
    assert captured["messages"] == [{"role": "user", "content": "Ping"}]


def test_chat_uses_mocked_claude_stream(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: dict = {}

    async def fake_stream_claude(messages, system_prompt, model, api_key):
        captured["messages"] = messages
        captured["system_prompt"] = system_prompt
        captured["model"] = model
        captured["api_key"] = api_key
        yield "Hello from "
        yield "Claude!"

    monkeypatch.setattr("app.providers.stream_claude", fake_stream_claude)

    resp = client.post(
        "/api/chat",
        json={
            "message": "Ping",
            "api_key": "sk-ant-test-key",
        },
    )
    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    assert events[0][1]["provider"] == "claude"
    deltas = "".join(data["text"] for name, data in events if name == "delta")
    assert deltas == "Hello from Claude!"
    assert captured["model"] == "claude-sonnet-4-20250514"
    assert captured["api_key"] == "sk-ant-test-key"
    assert captured["messages"] == [{"role": "user", "content": "Ping"}]


def test_chat_with_photo_and_file_attachments(client: TestClient) -> None:
    import base64

    png_bytes = b"\x89PNG\r\n\x1a\nfake-png"
    txt_bytes = b"hello from text file"

    resp = client.post(
        "/api/chat",
        json={
            "message": "",
            "attachments": [
                {
                    "filename": "photo.png",
                    "content_type": "image/png",
                    "data_base64": base64.b64encode(png_bytes).decode("ascii"),
                },
                {
                    "filename": "notes.txt",
                    "content_type": "text/plain",
                    "data_base64": base64.b64encode(txt_bytes).decode("ascii"),
                },
            ],
        },
    )
    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    meta = events[0][1]
    assert len(meta["attachments"]) == 2
    photo_url = meta["attachments"][0]["url"]

    img_resp = client.get(photo_url)
    assert img_resp.status_code == 200
    assert img_resp.content == png_bytes

    conv_id = meta["conversation_id"]
    conv = client.get(f"/api/conversations/{conv_id}").json()
    assert conv["title"] == "File: photo.png"
    assert len(conv["messages"][0]["attachments"]) == 2
    assert "photo.png" in conv["messages"][1]["content"]

    assert client.delete(f"/api/conversations/{conv_id}").status_code == 200
    assert client.get(photo_url).status_code == 404


def test_gemini_parts_include_inline_image_and_decoded_text(tmp_path: Path) -> None:
    from app.providers import _build_gemini_parts, _current_uploads_dir

    (tmp_path / "pic.png").write_bytes(b"pngdata")
    (tmp_path / "code.py").write_bytes(b"print('hi')")

    token = _current_uploads_dir.set(tmp_path)
    try:
        parts = _build_gemini_parts(
            {
                "role": "user",
                "content": "Check these",
                "attachments": [
                    {
                        "filename": "pic.png",
                        "content_type": "image/png",
                        "stored_name": "pic.png",
                    },
                    {
                        "filename": "code.py",
                        "content_type": "text/x-python",
                        "stored_name": "code.py",
                    },
                ],
            }
        )
    finally:
        _current_uploads_dir.reset(token)

    assert parts[0] == {"text": "Check these"}
    assert parts[1]["inline_data"]["mime_type"] == "image/png"
    assert "[Attached file: code.py]" in parts[2]["text"]
    assert "print('hi')" in parts[2]["text"]


def test_access_password_protects_api_routes(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CHATBOT_ACCESS_PASSWORD", "secret-pass")

    health = client.get("/api/health").json()
    assert health["auth_required"] is True
    assert health["authenticated"] is False

    assert client.get("/api/conversations").status_code == 401
    assert client.post("/api/chat", json={"message": "hi"}).status_code == 401
    assert (
        client.post("/api/auth/login", json={"password": "wrong"}).status_code == 401
    )

    login_resp = client.post("/api/auth/login", json={"password": "secret-pass"})
    assert login_resp.status_code == 200
    assert login_resp.json()["authenticated"] is True

    assert client.get("/api/conversations").status_code == 200
    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/api/conversations").status_code == 401


def test_client_id_isolates_conversations(client: TestClient) -> None:
    alice = {"X-Client-Id": "browser-alice"}
    bob = {"X-Client-Id": "browser-bob"}

    created = client.post(
        "/api/conversations", json={"title": "Alice Secret"}, headers=alice
    )
    assert created.status_code == 201
    conv_id = created.json()["id"]

    alice_list = client.get("/api/conversations", headers=alice).json()["conversations"]
    bob_list = client.get("/api/conversations", headers=bob).json()["conversations"]
    assert [c["id"] for c in alice_list] == [conv_id]
    assert bob_list == []

    assert client.get(f"/api/conversations/{conv_id}", headers=bob).status_code == 404
    assert client.delete(f"/api/conversations/{conv_id}", headers=bob).status_code == 404
