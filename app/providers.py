"""Streaming LLM provider clients (Gemini, OpenAI-compatible, and Demo)."""

from __future__ import annotations

import asyncio
import base64
import contextvars
import json
from pathlib import Path
from typing import AsyncIterator

import httpx

from app.config import Settings

_current_uploads_dir: contextvars.ContextVar[Path | None] = contextvars.ContextVar(
    "_current_uploads_dir", default=None
)

_IMAGE_MIMES = {"image/png", "image/jpeg", "image/webp", "image/gif"}
_TEXT_EXTENSIONS = {
    ".txt",
    ".md",
    ".py",
    ".js",
    ".ts",
    ".tsx",
    ".jsx",
    ".json",
    ".csv",
    ".html",
    ".css",
    ".xml",
    ".yaml",
    ".yml",
    ".toml",
    ".ini",
    ".cfg",
    ".log",
    ".sql",
    ".sh",
    ".ps1",
    ".java",
    ".c",
    ".cpp",
    ".h",
    ".go",
    ".rs",
}
_TEXT_MIMES = {
    "application/json",
    "application/xml",
    "application/javascript",
    "application/x-yaml",
}


def _read_attachment_bytes(att: dict) -> bytes | None:
    uploads_dir = _current_uploads_dir.get()
    stored_name = att.get("stored_name")
    if not uploads_dir or not stored_name:
        return None
    path = uploads_dir / Path(stored_name).name
    if not path.is_file():
        return None
    return path.read_bytes()


def _is_text_attachment(filename: str, content_type: str) -> bool:
    if content_type.startswith("text/") or content_type in _TEXT_MIMES:
        return True
    return Path(filename).suffix.lower() in _TEXT_EXTENSIONS


def _decode_text_attachment(filename: str, raw_bytes: bytes) -> str:
    text = raw_bytes.decode("utf-8", errors="replace")
    if len(text) > 100_000:
        text = text[:100_000] + "\n... [truncated]"
    return f"[Attached file: {filename}]\n```\n{text}\n```"


def _build_gemini_parts(msg: dict) -> list[dict]:
    parts: list[dict] = []
    text = msg.get("content") or ""
    if text:
        parts.append({"text": text})
    for att in msg.get("attachments", []):
        raw_bytes = _read_attachment_bytes(att)
        if raw_bytes is None:
            continue
        mime = att.get("content_type", "application/octet-stream")
        filename = att.get("filename", "file")
        if mime in _IMAGE_MIMES or mime == "application/pdf":
            parts.append(
                {
                    "inline_data": {
                        "mime_type": mime,
                        "data": base64.b64encode(raw_bytes).decode("ascii"),
                    }
                }
            )
        elif _is_text_attachment(filename, mime):
            parts.append({"text": _decode_text_attachment(filename, raw_bytes)})
        else:
            parts.append(
                {
                    "text": f"[Attached binary file: {filename} ({mime}, {len(raw_bytes)} bytes)]"
                }
            )
    if not parts:
        parts.append({"text": "Please review the attached file(s)."})
    return parts


def _build_openai_content(msg: dict) -> str | list[dict]:
    attachments = msg.get("attachments") or []
    if not attachments:
        return msg.get("content") or ""
    parts: list[dict] = []
    if msg.get("content"):
        parts.append({"type": "text", "text": msg["content"]})
    for att in attachments:
        raw_bytes = _read_attachment_bytes(att)
        if raw_bytes is None:
            continue
        mime = att.get("content_type", "application/octet-stream")
        filename = att.get("filename", "file")
        if mime in _IMAGE_MIMES:
            b64 = base64.b64encode(raw_bytes).decode("ascii")
            parts.append(
                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}
            )
        elif _is_text_attachment(filename, mime):
            parts.append({"type": "text", "text": _decode_text_attachment(filename, raw_bytes)})
        else:
            parts.append(
                {
                    "type": "text",
                    "text": f"[Attached binary file: {filename} ({mime}, {len(raw_bytes)} bytes)]",
                }
            )
    return parts or (msg.get("content") or "")


