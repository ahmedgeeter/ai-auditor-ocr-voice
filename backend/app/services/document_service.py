import asyncio
import base64
import io
import json
import logging
import re
import time
from datetime import datetime, timezone
from typing import List, Tuple
from fastapi import HTTPException, UploadFile
from groq import AsyncGroq
from pypdf import PdfReader

from app.core.config import settings
from app.schemas.document import AuditResponse, DocumentReport

logger = logging.getLogger("document_service")

AUDIT_SYSTEM_PROMPT = """You are a document auditor.
Analyze the provided document (both visual layout and extracted text across all pages).

Extraction Objectives:
1. Identify the exact document type (e.g., Commercial Invoice, Resume/CV, Employment Contract, Government ID, Bank Statement, Medical Record, Academic Certificate).
2. Extract all key operational fields into a structured key-value mapping with confidence scores (0.0 to 1.0) and categories.
3. Extract detected named entities (organizations, personal names, dates, financial amounts, legal jurisdictions).
4. Run anomaly and risk detection: flag missing required clauses, expired dates, arithmetic mismatches (e.g. tax + subtotal != total), or questionable formatting.
5. Provide high-level insights, verification status ("verified", "partial", "suspicious", "failed"), and clear recommendations for human reviewers.
6. Provide an executive summary of the document.

You MUST respond strictly with a valid JSON object matching this schema:
{
  "document_type": "string",
  "document_subtype": "string or null",
  "confidence": 0.0-1.0,
  "extracted_fields": {
    "field_name": {
      "value": "string or number",
      "confidence": 0.0-1.0,
      "category": "string"
    }
  },
  "detected_entities": ["entity1", "entity2"],
  "anomalies": [
    {
      "type": "warning | error | info",
      "description": "string",
      "severity": "low | medium | high"
    }
  ],
  "document_specific_analysis": {
    "insights": ["insight1", "insight2"],
    "verification_status": "verified | partial | suspicious | failed",
    "recommendations": ["rec1", "rec2"]
  },
  "summary": "string"
}
Output ONLY valid JSON. No markdown backticks, no explanations."""


def audit_prompt() -> str:
    """The model does not know the date, and without it reports recent documents as future-dated."""
    today = datetime.now(timezone.utc).date().isoformat()
    return f"{AUDIT_SYSTEM_PROMPT}\n\nToday's date is {today}."



def detect_mime_type(content: bytes) -> str:
    """Return the MIME type from the file's first bytes; its name and header are not trusted."""
    if len(content) < 4:
        raise HTTPException(status_code=400, detail="Uploaded file is empty or corrupted.")

    # 1. PDF Check (%PDF-)
    if content.startswith(b"%PDF-"):
        return "application/pdf"

    # 2. JPEG Check (FF D8 FF)
    if content.startswith(b"\xFF\xD8\xFF"):
        return "image/jpeg"

    # 3. PNG Check (89 50 4E 47 0D 0A 1A 0A)
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"

    # 4. WEBP Check (RIFF....WEBP)
    if content.startswith(b"RIFF") and len(content) >= 12 and content[8:12] == b"WEBP":
        return "image/webp"

    # Any file that does not match genuine magic bytes is rejected
    raise HTTPException(
        status_code=400,
        detail="Unsupported file format. Only valid PDF, JPEG, PNG, and WEBP files are accepted."
    )


MAX_PDF_IMAGES = 2


def _data_url(content: bytes, mime: str) -> str:
    return f"data:{mime};base64,{base64.b64encode(content).decode('ascii')}"


