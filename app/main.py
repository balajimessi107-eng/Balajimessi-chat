"""FastAPI web application for the chatbot."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import mimetypes
import re
import uuid
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import BASE_DIR, Settings, default_model_for, load_settings, resolve_provider
from app.providers import ProviderError, stream_chat
from app.storage import ChatStorage

STATIC_DIR = BASE_DIR / "static"
MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024
MAX_ATTACHMENTS_PER_MESSAGE = 5
SESSION_COOKIE_NAME = "chatbot_session"
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


class LoginRequest(BaseModel):
    password: str = Field(..., min_length=1, max_length=256)


class CreateConversationRequest(BaseModel):
    title: str = Field(default="New Chat", max_length=120)


class AttachmentPayload(BaseModel):
    filename: str = Field(..., min_length=1, max_length=255)
    content_type: str = Field(default="application/octet-stream", max_length=128)
    data_base64: str = Field(..., min_length=1)


class ChatRequest(BaseModel):
    message: str = Field(default="", max_length=32000)
    attachments: list[AttachmentPayload] = Field(
        default_factory=list, max_length=MAX_ATTACHMENTS_PER_MESSAGE
    )
    conversation_id: str | None = None
    provider: str | None = None
    model: str | None = None
    system_prompt: str | None = Field(default=None, max_length=8000)
    api_key: str | None = Field(default=None, max_length=512)


def _sse_event(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _derive_title(message: str, attachments: list[dict] | None = None) -> str:
    cleaned = " ".join(message.strip().split())
    if not cleaned and attachments:
        first_name = attachments[0].get("filename", "Attachment")
        return f"File: {first_name}"[:48]
    if len(cleaned) <= 48:
        return cleaned or "New Chat"
    return cleaned[:45].rstrip() + "..."


def _save_attachments(
    items: list[AttachmentPayload], uploads_dir: Path
) -> list[dict]:
    """Decode base64 attachments, validate size, persist to disk, and return metadata."""
    saved: list[dict] = []
    for item in items:
        raw_b64 = item.data_base64.strip()
        if "," in raw_b64 and raw_b64.startswith("data:"):
            raw_b64 = raw_b64.split(",", 1)[1]
        try:
            raw_bytes = base64.b64decode(raw_b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise HTTPException(
                status_code=422, detail=f"Invalid base64 data for {item.filename}."
            ) from exc

        if len(raw_bytes) > MAX_ATTACHMENT_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"{item.filename} exceeds the 10 MB per-file limit.",
            )

        clean_name = _SAFE_FILENAME_RE.sub("_", Path(item.filename).name).strip("._")
        if not clean_name:
            clean_name = "attachment"
        suffix = Path(clean_name).suffix[:16]
        file_id = uuid.uuid4().hex[:12]
        stored_name = f"{file_id}{suffix}"
        target_path = uploads_dir / stored_name
        target_path.write_bytes(raw_bytes)

        mime = item.content_type.strip().lower()
        if not mime or mime == "application/octet-stream":
            guessed, _ = mimetypes.guess_type(clean_name)
            mime = guessed or "application/octet-stream"

        saved.append(
            {
                "id": file_id,
                "filename": Path(item.filename).name[:160],
                "content_type": mime,
                "size": len(raw_bytes),
                "stored_name": stored_name,
                "url": f"/api/uploads/{stored_name}",
            }
        )
    return saved


def _session_token_for(password: str) -> str:
    key = hashlib.sha256(password.encode("utf-8")).digest()
    return hmac.new(key, b"chatbot_session_v1", hashlib.sha256).hexdigest()


def _is_authenticated(request: Request, settings: Settings) -> bool:
    if not settings.access_password:
        return True
    cookie = request.cookies.get(SESSION_COOKIE_NAME, "")
    if not cookie:
        return False
    expected = _session_token_for(settings.access_password)
    return hmac.compare_digest(cookie, expected)


def _require_auth(request: Request, settings: Settings) -> None:
    if not _is_authenticated(request, settings):
        raise HTTPException(status_code=401, detail="Authentication required.")


def _get_client_id(request: Request) -> str:
    raw = request.headers.get("X-Client-Id", "").strip()
    cleaned = _SAFE_FILENAME_RE.sub("", raw)[:64]
    return cleaned or "default"


def create_app(db_path: Path | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    settings = load_settings()
    storage = ChatStorage(db_path or settings.db_path)

    app = FastAPI(title="Personal AI Chatbot", version="0.1.0")
    app.state.settings = settings
    app.state.storage = storage

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        index_file = STATIC_DIR / "index.html"
        if not index_file.exists():
            raise HTTPException(status_code=404, detail="Frontend assets not found.")
        return FileResponse(index_file)

    @app.get("/api/health")
    async def health(request: Request) -> dict:
        current_settings = load_settings()
        active = resolve_provider(None, current_settings)
        return {
            "status": "ok",
            "auth_required": bool(current_settings.access_password),
            "authenticated": _is_authenticated(request, current_settings),
            "active_provider": active,
            "default_model": default_model_for(active, current_settings),
            "configured_providers": {
                "gemini": bool(current_settings.gemini_api_key),
                "openai": bool(current_settings.openai_api_key),
                "claude": bool(current_settings.anthropic_api_key),
                "demo": True,
            },
            "models": {
                "gemini": current_settings.gemini_model,
                "openai": current_settings.openai_model,
                "claude": current_settings.anthropic_model,
                "demo": "demo-assistant",
            },
            "default_system_prompt": current_settings.system_prompt,
        }

    @app.post("/api/auth/login")
    async def login(body: LoginRequest, response: Response) -> dict:
        current_settings = load_settings()
        if not current_settings.access_password:
            return {"authenticated": True}
        if not hmac.compare_digest(body.password, current_settings.access_password):
            raise HTTPException(status_code=401, detail="Incorrect password.")
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=_session_token_for(current_settings.access_password),
            httponly=True,
            samesite="lax",
            max_age=60 * 60 * 24 * 30,
        )
        return {"authenticated": True}

    @app.post("/api/auth/logout")
    async def logout(response: Response) -> dict:
        response.delete_cookie(key=SESSION_COOKIE_NAME)
        return {"authenticated": False}

    @app.get("/api/conversations")
    async def list_conversations(request: Request) -> dict:
        _require_auth(request, load_settings())
        client_id = _get_client_id(request)
        return {"conversations": storage.list_conversations(client_id=client_id)}

    @app.post("/api/conversations", status_code=201)
    async def create_conversation(
        body: CreateConversationRequest, request: Request
    ) -> dict:
        _require_auth(request, load_settings())
        client_id = _get_client_id(request)
        return storage.create_conversation(title=body.title, client_id=client_id)

    @app.get("/api/conversations/{conversation_id}")
    async def get_conversation(conversation_id: str, request: Request) -> dict:
        _require_auth(request, load_settings())
        client_id = _get_client_id(request)
        conv = storage.get_conversation(conversation_id, client_id=client_id)
        if conv is None:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        return conv

    @app.delete("/api/conversations/{conversation_id}")
    async def delete_conversation(conversation_id: str, request: Request) -> dict:
        _require_auth(request, load_settings())
        client_id = _get_client_id(request)
        deleted = storage.delete_conversation(conversation_id, client_id=client_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        return {"deleted": True, "id": conversation_id}

    @app.get("/api/uploads/{stored_name}", include_in_schema=False)
    async def get_upload(stored_name: str, request: Request) -> FileResponse:
        _require_auth(request, load_settings())
        if "/" in stored_name or "\\" in stored_name or ".." in stored_name:
            raise HTTPException(status_code=400, detail="Invalid file path.")
        file_path = (storage.uploads_dir / stored_name).resolve()
        if file_path.parent != storage.uploads_dir.resolve() or not file_path.is_file():
            raise HTTPException(status_code=404, detail="File not found.")
        media_type, _ = mimetypes.guess_type(file_path.name)
        return FileResponse(file_path, media_type=media_type or "application/octet-stream")

    @app.post("/api/chat")
    async def chat(body: ChatRequest, request: Request) -> StreamingResponse:
        current_settings = load_settings()
        _require_auth(request, current_settings)
        client_id = _get_client_id(request)

        user_text = body.message.strip()
        if not user_text and not body.attachments:
            raise HTTPException(
                status_code=422, detail="Provide a message or at least one attachment."
            )

        saved_attachments = _save_attachments(body.attachments, storage.uploads_dir)

        provider = resolve_provider(body.provider, current_settings, body.api_key)
        model = (body.model or "").strip() or default_model_for(provider, current_settings)
        system_prompt = (
            body.system_prompt.strip()
            if body.system_prompt is not None
            else current_settings.system_prompt
        )

        if body.conversation_id:
            conv = storage.get_conversation(body.conversation_id, client_id=client_id)
            if conv is None:
                raise HTTPException(status_code=404, detail="Conversation not found.")
        else:
            conv = storage.create_conversation(
                title=_derive_title(user_text, saved_attachments),
                client_id=client_id,
            )
            conv["messages"] = []

        if conv["title"] == "New Chat" and not conv["messages"]:
            new_title = _derive_title(user_text, saved_attachments)
            storage.update_title(conv["id"], new_title)
            conv["title"] = new_title

        storage.add_message(
            conv["id"], "user", user_text, attachments=saved_attachments
        )
        history = []
        for m in conv["messages"]:
            entry: dict = {"role": m["role"], "content": m["content"]}
            if m.get("attachments"):
                entry["attachments"] = m["attachments"]
            history.append(entry)
        current_entry: dict = {"role": "user", "content": user_text}
        if saved_attachments:
            current_entry["attachments"] = saved_attachments
        history.append(current_entry)

        async def event_stream() -> AsyncIterator[str]:
            yield _sse_event(
                "meta",
                {
                    "conversation_id": conv["id"],
                    "title": conv["title"],
                    "provider": provider,
                    "model": model,
                    "attachments": saved_attachments,
                },
            )
            chunks: list[str] = []
            try:
                async for delta in stream_chat(
                    provider=provider,
                    model=model,
                    messages=history,
                    system_prompt=system_prompt,
                    settings=current_settings,
                    api_key_override=body.api_key,
                    uploads_dir=storage.uploads_dir,
                ):
                    chunks.append(delta)
                    yield _sse_event("delta", {"text": delta})
            except ProviderError as exc:
                yield _sse_event("error", {"detail": exc.message, "status_code": exc.status_code})
                return
            except Exception as exc:  # pragma: no cover - defensive fallback
                yield _sse_event("error", {"detail": str(exc), "status_code": 500})
                return

            full_reply = "".join(chunks).strip()
            if full_reply:
                storage.add_message(conv["id"], "assistant", full_reply)
            yield _sse_event(
                "done",
                {"conversation_id": conv["id"], "title": conv["title"]},
            )

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    return app


app = create_app()
