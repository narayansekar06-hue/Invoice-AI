import asyncio
from io import BytesIO
import os
from pathlib import Path
import time

import pytest
from fastapi import HTTPException
from pypdf import PdfWriter

import app.main as main_module
from app.models import Invoice, PurchaseOrder
from app.services.extraction import base as extraction_base
from app.services.extraction.models import DocumentType
from app.services.extraction.ocr.base import OcrProviderError


class FakeRequest:
    def __init__(self, content_type: str, payload: bytes):
        self.headers = {"content-type": content_type}
        self._payload = payload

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


def build_blank_pdf_bytes() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=300, height=300)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def build_multipage_blank_pdf_bytes(page_count: int) -> bytes:
    writer = PdfWriter()
    for _ in range(page_count):
        writer.add_blank_page(width=300, height=300)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def test_invoice_pdf_upload_returns_text_extraction_schema():
    pdf_bytes = build_text_pdf_bytes(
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
    )

    response = asyncio.run(
        main_module.extract_document(
            document_type=DocumentType.INVOICE,
            request=FakeRequest("application/pdf", pdf_bytes),
            x_upload_filename="invoice-upload.pdf",
            x_request_id="req-extract-9001",
        )
    )

    assert response.request_id == "req-extract-9001"
    assert response.document_type == DocumentType.INVOICE
    assert response.status == "complete"
    assert response.text_source == "direct_pdf_text"
    assert response.source_file.original_filename == "invoice-upload.pdf"
    assert response.source_file.content_type == "application/pdf"
    assert response.source_file.size_bytes == len(pdf_bytes)
    assert response.source_file.stored_path.endswith(".pdf")
    assert response.extracted_data["invoice_number"] == "INV-9001"
    assert response.extracted_data["supplier_name"] == "Acme Supplies"
    assert response.extracted_data["line_items"][0]["sku"] == "SKU-001"
    assert response.extracted_data["line_items"][0]["total_price"] == 55.0
    invoice = Invoice(**response.extracted_data)
    assert invoice.invoice_number == "INV-9001"


def test_blank_pdf_uses_tesseract_ocr_fallback_when_enabled(monkeypatch):
    original_extractor = main_module.document_extractor
    monkeypatch.setenv("OCR_PROVIDER", "tesseract")
    monkeypatch.setenv("TESSERACT_CMD", "test-tesseract")
    monkeypatch.setenv("PDFTOPPM_CMD", "test-pdftoppm")
    main_module.document_extractor = main_module.create_document_extractor_from_environment()
    ocr_provider = main_module.document_extractor.ocr_provider

    monkeypatch.setattr(ocr_provider, "_ensure_binary_available", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        ocr_provider,
        "_rasterize_pdf_to_images",
        lambda pdf_path, output_prefix: [Path("/tmp/page-1.png")],
    )
    monkeypatch.setattr(
        ocr_provider,
        "_run_tesseract_on_image",
        lambda image_path: "\n".join(
            [
                "Invoice",
                "Supplier: Acme Supplies",
                "Invoice Number: INV-9010",
                "Invoice Date: 2026-03-18",
                "Currency: USD",
                "Item Code  Description  Qty  Unit Price  Line Total",
                "SKU-001  Industrial Bolts  10  5.50  55.00",
                "Subtotal: 55.00",
                "Tax: 4.40",
                "Total: 59.40",
            ]
        ),
    )

    try:
        response = asyncio.run(
            main_module.extract_document(
                document_type=DocumentType.INVOICE,
                request=FakeRequest("application/pdf", build_blank_pdf_bytes()),
                x_upload_filename="scanned-invoice.pdf",
            )
        )
    finally:
        main_module.document_extractor = original_extractor

    assert response.document_type == DocumentType.INVOICE
    assert response.status == "complete"
    assert response.text_source == "ocr"
    assert response.extracted_data["invoice_number"] == "INV-9010"
    assert response.extracted_data["line_items"][0]["sku"] == "SKU-001"
    invoice = Invoice(**response.extracted_data)
    assert invoice.invoice_number == "INV-9010"