class DocumentService:
    def __init__(self):
        self._client = None

    def _get_client(self) -> AsyncGroq:
        api_key = settings.GROQ_API_KEY
        if not api_key:
            raise HTTPException(
                status_code=500,
                detail="Server configuration error: GROQ_API_KEY is not set on the backend. Please configure it in backend/.env"
            )
        if not self._client or getattr(self._client, "api_key", None) != api_key:
            self._client = AsyncGroq(api_key=api_key)
        return self._client

    async def extract_pdf_data(self, content: bytes) -> Tuple[str, List[str], int]:
        """
        Extracts multi-page text and images from a PDF asynchronously in a background thread
        so the main event loop remains responsive for other concurrent users.
        Returns (extracted_text, image_data_urls, page_count).
        """
        def _parse():
            reader = PdfReader(io.BytesIO(content))
            page_count = len(reader.pages)
            text_parts = []
            images = []

            for page_idx, page in enumerate(reader.pages):
                page_text = page.extract_text() or ""
                if page_text.strip():
                    text_parts.append(f"--- Page {page_idx + 1} ---\n{page_text}")
                
                # A broken embedded image must not stop the audit of the text.
                if len(images) < MAX_PDF_IMAGES:
                    try:
                        for img in page.images:
                            mime = detect_mime_type(img.data)
                            images.append(_data_url(img.data, mime))
                            if len(images) == MAX_PDF_IMAGES:
                                break
                    except Exception as e:
                        logger.info("Skipped an embedded image on page %d: %s", page_idx + 1, e)

            full_text = "\n\n".join(text_parts)
            return full_text, images, page_count

        try:
            return await asyncio.to_thread(_parse)
        except Exception as e:
            logger.error(f"PDF extraction error: {e}")
            raise HTTPException(status_code=400, detail="This PDF could not be read. It may be damaged or password-protected.")

    async def audit_file(self, file: UploadFile) -> AuditResponse:
        content = await file.read()
        
        if len(content) > settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024:
            raise HTTPException(
                status_code=413,
                detail=f"File exceeds maximum allowed size of {settings.MAX_UPLOAD_SIZE_MB}MB."
            )

        mime = detect_mime_type(content)
        client = self._get_client()
        start_time = time.perf_counter()
        pages_count = 1
        messages_content = []

        if mime == "application/pdf":
            full_text, images, pages_count = await self.extract_pdf_data(content)
            prompt_text = f"{audit_prompt()}\n\nDocument File: {file.filename} (Total Pages: {pages_count})\n"
            if full_text.strip():
                prompt_text += f"\nExtracted Document Text:\n{full_text[:8000]}\n"
            
            messages_content.append({"type": "text", "text": prompt_text})

            # If PDF contains extracted images, pass them to the multimodal model
            for url in images:
                messages_content.append({"type": "image_url", "image_url": {"url": url}})
        else:
            # Direct Image Upload
            messages_content.append({
                "type": "text",
                "text": f"{audit_prompt()}\n\nDocument File: {file.filename}"
            })
            messages_content.append({
                "type": "image_url",
                "image_url": {"url": _data_url(content, mime)}
            })

        # Non-blocking Async Inference with Fallback
        model_to_use = settings.VISION_MODEL
        try:
            chat_completion = await client.chat.completions.create(
                model=model_to_use,
                messages=[{"role": "user", "content": messages_content}],
                max_tokens=4096,
                temperature=0.1
            )
            raw_content = chat_completion.choices[0].message.content or "{}"
        except Exception as primary_err:
            logger.warning(f"Primary vision model {model_to_use} failed: {primary_err}. Attempting fallback...")
            model_to_use = settings.VISION_FALLBACK_MODEL
            try:
                chat_completion = await client.chat.completions.create(
                    model=model_to_use,
                    messages=[{"role": "user", "content": messages_content}],
                    max_tokens=4096,
                    temperature=0.1
                )
                raw_content = chat_completion.choices[0].message.content or "{}"
            except Exception as fallback_err:
                logger.error(f"Vision inference failed on all models: {fallback_err}")
                raise HTTPException(
                    status_code=502,
                    detail="The AI provider is not available right now. Please try again in a minute."
                )

        latency_ms = (time.perf_counter() - start_time) * 1000

        # Strict validation with Pydantic
        report = self._parse_and_validate(raw_content)

        return AuditResponse(
            report=report,
            latency_ms=round(latency_ms, 2),
            pages_analyzed=pages_count,
            model_used=model_to_use,
            status="success"
        )

    def _parse_and_validate(self, raw_content: str) -> DocumentReport:
        """Turn the model's reply into a report, or fail: a reply we cannot read is not a result."""
        cleaned = re.sub(r"<think>.*?</think>", "", raw_content, flags=re.DOTALL)
        start, end = cleaned.find("{"), cleaned.rfind("}")
        try:
            data = json.loads(cleaned[start:end + 1])
            fields = data.get("extracted_fields") or {}
            data["extracted_fields"] = {
                name: self._normalize_field(field) for name, field in fields.items()
            }
            # The model sometimes sends null for an empty list or section.
            data = {key: value for key, value in data.items() if value is not None}
            return DocumentReport.model_validate(data)
        except (ValueError, TypeError, AttributeError) as e:
            logger.error("The model's reply is not a valid report: %s", type(e).__name__)
            raise HTTPException(
                status_code=502,
                detail="The AI reply could not be read. Please run the analysis again."
            )

    @staticmethod
    def _normalize_field(field) -> dict:
        """Accept a bare value or a nested one where the schema asks for {value, confidence, category}."""
        if not isinstance(field, dict) or "value" not in field:
            field = {"value": field}
        value = field["value"]
        if value is None:
            value = ""
        elif not isinstance(value, (str, int, float, bool)):
            value = json.dumps(value, ensure_ascii=False)
        return {**{k: v for k, v in field.items() if v is not None}, "value": value}


document_service = DocumentService()
