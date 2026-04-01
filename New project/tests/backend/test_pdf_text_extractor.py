from io import BytesIO
from pathlib import Path

from pypdf import PdfWriter

from app.services.extraction.base import persist_pdf_upload
from app.services.extraction.models import DocumentType
from app.services.extraction.ocr.mock import MockOcrTextProvider
from app.services.extraction.ocr.tesseract import TesseractOcrProvider
from app.services.extraction.pdf_text import PdfTextDocumentExtractor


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


def test_pdf_text_extractor_parses_invoice_headers_totals_and_line_items():
    stored_document = persist_pdf_upload(
        document_type=DocumentType.INVOICE,
        original_filename="invoice.pdf",
        content_type="application/pdf",
        file_bytes=build_text_pdf_bytes(
            "\n".join(
                [
                    "Invoice",
                    "Supplier: Acme Supplies",
                    "Invoice Number: INV-9001",
                    "Invoice Date: 2026-03-18",
                    "Currency: USD",
                    "Item Code  Description  Qty  Unit Price  Line Total",
                    "SKU-001  Industrial Bolts  10  5.50  55.00",
                    "SKU-002  Safety Gloves  4  12.50  50.00",
                    "Subtotal: 105.00",
                    "Tax: 8.40",
                    "Total: 113.40",
                ]
            )
        ),
    )

    result = PdfTextDocumentExtractor().extract(stored_document)

    assert result.status == "complete"
    assert result.text_source == "direct_pdf_text"
    assert result.extracted_data["invoice_number"] == "INV-9001"
    assert result.extracted_data["supplier_name"] == "Acme Supplies"
    assert result.extracted_data["invoice_date"] == "2026-03-18"
    assert result.extracted_data["currency"] == "USD"
    assert result.extracted_data["subtotal"] == 105.0
    assert result.extracted_data["tax"] == 8.4
    assert result.extracted_data["total"] == 113.4
    assert result.extracted_data["line_items"] == [
        {
            "sku": "SKU-001",
            "description": "Industrial Bolts",
            "quantity": 10.0,
            "unit_price": 5.5,
            "total_price": 55.0,
        },
        {
            "sku": "SKU-002",
            "description": "Safety Gloves",
            "quantity": 4.0,
            "unit_price": 12.5,
            "total_price": 50.0,
        },
    ]
    assert any("invoice number" in note.lower() for note in result.confidence_notes)


def test_pdf_text_extractor_parses_purchase_order_headers_and_totals():
    stored_document = persist_pdf_upload(
        document_type=DocumentType.PURCHASE_ORDER,
        original_filename="purchase-order.pdf",
        content_type="application/pdf",
        file_bytes=build_text_pdf_bytes(
            "\n".join(
                [
                    "Purchase Order",
                    "Vendor: Acme Supplies",
                    "PO Number: PO-2001",
                    "Order Date: 03/19/2026",
                    "Currency: USD",
                    "Item Code  Description  Qty  Unit Price  Line Total",
                    "SKU-100  Steel Washers  8  3.25  26.00",
                    "Subtotal: 26.00",
                    "Tax: 2.08",
                    "Total: 28.08",
                ]
            )
        ),
    )

    result = PdfTextDocumentExtractor().extract(stored_document)

    assert result.status == "complete"
    assert result.text_source == "direct_pdf_text"
    assert result.extracted_data["po_number"] == "PO-2001"
    assert result.extracted_data["supplier_name"] == "Acme Supplies"
    assert result.extracted_data["order_date"] == "2026-03-19"
    assert result.extracted_data["currency"] == "USD"
    assert result.extracted_data["subtotal"] == 26.0
    assert result.extracted_data["tax"] == 2.08
    assert result.extracted_data["total"] == 28.08
    assert result.extracted_data["line_items"][0]["sku"] == "SKU-100"
    assert result.extracted_data["line_items"][0]["total_price"] == 26.0


