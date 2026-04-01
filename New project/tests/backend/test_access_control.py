import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import app.main as main_module
from app.models import RawVerificationRequest
from app.services.extraction.models import DocumentType


class FakeRequest:
    def __init__(self, content_type: str = "application/pdf", payload: bytes = b"", host: str = "127.0.0.1"):
        self.headers = {"content-type": content_type}
        self._payload = payload
        self.client = SimpleNamespace(host=host)

    async def body(self) -> bytes:
        return self._payload


def build_text_pdf_bytes(text: str) -> bytes:
    text_lines = text.splitlines() or [text]
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    stream_parts = ["BT /F1 12 Tf 72 720 Td"]
    for index, line in enumerate(text_lines):
        escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        if index > 0:
            stream_parts.append("0 -16 Td")
        stream_parts.append(f"({escaped}) Tj")
    stream_parts.append("ET")
    stream = "\n".join(stream_parts).encode("latin-1")
    objects.append(
        f"<< /Length {len(stream)} >>\nstream\n".encode("latin-1")
        + stream
        + b"\nendstream"
    )

    parts = [b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"]
    offsets = [0]

    for index, obj in enumerate(objects, start=1):
        offsets.append(sum(len(part) for part in parts))
        parts.append(f"{index} 0 obj\n".encode("latin-1") + obj + b"\nendobj\n")

    xref_start = sum(len(part) for part in parts)
    parts.append(f"xref\n0 {len(objects) + 1}\n".encode("latin-1"))
    parts.append(b"0000000000 65535 f \n")

    for offset in offsets[1:]:
        parts.append(f"{offset:010} 00000 n \n".encode("latin-1"))

    parts.append(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_start}\n%%EOF\n".encode(
            "latin-1"
        )
    )
    return b"".join(parts)


def build_matching_verification_payload() -> RawVerificationRequest:
    return RawVerificationRequest(
        invoice={
            "invoice_number": "INV-1001",
            "supplier_name": "Acme Supplies",
            "invoice_date": "2026-03-18",
            "subtotal": 105.0,
            "tax": 8.4,
            "total": 113.4,
            "line_items": [
                {
                    "sku": "SKU-001",
                    "description": "Industrial Bolts",
                    "quantity": 10,
                    "unit_price": 5.5,
                    "total_price": 55.0,
                },
                {
                    "sku": "SKU-002",
                    "description": "Safety Gloves",
                    "quantity": 4,
                    "unit_price": 12.5,
                    "total_price": 50.0,
                },
            ],
        },
        purchase_order={
            "po_number": "PO-2001",
            "supplier_name": "Acme Supplies",
            "line_items": [
                {
                    "sku": "SKU-001",
                    "description": "Industrial Bolts",
                    "quantity": 10,
                    "unit_price": 5.5,
                    "total_price": 55.0,
                },
                {
                    "sku": "SKU-002",
                    "description": "Safety Gloves",
                    "quantity": 4,
                    "unit_price": 12.5,
                    "total_price": 50.0,
                },
            ],
        },
        existing_invoice_numbers=[],
        pilot_context={
            "invoice": {
                "document_id": "invoice-1001",
                "filename": "invoice.pdf",
                "extraction_status": "complete",
                "review_state": "ready_for_verification",
                "fallback_modes": [],
            },
            "purchase_order": {
                "document_id": "po-2001",
                "filename": "po.pdf",
                "extraction_status": "complete",
                "review_state": "ready_for_verification",
                "fallback_modes": [],
            },
        },
    )


def test_sensitive_routes_require_pilot_access_dependency():
    route_map = {
        (route.path, next(iter(route.methods - {"HEAD", "OPTIONS"}), None)): route
        for route in main_module.app.routes
        if getattr(route, "methods", None)
    }

    protected_routes = [
        ("/api/extract/{document_type}", "POST"),
        ("/api/verify", "POST"),
        ("/api/pilot/logs", "GET"),
        ("/api/pilot/metrics", "GET"),
    ]

    for route_key in protected_routes:
        route = route_map[route_key]
        dependency_calls = [dependency.call for dependency in route.dependant.dependencies]
        assert main_module.require_pilot_access in dependency_calls


