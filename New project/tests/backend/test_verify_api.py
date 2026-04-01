import pytest
from fastapi import HTTPException

from app.main import verify_invoice
from app.models import RawVerificationRequest


def build_pilot_context(
    invoice_document_id: str = "invoice-1001",
    purchase_order_document_id: str = "po-2001",
    invoice_filename: str = "invoice.pdf",
    purchase_order_filename: str = "po.pdf",
    invoice_status: str = "complete",
    purchase_order_status: str = "complete",
    invoice_review_state: str = "ready_for_verification",
    purchase_order_review_state: str = "ready_for_verification",
) -> dict[str, object]:
    return {
        "invoice": {
            "document_id": invoice_document_id,
            "filename": invoice_filename,
            "extraction_status": invoice_status,
            "review_state": invoice_review_state,
            "fallback_modes": [],
        },
        "purchase_order": {
            "document_id": purchase_order_document_id,
            "filename": purchase_order_filename,
            "extraction_status": purchase_order_status,
            "review_state": purchase_order_review_state,
            "fallback_modes": [],
        },
    }


def test_verify_endpoint_matches_with_extracted_payloads():
    result = verify_invoice(
        RawVerificationRequest(
            invoice={
                "invoice_number": "INV-1001",
                "supplier_name": "Acme Supplies",
                "invoice_date": "2026-03-18",
                "currency": "USD",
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
                "order_date": "2026-03-17",
                "currency": "USD",
                "line_items": [
                    {
                        "sku": "SKU-001",
                        "description": "Industrial Bolts",
                        "quantity": 10,
                        "unit_price": 5.5,
                        "total_price": 55.0,
                    },
                    {
                        "item_code": "SKU-002",
                        "description": "Safety Gloves",
                        "quantity": 4,
                        "unit_price": 12.5,
                        "line_total": 50.0,
                    },
                ],
            },
            existing_invoice_numbers=[],
            pilot_context=build_pilot_context(),
        ),
        x_request_id="req-verify-1001",
    )

    assert result.request_id == "req-verify-1001"
    assert result.status == "matched"
    assert result.mismatch_count == 0


def test_verify_endpoint_returns_mismatch_with_extracted_payloads():
    result = verify_invoice(
        RawVerificationRequest(
            invoice={
                "invoice_number": "INV-2002",
                "supplier_name": "Northwind Industrial",
                "invoice_date": "2026-03-19",
                "currency": "USD",
                "subtotal": 23.75,
                "tax": 1.9,
                "total": 25.65,
                "line_items": [
                    {
                        "item_code": "SKU-100",
                        "description": "Steel Washers",
                        "quantity": 3,
                        "unit_price": 3.25,
                        "line_total": 9.75,
                    },
                    {
                        "sku": "SKU-999",
                        "description": "Safety Goggles",
                        "quantity": 2,
                        "unit_price": 7.0,
                        "total_price": 14.0,
                    },
                ],
            },
            purchase_order={
                "po_number": "PO-4002",
                "supplier_name": "Northwind Industrial",
                "order_date": "2026-03-18",
                "currency": "USD",
                "line_items": [
                    {
                        "sku": "SKU-100",
                        "description": "Steel Washers",
                        "quantity": 2,
                        "unit_price": 3.25,
                        "total_price": 6.5,
                    },
                    {
                        "sku": "SKU-200",
                        "description": "Freight Clips",
                        "quantity": 1,
                        "unit_price": 5.0,
                        "total_price": 5.0,
                    },
                ],
            },
            existing_invoice_numbers=[],
            pilot_context=build_pilot_context(
                invoice_document_id="invoice-2002",
                purchase_order_document_id="po-4002",
            ),
        )
    )

    mismatch_codes = [mismatch.code for mismatch in result.mismatches]

    assert result.status == "mismatch"
    assert result.mismatch_count == 4
    assert mismatch_codes.count("quantity_mismatch") == 1
    assert mismatch_codes.count("price_mismatch") == 1
    assert mismatch_codes.count("sku_mismatch") == 2


def test_verify_endpoint_supports_narrow_description_based_fallback_matching():
    result = verify_invoice(
        RawVerificationRequest(
            invoice={
                "invoice_number": "INV-5005",
                "supplier_name": "North Peak Safety",
                "invoice_date": "2026-03-22",
                "subtotal": 76.0,
                "tax": 6.08,
                "total": 82.08,
                "line_items": [
                    {
                        "description": "Protective goggles set",
                        "quantity": 3,
                        "unit_price": 18.0,
                        "total_price": 54.0,
                        "matching_basis": "description",
                        "description_match_key": "protective-goggles-set",
                    },
                    {
                        "description": "Spill kit refill",
                        "quantity": 1,
                        "unit_price": 22.0,
                        "total_price": 22.0,
                        "matching_basis": "description",
                        "description_match_key": "spill-kit-refill",
                    },
                ],
            },
            purchase_order={
                "po_number": "PO-5005",
                "supplier_name": "North Peak Safety",
                "line_items": [
                    {
                        "sku": "NP-100",
                        "description": "Protective goggles set",
                        "quantity": 3,
                        "unit_price": 18.0,
                        "total_price": 54.0,
                    },
                    {
                        "sku": "NP-200",
                        "description": "Spill kit refill",
                        "quantity": 1,
                        "unit_price": 22.0,
                        "total_price": 22.0,
                    },
                ],
            },
            existing_invoice_numbers=[],
            pilot_context=build_pilot_context(
                invoice_document_id="invoice-5005",
                purchase_order_document_id="po-5005",
                invoice_review_state="needs_human_review",
            ),
        )
    )

    assert result.status == "matched"
    assert result.mismatch_count == 0


