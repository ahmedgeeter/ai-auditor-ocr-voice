# Meridian

[![CI](https://github.com/ahmedgeeter/ai-auditor-ocr-voice/actions/workflows/ci.yml/badge.svg)](https://github.com/ahmedgeeter/ai-auditor-ocr-voice/actions/workflows/ci.yml)

Reads invoices, contracts, IDs, statements and drawings with a vision-language model, returns structured results, and answers spoken or typed questions about the document in Arabic and English. This is an independent project and a deployed demo: it has no user accounts, and its output needs human review.

**[Open the demo](https://ai-auditor-ocr-voice.vercel.app)**

## Problem

A language model can describe a document fluently and still return a field in the wrong shape, or a report about a page it could not read. Meridian checks every model reply against a schema and reports an error when it does not fit, instead of filling in the gaps.

## Architecture

```mermaid
flowchart LR
    U[Browser] -->|file| A[FastAPI /api/audit]
    U -->|voice| T[FastAPI /api/voice]
    A --> C[File type check, PDF text and images]
    C --> V[Qwen vision model on Groq]
    V --> P[Pydantic validation]
    P -->|valid| R[Audit report]
    P -->|invalid| E[Error]
    T --> W[Whisper transcription]
    W --> G[GPT-OSS chat with the report as context]
    G --> U
    R --> U
```

The same backend runs in Docker behind nginx, or as a Vercel function on the same address as the frontend.

- **Voice.** The browser measures speech energy with the Web Audio API and sends the recording after 3 seconds of silence.
- **Fallback.** Chat uses `openai/gpt-oss-20b`, then `openai/gpt-oss-120b` when the first is rate limited or missing. Document audits use `qwen/qwen3.8-27b` and are retried once.
- **Upload checks.** File types are read from the file content, not from the name. Uploads are limited to 25 MB and requests to 60 per minute per client.
- **Keys.** The browser only calls `/api`. CI fails if a Groq key appears in the built frontend.

## API

Interactive docs are at `/docs`.

| Method | Endpoint | Description | Request Format | Response Model |
| :--- | :--- | :--- | :--- | :--- |
| `POST` | `/api/audit/document` | Audit a document | `multipart/form-data` | `AuditResponse` |
| `POST` | `/api/voice/transcribe` | Bilingual speech transcription (Whisper V3) | `multipart/form-data` | `TranscriptionResponse` |
| `POST` | `/api/voice/chat` | Grounded contextual document Q&A | `application/json` | `ChatResponse` |
| `POST` | `/api/voice/suggestions` | Grounded follow-up question generation | `application/json` | `SuggestionResponse` |
| `GET` | `/api/health` | Liveness health probe | None | `{"status": "online"}` |
| `GET` | `/api/health/ready` | Inference provider readiness probe | None | `{"status": "ready"}` |

## Tech stack

- **Backend:** Python 3.11, FastAPI, Pydantic v2, pypdf, Pillow
- **Frontend:** React 18, TypeScript, Vite, Tailwind CSS, pdfjs-dist
- **Models, all on Groq:** Qwen 3.8 27B, GPT-OSS 20B and 120B, Whisper Large V3
- **Delivery:** Docker Compose, GitHub Actions, Vercel

## Run it

```bash
git clone https://github.com/ahmedgeeter/ai-auditor-ocr-voice.git
cd ai-auditor-ocr-voice
echo "GROQ_API_KEY=your_groq_api_key" > .env
docker compose up --build
```

Open `http://localhost:3000`. The API docs are at `http://localhost:8000/docs`.

Without Docker, start the backend and the frontend in two terminals:

```bash
cd backend
pip install -r requirements.txt
cp .env.example .env   # add GROQ_API_KEY
uvicorn app.main:app --reload --port 8000
```

```bash
cd frontend
npm install
npm run dev
```

## Tests

```bash
cd backend
pip install -r requirements-dev.txt
python -m pytest
```

The tests replace the model with a fake client, so they need no API key.

## Limitations

- Extraction accuracy has not been measured. A valid schema does not mean the values are right.
- Only the first 8,000 characters of a PDF's text go to the model.
- On Vercel, a file over 4 MB is sent as an image of its first page.
- The rate limiter is kept in memory, so each server instance counts separately.

## Next

1. Build a labelled set of invoices and measure accuracy for each field.
2. Split long documents instead of cutting the text.
3. Show where on the page each value was found.