def test_pdf_text_extractor_returns_partial_for_missing_or_ambiguous_fields():
    stored_document = persist_pdf_upload(
        document_type=DocumentType.INVOICE,
        original_filename="partial-invoice.pdf",
        content_type="application/pdf",
        file_bytes=build_text_pdf_bytes(
            "\n".join(
                [
                    "Invoice",
                    "Date: 2026-03-18",
                    "Total: 113.40",
                ]
            )
        ),
    )

    result = PdfTextDocumentExtractor().extract(stored_document)

    assert result.status == "partial"
    assert result.text_source == "direct_pdf_text"
    assert result.extracted_data["invoice_date"] == "2026-03-18"
    assert result.extracted_data["total"] == 113.4
    assert result.extracted_data["line_items"] == []
    assert "verification_blocked_reasons" in result.extracted_data
    assert "Missing invoice_number" in result.warnings[0]
    assert any("supplier_name" in warning for warning in result.warnings)


def test_pdf_text_extractor_merges_simple_multiline_descriptions_without_bogus_skus():
    stored_document = persist_pdf_upload(
        document_type=DocumentType.INVOICE,
        original_filename="multiline-invoice.pdf",
        content_type="application/pdf",
        file_bytes=build_text_pdf_bytes(
            "\n".join(
                [
                    "Invoice",
                    "Supplier: Acme Supplies",
                    "Invoice Number: INV-9101",
                    "Invoice Date: 2026-03-18",
                    "Currency: USD",
                    "Item Code  Description  Qty  Unit Price  Line Total",
                    "SKU-410  Industrial Safety Harness",
                    "with extended warranty  2  125.00  250.00",
                    "Subtotal: 250.00",
                    "Tax: 20.00",
                    "Total: 270.00",
                ]
            )
        ),
    )

    result = PdfTextDocumentExtractor().extract(stored_document)

    assert result.status == "complete"
    assert result.extracted_data["line_items"] == [
        {
            "sku": "SKU-410",
            "description": "Industrial Safety Harness with extended warranty",
            "quantity": 2.0,
            "unit_price": 125.0,
            "total_price": 250.0,
        }
    ]
    assert not any(item["sku"] == "with" for item in result.extracted_data["line_items"])
    assert any("continuation line" in note.lower() for note in result.confidence_notes)


def test_pdf_text_extractor_recovers_tax_and_invoice_number_variants():
    stored_document = persist_pdf_upload(
        document_type=DocumentType.INVOICE,
        original_filename="recovered-tax-invoice.pdf",
        content_type="application/pdf",
        file_bytes=build_text_pdf_bytes(
            "\n".join(
                [
                    "Invoice",
                    "Supplier: Acme Supplies",
                    "Inv No: INV-7771",
                    "Invoice Date: 2026-03-18",
                    "Currency: USD",
                    "Item Code  Description  Qty  Unit Price  Line Total",
                    "SKU-001  Industrial Bolts  10  5.50  55.00",
                    "Subtotal: 55.00",
                    "Total: 59.40",
                ]
            )
        ),
    )

    result = PdfTextDocumentExtractor().extract(stored_document)

    assert result.status == "partial"
    assert result.extracted_data["invoice_number"] == "INV-7771"
    assert result.extracted_data["tax"] == 4.4
    assert any("Recovered tax from total - subtotal." in warning for warning in result.warnings)
    assert any("tax was recovered from total - subtotal" in note.lower() for note in result.confidence_notes)


def test_pdf_text_extractor_parses_clearly_structured_description_only_line_items():
    stored_document = persist_pdf_upload(
        document_type=DocumentType.INVOICE,
        original_filename="description-only-invoice.pdf",
        content_type="application/pdf",
        file_bytes=build_text_pdf_bytes(
            "\n".join(
                [
                    "Invoice",
                    "Supplier: North Peak Safety",
                    "Invoice Number: INV-5005",
                    "Invoice Date: 2026-03-22",
                    "Currency: USD",
                    "Description  Qty  Unit Price  Line Total",
                    "Protective goggles set  3  18.00  54.00",
                    "Spill kit refill  1  22.00  22.00",
                    "Subtotal: 76.00",
                    "Tax: 6.08",
                    "Total: 82.08",
                ]
            )
        ),
    )

    result = PdfTextDocumentExtractor().extract(stored_document)

    assert result.status == "complete"
    assert result.extracted_data["line_items"] == [
        {
            "description": "Protective goggles set",
            "quantity": 3.0,
            "unit_price": 18.0,
            "total_price": 54.0,
            "matching_basis": "description",
            "description_match_key": "protective-goggles-set",
        },
        {
            "description": "Spill kit refill",
            "quantity": 1.0,
            "unit_price": 22.0,
            "total_price": 22.0,
            "matching_basis": "description",
            "description_match_key": "spill-kit-refill",
        },
    ]
    assert any("description-only table" in note.lower() for note in result.confidence_notes)


