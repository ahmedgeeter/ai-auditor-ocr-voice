import io
import json
from datetime import datetime, timezone
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image

from app.main import app
from app.schemas.document import DocumentReport
from app.services.document_service import audit_prompt, document_service

client = TestClient(app)


def test_root_endpoint():
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert "service" in data
    assert data["service"] == "Meridian Document Intelligence API"
    # Verify security headers
    assert response.headers.get("x-content-type-options") == "nosniff"
    assert response.headers.get("x-frame-options") == "DENY"


def test_health_endpoints():
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "online"

    ready_res = client.get("/api/health/ready")
    assert ready_res.status_code == 200
    assert "vision_model" in ready_res.json()


def test_document_report_schema():
    report_dict = {
        "document_type": "Commercial Invoice",
        "document_subtype": "Standard VAT Invoice",
        "confidence": 0.98,
        "extracted_fields": {
            "vendor_name": {
                "value": "Acme Global Tech",
                "confidence": 0.99,
                "category": "Vendor Information"
            },
            "total_amount": {
                "value": "$14,500.00",
                "confidence": 0.95,
                "category": "Financials"
            }
        },
        "detected_entities": ["Acme Global Tech", "2026-09-15"],
        "anomalies": [
            {
                "type": "warning",
                "description": "Due date precedes issue date by 2 days",
                "severity": "medium"
            }
        ],
        "document_specific_analysis": {
            "insights": ["High confidence extraction with zero missing mandatory headers"],
            "verification_status": "verified",
            "recommendations": ["Safe for accounts payable automated dispatch"]
        },
        "summary": "Valid corporate commercial invoice."
    }

    report = DocumentReport.model_validate(report_dict)
    assert report.document_type == "Commercial Invoice"
    assert report.confidence == 0.98
    assert "vendor_name" in report.extracted_fields
    assert report.extracted_fields["vendor_name"].confidence == 0.99
    assert len(report.anomalies) == 1
    assert report.anomalies[0].severity == "medium"


def test_unsupported_file_format():
    fake_file = io.BytesIO(b"malicious script")
    response = client.post(
        "/api/audit/document",
        files={"file": ("virus.exe", fake_file, "application/octet-stream")}
    )
    assert response.status_code == 400
    assert "Unsupported file format" in response.json()["detail"]


@patch.object(document_service, "_get_client")
def test_audit_document_image_mocked(mock_get_client):
    mock_client = MagicMock()
    mock_completion = MagicMock()
    mock_choice = MagicMock()
    
    sample_report = {
        "document_type": "Passport",
        "document_subtype": "International Travel Document",
        "confidence": 0.99,
        "extracted_fields": {
            "full_name": {"value": "Ahmed Hassan", "confidence": 0.99, "category": "Personal"},
            "expiry_date": {"value": "2032-11-20", "confidence": 0.95, "category": "Validity"}
        },
        "detected_entities": ["Ahmed Hassan", "Egypt"],
        "anomalies": [],
        "document_specific_analysis": {
            "insights": ["Valid biometric standard document format detected"],
            "verification_status": "verified",
            "recommendations": ["Identity confirmed"]
        },
        "summary": "Passport identity document."
    }
    mock_choice.message.content = json.dumps(sample_report)
    mock_completion.choices = [mock_choice]
    mock_client.chat.completions.create = AsyncMock(return_value=mock_completion)
    mock_get_client.return_value = mock_client

    fake_image = io.BytesIO(b"\xFF\xD8\xFF\xE0\x00\x10JFIF\x00\x01\x01\x01\x00`\x00`\x00\x00\xFF\xDB\x00C\x00")
    response = client.post(
        "/api/audit/document",
        files={"file": ("passport.jpg", fake_image, "image/jpeg")}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["report"]["document_type"] == "Passport"
    assert data["report"]["confidence"] == 0.99
    assert "full_name" in data["report"]["extracted_fields"]
    assert data["latency_ms"] >= 0


def test_parse_and_validate_markdown_cleanup():
    markdown_wrapped_json = """```json
    {
        "document_type": "Certificate",
        "confidence": 0.92,
        "extracted_fields": {},
        "detected_entities": ["University"],
        "anomalies": [],
        "document_specific_analysis": {
            "insights": ["Accredited"],
            "verification_status": "verified",
            "recommendations": []
        },
        "summary": "Graduation certificate."
    }
    ```"""
    parsed = document_service._parse_and_validate(markdown_wrapped_json)
    assert parsed.document_type == "Certificate"
    assert parsed.confidence == 0.92


def test_unreadable_model_reply_is_an_error_not_a_report():
    for reply in ("", "Sorry, I cannot help.", '{"document_type": "Invoice"', "[]"):
        with pytest.raises(HTTPException) as err:
            document_service._parse_and_validate(reply)
        assert err.value.status_code == 502


def test_reply_with_loose_values_is_normalized():
    report = document_service._parse_and_validate("""<think>{"draft": 1}</think>
    {
        "document_type": "Invoice",
        "confidence": 95,
        "extracted_fields": {"total": 120.5, "items": {"value": ["a", "b"], "confidence": "high"}},
        "anomalies": [{"type": "Risk", "description": "Tax is missing", "severity": "Critical"}],
        "document_specific_analysis": {"verification_status": "unclear"},
        "detected_entities": null
    }""")
    assert report.confidence == 0.95
    assert report.extracted_fields["total"].value == 120.5
    assert report.extracted_fields["items"].value == '["a", "b"]'
    assert report.extracted_fields["items"].confidence == 0.0
    assert report.anomalies[0].severity == "high"
    assert report.document_specific_analysis.verification_status == "partial"


def test_a_report_without_a_status_is_not_verified():
    report = document_service._parse_and_validate('{"document_type": "Invoice"}')
    assert report.document_specific_analysis.verification_status == "partial"
    assert report.confidence == 0.0


async def test_pdf_images_keep_their_real_type():
    buffer = io.BytesIO()
    Image.new("RGB", (40, 40), "red").save(buffer, format="PDF")
    text, images, pages = await document_service.extract_pdf_data(buffer.getvalue())
    assert pages == 1 and text == ""
    assert images and images[0].startswith("data:image/jpeg;base64,")


async def test_broken_pdf_gives_a_clear_error():
    with pytest.raises(HTTPException) as err:
        await document_service.extract_pdf_data(b"%PDF-1.4 broken")
    assert err.value.status_code == 400


def test_audit_prompt_gives_the_current_date():
    assert datetime.now(timezone.utc).date().isoformat() in audit_prompt()