def test_verify_endpoint_blocks_incomplete_extraction_payloads():
    with pytest.raises(HTTPException) as raised:
        verify_invoice(
            RawVerificationRequest(
                invoice={
                    "supplier_name": "Acme Supplies",
                    "invoice_date": "2026-03-18",
                    "line_items": [],
                    "total": 113.4,
                },
                purchase_order={
                    "po_number": "PO-2001",
                    "supplier_name": "Acme Supplies",
                    "line_items": [],
                },
                existing_invoice_numbers=[],
                pilot_context=build_pilot_context(
                    invoice_status="partial",
                    invoice_review_state="needs_human_review",
                ),
            )
        )

    assert raised.value.status_code == 422
    assert "Invoice is not ready for verification" in raised.value.detail
    assert "invoice_number" in raised.value.detail


def test_verify_endpoint_blocks_ambiguous_line_items_before_verification():
    with pytest.raises(HTTPException) as raised:
        verify_invoice(
            RawVerificationRequest(
                invoice={
                    "invoice_number": "INV-3300",
                    "supplier_name": "Acme Supplies",
                    "invoice_date": "2026-03-18",
                    "subtotal": 55.0,
                    "tax": 4.4,
                    "total": 59.4,
                    "line_items": [
                        {
                            "sku": "SKU-001",
                            "description": "Industrial Bolts",
                            "quantity": 10,
                            "unit_price": 5.5,
                            "total_price": 55.0,
                        }
                    ],
                    "verification_blocked_reasons": [
                        "One or more line items could not be parsed reliably. Review line_items before verification."
                    ],
                },
                purchase_order={
                    "po_number": "PO-3300",
                    "supplier_name": "Acme Supplies",
                    "line_items": [
                        {
                            "sku": "SKU-001",
                            "description": "Industrial Bolts",
                            "quantity": 10,
                            "unit_price": 5.5,
                            "total_price": 55.0,
                        }
                    ],
                },
                existing_invoice_numbers=[],
                pilot_context=build_pilot_context(
                    invoice_document_id="invoice-3300",
                    purchase_order_document_id="po-3300",
                    invoice_review_state="needs_human_review",
                ),
            )
        )

    assert raised.value.status_code == 422
    assert "Invoice is not ready for verification" in raised.value.detail
    assert "could not be parsed reliably" in raised.value.detail


def test_verify_endpoint_blocks_ambiguous_description_based_fallback():
    with pytest.raises(HTTPException) as raised:
        verify_invoice(
            RawVerificationRequest(
                invoice={
                    "invoice_number": "INV-5100",
                    "supplier_name": "North Peak Safety",
                    "invoice_date": "2026-03-22",
                    "subtotal": 108.0,
                    "tax": 8.64,
                    "total": 116.64,
                    "line_items": [
                        {
                            "description": "Service fee",
                            "quantity": 3,
                            "unit_price": 18.0,
                            "total_price": 54.0,
                        },
                        {
                            "description": "Service fee",
                            "quantity": 3,
                            "unit_price": 18.0,
                            "total_price": 54.0,
                        },
                    ],
                },
                purchase_order={
                    "po_number": "PO-5100",
                    "supplier_name": "North Peak Safety",
                    "line_items": [
                        {
                            "sku": "NP-100",
                            "description": "Service fee",
                            "quantity": 3,
                            "unit_price": 18.0,
                            "total_price": 54.0,
                        },
                        {
                            "sku": "NP-200",
                            "description": "Service fee",
                            "quantity": 3,
                            "unit_price": 18.0,
                            "total_price": 54.0,
                        },
                    ],
                },
                existing_invoice_numbers=[],
                pilot_context=build_pilot_context(
                    invoice_document_id="invoice-5100",
                    purchase_order_document_id="po-5100",
                    invoice_review_state="needs_human_review",
                ),
            )
        )

    assert raised.value.status_code == 422
    assert "description-based fallback matching" in raised.value.detail.lower()


def test_verify_endpoint_requires_document_linkage_in_pilot_mode():
    with pytest.raises(HTTPException) as raised:
        verify_invoice(
            RawVerificationRequest(
                invoice={
                    "invoice_number": "INV-1001",
                    "supplier_name": "Acme Supplies",
                    "invoice_date": "2026-03-18",
                    "subtotal": 55.0,
                    "tax": 4.4,
                    "total": 59.4,
                    "line_items": [
                        {
                            "sku": "SKU-001",
                            "description": "Industrial Bolts",
                            "quantity": 10,
                            "unit_price": 5.5,
                            "total_price": 55.0,
                        }
                    ],
                },
                purchase_order={
                    "po_number": "PO-1001",
                    "supplier_name": "Acme Supplies",
                    "line_items": [
                        {
                            "sku": "SKU-001",
                            "description": "Industrial Bolts",
                            "quantity": 10,
                            "unit_price": 5.5,
                            "total_price": 55.0,
                        }
                    ],
                },
                existing_invoice_numbers=[],
            )
        )

    assert raised.value.status_code == 422
    assert "Pilot mode requires uploaded invoice and purchase order documents" in raised.value.detail