def test_pdf_text_extractor_uses_mock_ocr_for_blank_pdf_when_enabled():
    stored_document = persist_pdf_upload(
        document_type=DocumentType.PURCHASE_ORDER,
        original_filename="scanned-po.pdf",
        content_type="application/pdf",
        file_bytes=build_blank_pdf_bytes(),
    )

    result = PdfTextDocumentExtractor(
        ocr_provider=MockOcrTextProvider(
            responses_by_filename={
                "scanned-po.pdf": "\n".join(
                    [
                        "Purchase Order",
                        "Vendor: Acme Supplies",
                        "PO Number: PO-2001",
                        "Order Date: 03/19/2026",
                        "Currency: USD",
                        "Item Code  Description  Qty  Unit Price  Line Total",
                        "SKU-100  Steel Washers  8  3.25  26.00",
                        "Subtotal: 26.00",
                        "Tax: 2.08",
                        "Total: 28.08",
                    ]
                )
            }
        )
    ).extract(stored_document)

    assert result.status == "complete"
    assert result.text_source == "ocr"
    assert result.extracted_data["po_number"] == "PO-2001"
    assert result.extracted_data["line_items"][0]["sku"] == "SKU-100"
    assert result.extracted_data["line_items"][0]["total_price"] == 26.0


def test_pdf_text_extractor_uses_tesseract_ocr_for_blank_pdf_when_enabled(monkeypatch):
    stored_document = persist_pdf_upload(
        document_type=DocumentType.INVOICE,
        original_filename="scanned-invoice.pdf",
        content_type="application/pdf",
        file_bytes=build_blank_pdf_bytes(),
    )
    ocr_provider = TesseractOcrProvider(
        tesseract_cmd="test-tesseract",
        pdftoppm_cmd="test-pdftoppm",
    )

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
                "Invoice Number: INV-9011",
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

    result = PdfTextDocumentExtractor(ocr_provider=ocr_provider).extract(stored_document)

    assert result.status == "complete"
    assert result.text_source == "ocr"
    assert result.extracted_data["invoice_number"] == "INV-9011"
    assert result.extracted_data["line_items"][0]["sku"] == "SKU-001"


def test_pdf_text_extractor_returns_ocr_required_when_tesseract_binary_is_missing(monkeypatch):
    stored_document = persist_pdf_upload(
        document_type=DocumentType.PURCHASE_ORDER,
        original_filename="scanned-po.pdf",
        content_type="application/pdf",
        file_bytes=build_blank_pdf_bytes(),
    )
    ocr_provider = TesseractOcrProvider(
        tesseract_cmd="missing-tesseract",
        pdftoppm_cmd="test-pdftoppm",
    )

    monkeypatch.setattr(
        "app.services.extraction.ocr.tesseract.shutil.which",
        lambda command: None if command == "missing-tesseract" else "/usr/bin/fake",
    )

    result = PdfTextDocumentExtractor(ocr_provider=ocr_provider).extract(stored_document)

    assert result.status == "ocr_required"
    assert result.text_source == "ocr_required"
    assert result.extracted_data == {}
    assert "tesseract" in result.warnings[0].lower()
    assert "brew install tesseract" in result.warnings[0]


def test_pdf_text_extractor_returns_ocr_required_for_blank_pdf_without_provider():
    stored_document = persist_pdf_upload(
        document_type=DocumentType.PURCHASE_ORDER,
        original_filename="purchase-order.pdf",
        content_type="application/pdf",
        file_bytes=build_blank_pdf_bytes(),
    )

    result = PdfTextDocumentExtractor().extract(stored_document)

    assert result.status == "ocr_required"
    assert result.text_source == "ocr_required"
    assert result.extracted_data == {}
    assert "OCR is required" in result.warnings[0]