def _build_claude_content(msg: dict) -> str | list[dict]:
    attachments = msg.get("attachments") or []
    if not attachments:
        return msg.get("content") or ""
    blocks: list[dict] = []
    for att in attachments:
        raw_bytes = _read_attachment_bytes(att)
        if raw_bytes is None:
            continue
        mime = att.get("content_type", "application/octet-stream")
        filename = att.get("filename", "file")
        if mime in _IMAGE_MIMES:
            blocks.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": mime,
                        "data": base64.b64encode(raw_bytes).decode("ascii"),
                    },
                }
            )
        elif mime == "application/pdf":
            blocks.append(
                {
                    "type": "document",
                    "source": {
                        "type": "base64",
                        "media_type": "application/pdf",
                        "data": base64.b64encode(raw_bytes).decode("ascii"),
                    },
                }
            )
        elif _is_text_attachment(filename, mime):
            blocks.append({"type": "text", "text": _decode_text_attachment(filename, raw_bytes)})
        else:
            blocks.append(
                {
                    "type": "text",
                    "text": f"[Attached binary file: {filename} ({mime}, {len(raw_bytes)} bytes)]",
                }
            )
    if msg.get("content"):
        blocks.append({"type": "text", "text": msg["content"]})
    return blocks or (msg.get("content") or "")


