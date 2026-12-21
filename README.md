# Meridian | Document Intelligence & Voice Assistant

[![Live Demo](https://img.shields.io/badge/Live_Demo-Vercel-black?style=for-the-badge&logo=vercel&logoColor=white)](https://ai-auditor-ocr-voice.vercel.app)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![React](https://img.shields.io/badge/React_18-20232A?style=for-the-badge&logo=react&logoColor=61DAFB)](https://react.dev)
[![TypeScript](https://img.shields.io/badge/TypeScript-007ACC?style=for-the-badge&logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![Pydantic v2](https://img.shields.io/badge/Pydantic_v2-E92063?style=for-the-badge&logo=pydantic&logoColor=white)](https://docs.pydantic.dev/)
[![Groq LPU](https://img.shields.io/badge/Groq_LPU_Inference-F05032?style=for-the-badge&logo=groq&logoColor=white)](https://groq.com)
[![Docker](https://img.shields.io/badge/Docker_Ready-2496ED?style=for-the-badge&logo=docker&logoColor=white)](https://www.docker.com/)
[![CI](https://github.com/ahmedgeeter/ai-auditor-ocr-voice/actions/workflows/ci.yml/badge.svg)](https://github.com/ahmedgeeter/ai-auditor-ocr-voice/actions/workflows/ci.yml)

> **Live demo**: [https://ai-auditor-ocr-voice.vercel.app](https://ai-auditor-ocr-voice.vercel.app)  
> **API Documentation**: [Swagger UI (`/docs`)](http://localhost:8000/docs) · [ReDoc (`/redoc`)](http://localhost:8000/redoc)

---

## Executive Overview

**Meridian** is an independent project that audits documents with vision and language models. It extracts structured data from invoices, contracts, IDs, bank statements and resumes, validates it against **Pydantic v2 schemas**, and answers spoken questions about the document in **Arabic and English**, using browser-side **Voice Activity Detection (VAD)**. It is a demo: it has no user accounts, and its output needs human review.

---

## 1. System Architecture

The same FastAPI backend runs in two ways:
1. **Docker Compose**: the FastAPI backend with sliding-window rate limiting, magic-byte MIME validation, behind an nginx container that serves the frontend.
2. **Vercel**: the backend runs as a Python serverless function on the same origin as the frontend (`/api`).

```mermaid
flowchart TB
    subgraph Client["Client Presentation Layer (React 18 + TypeScript + Vite)"]
        UI["Forensic Auditor Workspace"]
        VoiceHub["Voice Assistant"]
        VAD["Web Audio API Voice Activity Detector (3s Silence Sensor)"]
        PDFRenderer["Multi-Page Canvas Pagination (pdfjs-dist)"]
        APIClient["API Client (lib/api.ts)"]
    end

    subgraph Gateway["Backend (FastAPI on Docker or Vercel)"]
        CORS["Strict Origin & Security Headers Guard"]
        RateLimit["Sliding-Window Rate Limiter (60 req/min)"]
        MagicBytes["Magic-Byte File Header Inspector"]
        AuditRouter["POST /api/audit/document"]
        VoiceRouter["POST /api/voice/transcribe"]
        ChatRouter["POST /api/voice/chat"]
        SuggestRouter["POST /api/voice/suggestions"]
        HealthProbes["GET /api/health (Liveness / Readiness)"]
    end

    subgraph IntelligenceEngine["Multi-Model Neural Inference (Groq LPUs)"]
        PDFEngine["Multi-Page Layout & Image Extraction (pypdf)"]
        VisionLLM["Qwen 3.8 27B (page text and images)"]
        FastChat["GPT-OSS 20B (chat and suggestions, 120B as fallback)"]
        WhisperASR["Whisper-Large-V3 (Bilingual Transcription)"]
        SchemaValidator["Pydantic v2 Strict JSON Schema Enforcer"]
    end

    UI --> APIClient
    VoiceHub --> VAD
    VAD --> APIClient
    PDFRenderer --> APIClient
    APIClient --> Gateway

    AuditRouter --> MagicBytes --> PDFEngine
    PDFEngine --> VisionLLM
    VisionLLM --> SchemaValidator
    SchemaValidator --> AuditRouter

    VoiceRouter --> WhisperASR
    ChatRouter --> FastChat
    SuggestRouter --> FastChat
```

---

## 2. Key Engineering Highlights

### 🎙️ Intelligent Voice Activity Detection (VAD) & Silence Sensor
* **Zero-Touch Vocal Interaction**: Built with the **Web Audio API (`AudioContext` + `AnalyserNode`)**, the voice hub monitors speech energy in real time.
* **3-Second Auto-Send Sensor**: Once the user begins speaking, if 3 continuous seconds of silence are detected, the system automatically finalizes the audio, stops recording tracks, and dispatches the query to the AI reasoning engine.
* **Interactive Live Countdown**: Renders a real-time amber visual pulse (`3s... 2s... 1s`) informing the user of the impending dispatch, resetting instantly if speech resumes.

### 🛡️ Multi-Model Fallback
* **Models** (all on Groq, configurable by environment variable):
  * **Voice Dialogue / Suggestions**: `openai/gpt-oss-20b` (fallback: `openai/gpt-oss-120b`)
  * **Document Audit (PDF text and images)**: `qwen/qwen3.8-27b` (retried once if a call fails)
* If any chat model experiences rate-limiting (429) or catalog rotation (404), the backend tries the next candidate model.

### 📄 True Multi-Page Document Ingestion
* **Full-Document Text & Vector Ingestion**: Reads the text of all pages of a PDF with `pypdf` (the first 8,000 characters go to the model).
* **Multi-Page Pagination UI**: Integrated interactive multi-page navigation (`Page X of Y` with Previous / Next controls) directly inside the document workspace.

### 🔒 Security
* **No invented results**: when the model's reply cannot be read as a report, the API returns an error instead of a filled-in one.
* **Server-side keys**: the browser only calls `/api`. `GROQ_API_KEY` is read by the backend, and CI fails if a Groq key appears in the built bundle.
* **Magic-Byte MIME Verification**: Prevents file-extension spoofing by inspecting binary magic signatures (`%PDF-`, `\xFF\xD8\xFF`, `\x89PNG`, `RIFF/WEBP`).
* **Sliding-Window Rate Limiting**: In-memory IP-based rate limiter enforcing 60 requests/minute per client.
* **Strict Payload Bounds**: 25MB upload limit in the backend. On Vercel, the browser sends files over 4MB as an image of the first page, because Vercel caps request bodies at 4.5MB.

---

## 3. API Endpoints Reference

Interactive OpenAPI documentation is automatically served at `/docs` (Swagger UI) and `/redoc`.

| Method | Endpoint | Description | Request Format | Response Model |
| :--- | :--- | :--- | :--- | :--- |
| `POST` | `/api/audit/document` | Multi-page forensic document analysis | `multipart/form-data` | `AuditResponse` |
| `POST` | `/api/voice/transcribe` | Bilingual speech transcription (Whisper V3) | `multipart/form-data` | `TranscriptionResponse` |
| `POST` | `/api/voice/chat` | Grounded contextual document Q&A | `application/json` | `ChatResponse` |
| `POST` | `/api/voice/suggestions` | Grounded follow-up question generation | `application/json` | `SuggestionResponse` |
| `GET` | `/api/health` | Liveness health probe | None | `{"status": "online"}` |
| `GET` | `/api/health/ready` | Inference provider readiness probe | None | `{"status": "ready"}` |

---

## 4. Tests

The backend tests replace the model with a fake client, so they need no API key. CI runs them on every push, with the frontend type check and build.

```bash
cd backend
pip install -r requirements-dev.txt
python -m pytest
```

---

## 5. Deployment & Quickstart

### Option 1: Docker Compose (Full-Stack Microservices)

```bash
# 1. Clone repository
git clone https://github.com/ahmedgeeter/ai-auditor-ocr-voice.git
cd ai-auditor-ocr-voice

# 2. Set environment variable
echo "GROQ_API_KEY=gsk_your_groq_api_key" > .env

# 3. Spin up full-stack containers
docker compose up --build
```
- **Frontend UI**: `http://localhost:3000`
- **Backend API & Swagger**: `http://localhost:8000/docs`

---

### Option 2: Local Development

#### Backend (FastAPI 3.11)
```bash
cd backend
python -m venv venv
# On Windows: .\venv\Scripts\activate | On macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Add your GROQ_API_KEY to backend/.env
uvicorn app.main:app --reload --port 8000
```

#### Frontend (React 18 + Vite)
```bash
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173`.

---

## 6. Technology Stack

* **Backend**: FastAPI, Python 3.11, Uvicorn, Pydantic v2, PyPDF, Pillow.
* **Frontend**: React 18, TypeScript, Vite, Tailwind CSS v3.4, pdfjs-dist.
* **Audio & VAD**: Web Audio API (`AudioContext`, `AnalyserNode`), Web Speech API, Whisper-Large-V3.
* **Inference Platform**: Groq LPU (`openai/gpt-oss-120b`, `openai/gpt-oss-20b`, `qwen/qwen3.8-27b`).
* **DevOps & Quality**: Docker, Docker Compose, GitHub Actions CI, Pytest, ESLint.

---

## License

[MIT](LICENSE)