def test_pilot_access_rejects_missing_and_invalid_credentials_when_key_is_configured(monkeypatch):
    monkeypatch.setenv("PILOT_API_KEY", "pilot-secret")
    remote_request = FakeRequest(host="203.0.113.10")

    with pytest.raises(HTTPException) as missing_key_error:
        main_module.require_pilot_access(remote_request, None)

    with pytest.raises(HTTPException) as invalid_key_error:
        main_module.require_pilot_access(remote_request, "wrong-secret")

    assert missing_key_error.value.status_code == 401
    assert "X-Pilot-Key" in missing_key_error.value.detail
    assert invalid_key_error.value.status_code == 401
    assert "X-Pilot-Key" in invalid_key_error.value.detail


def test_pilot_access_accepts_valid_credentials_when_key_is_configured(monkeypatch):
    monkeypatch.setenv("PILOT_API_KEY", "pilot-secret")
    remote_request = FakeRequest(host="203.0.113.10")

    main_module.require_pilot_access(remote_request, "pilot-secret")


def test_localhost_development_access_remains_usable_without_configured_key(monkeypatch):
    monkeypatch.delenv("PILOT_API_KEY", raising=False)

    main_module.require_pilot_access(FakeRequest(host="127.0.0.1"), None)
    main_module.require_pilot_access(FakeRequest(host="testclient"), None)

    with pytest.raises(HTTPException) as remote_error:
        main_module.require_pilot_access(FakeRequest(host="203.0.113.10"), None)

    assert remote_error.value.status_code == 403
    assert "localhost" in remote_error.value.detail.lower()


def test_allowed_origins_are_explicitly_configurable(monkeypatch):
    monkeypatch.delenv("BACKEND_CORS_ALLOWED_ORIGINS", raising=False)
    assert main_module._read_allowed_origins_from_environment() == [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]

    monkeypatch.setenv(
        "BACKEND_CORS_ALLOWED_ORIGINS",
        "https://pilot.example.com, https://ops.example.com",
    )
    assert main_module._read_allowed_origins_from_environment() == [
        "https://pilot.example.com",
        "https://ops.example.com",
    ]

    monkeypatch.setenv("BACKEND_CORS_ALLOWED_ORIGINS", "")
    assert main_module._read_allowed_origins_from_environment() == []


def test_existing_backend_flows_still_pass_when_authorized(monkeypatch):
    monkeypatch.setenv("PILOT_API_KEY", "pilot-secret")
    main_module.require_pilot_access(FakeRequest(host="203.0.113.10"), "pilot-secret")

    extraction_response = asyncio.run(
        main_module.extract_document(
            document_type=DocumentType.INVOICE,
            request=FakeRequest(
                payload=build_text_pdf_bytes(
                    "\n".join(
                        [
                            "Invoice",
                            "Supplier: Acme Supplies",
                            "Invoice Number: INV-9001",
                            "Invoice Date: 2026-03-18",
                            "Currency: USD",
                            "Item Code  Description  Qty  Unit Price  Line Total",
                            "SKU-001  Industrial Bolts  10  5.50  55.00",
                            "Subtotal: 55.00",
                            "Tax: 4.40",
                            "Total: 59.40",
                        ]
                    )
                ),
                host="203.0.113.10",
            ),
            x_upload_filename="invoice.pdf",
        )
    )
    verification_response = main_module.verify_invoice(build_matching_verification_payload())
    pilot_logs = main_module.get_pilot_logs()
    pilot_metrics = main_module.get_pilot_metrics()

    assert extraction_response.extracted_data["invoice_number"] == "INV-9001"
    assert verification_response.status == "matched"
    assert "entries" in pilot_logs
    assert "total_extraction_events" in pilot_metrics