class ProviderError(Exception):
    """Raised when an upstream LLM provider returns an error or invalid configuration."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def _extract_error_message(raw_body: bytes) -> str:
    """Extract a readable error string from an upstream JSON or text error payload."""
    text = raw_body.decode("utf-8", errors="replace").strip()
    if not text:
        return "Empty error response from upstream provider."
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return text[:400]
    if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
        return str(payload["error"].get("message") or text[:400])
    return text[:400]


async def stream_gemini(
    messages: list[dict],
    system_prompt: str,
    model: str,
    api_key: str,
) -> AsyncIterator[str]:
    """Stream text chunks from the Google Gemini REST API (`streamGenerateContent`)."""
    if not api_key:
        raise ProviderError(
            400,
            "GEMINI_API_KEY is not set. Add it to .env or enter an API key in Settings.",
        )

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent"
    contents = [
        {
            "role": "model" if msg["role"] == "assistant" else "user",
            "parts": _build_gemini_parts(msg),
        }
        for msg in messages
    ]
    payload: dict = {"contents": contents}
    if system_prompt:
        payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}

    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": api_key,
    }

    async with httpx.AsyncClient(timeout=httpx.Timeout(90.0, connect=15.0)) as client:
        async with client.stream(
            "POST", url, params={"alt": "sse"}, headers=headers, json=payload
        ) as resp:
            if resp.status_code >= 400:
                body = await resp.aread()
                raise ProviderError(resp.status_code, _extract_error_message(body))

            async for line in resp.aiter_lines():
                if not line.startswith("data:"):
                    continue
                raw = line[5:].strip()
                if not raw or raw == "[DONE]":
                    continue
                chunk = json.loads(raw)
                for candidate in chunk.get("candidates", []):
                    parts = candidate.get("content", {}).get("parts", [])
                    for part in parts:
                        text = part.get("text")
                        if text:
                            yield text


async def stream_openai(
    messages: list[dict],
    system_prompt: str,
    model: str,
    api_key: str,
    base_url: str,
) -> AsyncIterator[str]:
    """Stream text chunks from an OpenAI or OpenAI-compatible `/chat/completions` endpoint."""
    if not api_key:
        raise ProviderError(
            400,
            "OPENAI_API_KEY is not set. Add it to .env or enter an API key in Settings.",
        )

    url = f"{base_url.rstrip('/')}/chat/completions"
    formatted: list[dict] = []
    if system_prompt:
        formatted.append({"role": "system", "content": system_prompt})
    formatted.extend(
        {"role": m["role"], "content": _build_openai_content(m)} for m in messages
    )

    payload = {
        "model": model,
        "messages": formatted,
        "stream": True,
    }
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }

    async with httpx.AsyncClient(timeout=httpx.Timeout(90.0, connect=15.0)) as client:
        async with client.stream("POST", url, headers=headers, json=payload) as resp:
            if resp.status_code >= 400:
                body = await resp.aread()
                raise ProviderError(resp.status_code, _extract_error_message(body))

            async for line in resp.aiter_lines():
                if not line.startswith("data:"):
                    continue
                raw = line[5:].strip()
                if not raw or raw == "[DONE]":
                    continue
                chunk = json.loads(raw)
                for choice in chunk.get("choices", []):
                    delta = choice.get("delta", {})
                    text = delta.get("content")
                    if text:
                        yield text


async def stream_claude(
    messages: list[dict],
    system_prompt: str,
    model: str,
    api_key: str,
) -> AsyncIterator[str]:
    """Stream text chunks from the Anthropic Messages API (`v1/messages`)."""
    if not api_key:
        raise ProviderError(
            400,
            "ANTHROPIC_API_KEY is not set. Add it to .env or enter an API key in Settings.",
        )

    url = "https://api.anthropic.com/v1/messages"
    payload: dict = {
        "model": model,
        "max_tokens": 4096,
        "stream": True,
        "messages": [
            {"role": m["role"], "content": _build_claude_content(m)} for m in messages
        ],
    }
    if system_prompt:
        payload["system"] = system_prompt

    headers = {
        "Content-Type": "application/json",
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
    }

    async with httpx.AsyncClient(timeout=httpx.Timeout(90.0, connect=15.0)) as client:
        async with client.stream("POST", url, headers=headers, json=payload) as resp:
            if resp.status_code >= 400:
                body = await resp.aread()
                raise ProviderError(resp.status_code, _extract_error_message(body))

            async for line in resp.aiter_lines():
                if not line.startswith("data:"):
                    continue
                raw = line[5:].strip()
                if not raw:
                    continue
                chunk = json.loads(raw)
                if chunk.get("type") == "content_block_delta":
                    delta = chunk.get("delta", {})
                    if delta.get("type") == "text_delta" and delta.get("text"):
                        yield delta["text"]


async def stream_demo(messages: list[dict]) -> AsyncIterator[str]:
    """Stream a local demo reply when no external LLM API key is configured."""
    last_msg = next(
        (m for m in reversed(messages) if m["role"] == "user"),
        {},
    )
    last_user = last_msg.get("content", "")
    att_names = [a.get("filename", "file") for a in last_msg.get("attachments", [])]
    att_note = f"\nAttached files/photos: {', '.join(f'`{n}`' for n in att_names)}\n" if att_names else ""
    reply = (
        "**Demo Mode** (no LLM API key configured yet)\n\n"
        f"You asked: `{last_user or '(attachment only)'}`\n"
        f"{att_note}\n"
        "Your FastAPI backend, streaming SSE pipeline, and SQLite conversation history are all "
        "working! To connect a real model:\n"
        "1. Copy `.env.example` to `.env` and add `GEMINI_API_KEY`, `OPENAI_API_KEY`, or `ANTHROPIC_API_KEY`, **or**\n"
        "2. Click **Settings** in the top bar to test a key for this session."
    )
    for token in reply.split(" "):
        yield token + " "
        await asyncio.sleep(0.015)


async def stream_chat(
    *,
    provider: str,
    model: str,
    messages: list[dict],
    system_prompt: str,
    settings: Settings,
    api_key_override: str | None = None,
    uploads_dir: Path | None = None,
) -> AsyncIterator[str]:
    """Dispatch streaming chat completion to the selected provider."""
    token = _current_uploads_dir.set(uploads_dir)
    try:
        if provider == "gemini":
            key = (api_key_override or settings.gemini_api_key).strip()
            async for chunk in stream_gemini(messages, system_prompt, model, key):
                yield chunk
            return

        if provider == "openai":
            key = (api_key_override or settings.openai_api_key).strip()
            async for chunk in stream_openai(
                messages, system_prompt, model, key, settings.openai_base_url
            ):
                yield chunk
            return

        if provider == "claude":
            key = (api_key_override or settings.anthropic_api_key).strip()
            async for chunk in stream_claude(messages, system_prompt, model, key):
                yield chunk
            return

        if provider == "demo":
            async for chunk in stream_demo(messages):
                yield chunk
            return

        raise ProviderError(400, f"Unsupported provider: {provider}")
    finally:
        _current_uploads_dir.reset(token)