def test_blank_pdf_returns_clear_warning_when_tesseract_binary_is_missing(monkeypatch):
    original_extractor = main_module.document_extractor
    monkeypatch.setenv("OCR_PROVIDER", "tesseract")
    monkeypatch.setenv("TESSERACT_CMD", "missing-tesseract")
    monkeypatch.setenv("PDFTOPPM_CMD", "test-pdftoppm")
    main_module.document_extractor = main_module.create_document_extractor_from_environment()
    monkeypatch.setattr(
        "app.services.extraction.ocr.tesseract.shutil.which",
        lambda command: None if command == "missing-tesseract" else "/usr/bin/fake",
    )

    try:
        response = asyncio.run(
            main_module.extract_document(
                document_type=DocumentType.INVOICE,
                request=FakeRequest("application/pdf", build_blank_pdf_bytes()),
                x_upload_filename="missing-tesseract-invoice.pdf",
            )
        )
    finally:
        main_module.document_extractor = original_extractor

    assert response.document_type == DocumentType.INVOICE
    assert response.status == "ocr_required"
    assert response.text_source == "ocr_required"
    assert response.extracted_data == {}
    assert "brew install tesseract" in response.warnings[0]


def test_blank_pdf_returns_clear_ocr_timeout_warning(monkeypatch):
    original_extractor = main_module.document_extractor
    monkeypatch.setenv("OCR_PROVIDER", "tesseract")
    monkeypatch.setenv("TESSERACT_CMD", "test-tesseract")
    monkeypatch.setenv("PDFTOPPM_CMD", "test-pdftoppm")
    monkeypatch.setenv("OCR_TIMEOUT_SECONDS", "5")
    main_module.document_extractor = main_module.create_document_extractor_from_environment()
    ocr_provider = main_module.document_extractor.ocr_provider

    monkeypatch.setattr(ocr_provider, "_ensure_binary_available", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        ocr_provider,
        "_rasterize_pdf_to_images",
        lambda pdf_path, output_prefix: [Path("/tmp/page-1.png")],
    )
    monkeypatch.setattr(
        ocr_provider,
        "_run_tesseract_on_image",
        lambda image_path: (_ for _ in ()).throw(
            OcrProviderError("OCR timed out while processing a scanned PDF page. Timeout: 5 seconds.")
        ),
    )

    try:
        response = asyncio.run(
            main_module.extract_document(
                document_type=DocumentType.INVOICE,
                request=FakeRequest("application/pdf", build_blank_pdf_bytes()),
                x_upload_filename="slow-scanned-invoice.pdf",
            )
        )
    finally:
        main_module.document_extractor = original_extractor

    assert response.document_type == DocumentType.INVOICE
    assert response.status == "ocr_required"
    assert response.text_source == "ocr_required"
    assert "timed out" in response.warnings[0].lower()


def test_purchase_order_pdf_upload_returns_ocr_required_for_blank_pdf_without_provider():
    response = asyncio.run(
        main_module.extract_document(
            document_type=DocumentType.PURCHASE_ORDER,
            request=FakeRequest("application/pdf", build_blank_pdf_bytes()),
            x_upload_filename="po-upload.pdf",
        )
    )

    assert response.document_type == DocumentType.PURCHASE_ORDER
    assert response.status == "ocr_required"
    assert response.text_source == "ocr_required"
    assert response.extracted_data == {}


def test_purchase_order_pdf_upload_returns_partial_schema_when_fields_are_missing():
    response = asyncio.run(
        main_module.extract_document(
            document_type=DocumentType.PURCHASE_ORDER,
            request=FakeRequest(
                "application/pdf",
                build_text_pdf_bytes(
                    "\n".join(
                        [
                            "Purchase Order",
                            "Vendor: Acme Supplies",
                            "PO Number: PO-3001",
                            "Total: 10.00",
                        ]
                    )
                ),
            ),
            x_upload_filename="partial-po-upload.pdf",
        )
    )

    assert response.document_type == DocumentType.PURCHASE_ORDER
    assert response.status == "partial"
    assert response.text_source == "direct_pdf_text"
    assert response.extracted_data["po_number"] == "PO-3001"
    assert response.extracted_data["supplier_name"] == "Acme Supplies"
    assert response.extracted_data["line_items"] == []
    assert any("order_date" in warning for warning in response.warnings)
    purchase_order = PurchaseOrder(**response.extracted_data)
    assert purchase_order.po_number == "PO-3001"


def test_upload_rejects_non_pdf_content():
    with pytest.raises(HTTPException) as raised:
        asyncio.run(
            main_module.extract_document(
                document_type=DocumentType.INVOICE,
                request=FakeRequest("text/plain", b"not-a-pdf"),
                x_upload_filename="invoice.txt",
            )
        )

    assert raised.value.status_code == 415
    assert raised.value.detail == "Only PDF uploads are supported right now."


def test_upload_rejects_empty_body():
    with pytest.raises(HTTPException) as raised:
        asyncio.run(
            main_module.extract_document(
                document_type=DocumentType.INVOICE,
                request=FakeRequest("application/pdf", b""),
                x_upload_filename="empty.pdf",
            )
        )

    assert raised.value.status_code == 400
    assert raised.value.detail == "Uploaded PDF was empty."


