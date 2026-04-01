from __future__ import annotations

from app.services.extraction.base import DocumentExtractor, StoredDocument
from app.services.extraction.models import DocumentType, ExtractionResponse

MOCK_INVOICE_DATA = {
    "invoice_number": "INV-MOCK-1001",
    "supplier_name": "Mock Supplier Co.",
    "invoice_date": "2026-03-18",
    "line_items": [
        {
            "sku": "SKU-MOCK-001",
            "description": "Mock extracted item",
            "quantity": 3,
            "unit_price": 24.5,
            "total_price": 73.5,
        }
    ],
    "subtotal": 73.5,
    "tax": 5.88,
    "total": 79.38,
}

MOCK_PURCHASE_ORDER_DATA = {
    "po_number": "PO-MOCK-1001",
    "supplier_name": "Mock Supplier Co.",
    "line_items": [
        {
            "sku": "SKU-MOCK-001",
            "description": "Mock extracted item",
            "quantity": 3,
            "unit_price": 24.5,
            "total_price": 73.5,
        }
    ],
}


class MockDocumentExtractor(DocumentExtractor):
    def extract(self, stored_document: StoredDocument) -> ExtractionResponse:
        extracted_data = (
            MOCK_INVOICE_DATA
            if stored_document.document_type == DocumentType.INVOICE
            else MOCK_PURCHASE_ORDER_DATA
        )

        return ExtractionResponse(
            document_type=stored_document.document_type,
            status="complete",
            warnings=[
                "Mock extraction response used. Replace the extraction provider when OCR integration is ready."
            ],
            source_file=stored_document.source_file,
            extracted_data=extracted_data,
        )

