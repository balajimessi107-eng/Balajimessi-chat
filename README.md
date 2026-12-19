# Personal AI Chatbot

A Python + FastAPI web chatbot with streaming responses, photo/file attachments, persistent SQLite conversation history, optional password protection, and support for Google Gemini, OpenAI (and OpenAI-compatible APIs), Anthropic Claude, and Demo Mode.

## Features

- **Streaming Browser UI**: Token-by-token responses with markdown & code block rendering, copy buttons, stop-generation support, and per-browser conversation history sidebar.
- **Photos & Files**: Attach images, PDFs, and text/code files via the attach button, drag-and-drop, or clipboard paste.
- **Multi-Provider Support**: Works with Google Gemini (`GEMINI_API_KEY`), OpenAI / compatible endpoints (`OPENAI_API_KEY`, `OPENAI_BASE_URL`), Anthropic Claude (`ANTHROPIC_API_KEY`), or Demo Mode without any key.
- **Public Sharing Ready**: Optional `CHATBOT_ACCESS_PASSWORD` login lock plus per-browser `X-Client-Id` chat isolation.

## Local Quick Start

1. Copy `.env.example` to `.env` and add your API key (optional — Demo Mode works out of the box):
   ```powershell
   Copy-Item .env.example .env
   ```
2. Install dependencies and start the server:
   ```powershell
   uv sync
   uv run uvicorn app.main:app --reload
   ```
3. Open http://127.0.0.1:8000 in your browser.

## Deploy to the Cloud (24/7 Public URL)

### Option A: Render (with `render.yaml`)
1. Push this folder to a GitHub repository (`.gitignore` excludes `.env` and `data/`).
2. On [render.com](https://render.com), click **New + → Blueprint** (or **Web Service**), connect your repo, and Render will use `render.yaml` (`pip install -r requirements.txt` and `uvicorn app.main:app --host 0.0.0.0 --port $PORT`).
3. Set `GEMINI_API_KEY` and `CHATBOT_ACCESS_PASSWORD` in Render's Environment Variables.

### Option B: Railway or Google Cloud Run (Docker)
- This repo includes a production `Dockerfile`. Deploy directly from GitHub on **Railway**, or run:
  ```bash
  gcloud run deploy personal-ai-chatbot --source . --allow-unauthenticated
  ```
- Add `CHATBOT_PROVIDER=gemini`, `GEMINI_API_KEY`, `GEMINI_MODEL=gemini-3.5-flash-lite`, and `CHATBOT_ACCESS_PASSWORD` as environment variables.

## Running Tests

```powershell
uv run pytest -v
```