def test_upload_rejects_oversized_pdf(monkeypatch):
    monkeypatch.setenv("MAX_PDF_UPLOAD_BYTES", "10")

    with pytest.raises(HTTPException) as raised:
        asyncio.run(
            main_module.extract_document(
                document_type=DocumentType.INVOICE,
                request=FakeRequest("application/pdf", build_text_pdf_bytes("Invoice Number: INV-1")),
                x_upload_filename="oversized.pdf",
            )
        )

    assert raised.value.status_code == 413
    assert "size limit exceeded" in raised.value.detail.lower()
    assert "Maximum allowed is 10 bytes" in raised.value.detail


def test_upload_rejects_pdf_over_page_limit(monkeypatch):
    original_extractor = main_module.document_extractor
    monkeypatch.setenv("MAX_PDF_PAGE_COUNT", "2")
    main_module.document_extractor = main_module.create_document_extractor_from_environment()

    try:
        with pytest.raises(HTTPException) as raised:
            asyncio.run(
                main_module.extract_document(
                    document_type=DocumentType.INVOICE,
                    request=FakeRequest(
                        "application/pdf",
                        build_multipage_blank_pdf_bytes(3),
                    ),
                    x_upload_filename="three-page.pdf",
                )
            )
    finally:
        main_module.document_extractor = original_extractor

    assert raised.value.status_code == 413
    assert "page limit exceeded" in raised.value.detail.lower()
    assert "Maximum allowed is 2 pages" in raised.value.detail


def test_temp_upload_artifact_is_removed_after_processing_when_enabled(monkeypatch, tmp_path):
    monkeypatch.setattr(extraction_base, "UPLOAD_DIRECTORY", tmp_path)
    monkeypatch.setenv("DELETE_UPLOAD_AFTER_EXTRACTION", "true")
    monkeypatch.setenv("UPLOAD_RETENTION_SECONDS", "3600")

    response = asyncio.run(
        main_module.extract_document(
            document_type=DocumentType.INVOICE,
            request=FakeRequest(
                "application/pdf",
                build_text_pdf_bytes(
                    "\n".join(
                        [
                            "Invoice",
                            "Supplier: Acme Supplies",
                            "Invoice Number: INV-9001",
                            "Invoice Date: 2026-03-18",
                            "Currency: USD",
                            "Subtotal: 55.00",
                            "Tax: 4.40",
                            "Total: 59.40",
                        ]
                    )
                ),
            ),
            x_upload_filename="invoice-upload.pdf",
        )
    )

    assert response.status in {"complete", "partial"}
    assert not Path(response.source_file.stored_path).exists()


def test_stale_temp_uploads_are_pruned_according_to_retention_settings(monkeypatch, tmp_path):
    monkeypatch.setattr(extraction_base, "UPLOAD_DIRECTORY", tmp_path)
    monkeypatch.setenv("DELETE_UPLOAD_AFTER_EXTRACTION", "false")
    monkeypatch.setenv("UPLOAD_RETENTION_SECONDS", "5")

    stale_path = tmp_path / "invoice-stale.pdf"
    stale_path.parent.mkdir(parents=True, exist_ok=True)
    stale_path.write_bytes(b"old-pdf")
    old_timestamp = time.time() - 30
    os.utime(stale_path, (old_timestamp, old_timestamp))

    response = asyncio.run(
        main_module.extract_document(
            document_type=DocumentType.INVOICE,
            request=FakeRequest(
                "application/pdf",
                build_text_pdf_bytes(
                    "\n".join(
                        [
                            "Invoice",
                            "Supplier: Acme Supplies",
                            "Invoice Number: INV-9002",
                            "Invoice Date: 2026-03-18",
                            "Currency: USD",
                            "Subtotal: 55.00",
                            "Tax: 4.40",
                            "Total: 59.40",
                        ]
                    )
                ),
            ),
            x_upload_filename="invoice-upload.pdf",
        )
    )

    assert not stale_path.exists()
    assert Path(response.source_file.stored_path).exists()


def test_upload_storage_dir_can_be_configured(monkeypatch, tmp_path):
    monkeypatch.setenv("UPLOAD_STORAGE_DIR", str(tmp_path / "persistent-uploads"))

    stored_document = extraction_base.persist_pdf_upload(
        document_type=DocumentType.INVOICE,
        original_filename="invoice.pdf",
        content_type="application/pdf",
        file_bytes=build_blank_pdf_bytes(),
    )

    stored_path = Path(stored_document.source_file.stored_path)
    assert stored_path.parent == tmp_path / "persistent-uploads"
    assert stored_path.exists()

    extraction_base.delete_stored_document_file(stored_document)
