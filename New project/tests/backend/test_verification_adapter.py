import pytest

from app.services.verification_adapter import (
    VerificationNormalizationError,
    normalize_verification_request,
)


def to_dict(model):
    if hasattr(model, "model_dump"):
        return model.model_dump()
    return model.dict()


def test_matching_parsed_extraction_normalizes_into_verifier_shape():
    normalized = normalize_verification_request(
        invoice_data={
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
                    "confidence": "high",
                }
            ],
        },
        purchase_order_data={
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
                }
            ],
        },
        existing_invoice_numbers=["INV-0001"],
    )

    normalized_invoice = to_dict(normalized.invoice)
    normalized_purchase_order = to_dict(normalized.purchase_order)

    assert set(normalized_invoice) == {
        "invoice_number",
        "supplier_name",
        "invoice_date",
        "line_items",
        "subtotal",
        "tax",
        "total",
    }
    assert set(normalized_purchase_order) == {"po_number", "supplier_name", "line_items"}
    assert normalized.invoice.invoice_number == "INV-1001"
    assert normalized.purchase_order.po_number == "PO-2001"
    assert normalized.existing_invoice_numbers == ["INV-0001"]


def test_mismatch_parsed_extraction_normalizes_line_item_aliases():
    normalized = normalize_verification_request(
        invoice_data={
            "invoice_number": "INV-2002",
            "supplier_name": "Northwind Industrial",
            "invoice_date": "2026-03-19",
            "subtotal": 23.75,
            "tax": 1.9,
            "total": 25.65,
            "line_items": [
                {
                    "item_code": "SKU-100",
                    "description": "Steel Washers",
                    "quantity": "3",
                    "unit_price": "3.25",
                    "line_total": "9.75",
                }
            ],
        },
        purchase_order_data={
            "po_number": "PO-4002",
            "supplier_name": "Northwind Industrial",
            "line_items": [
                {
                    "item_code": "SKU-100",
                    "quantity": 2,
                    "unit_price": 3.25,
                    "line_total": 6.5,
                }
            ],
        },
    )

    assert normalized.invoice.line_items[0].sku == "SKU-100"
    assert normalized.invoice.line_items[0].total_price == 9.75
    assert normalized.purchase_order.line_items[0].sku == "SKU-100"
    assert normalized.purchase_order.line_items[0].total_price == 6.5


def test_description_based_fallback_normalizes_unique_structured_line_items():
    normalized = normalize_verification_request(
        invoice_data={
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
        purchase_order_data={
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
    )

    assert normalized.invoice.line_items[0].sku == "DESC::protective-goggles-set"
    assert normalized.purchase_order.line_items[0].sku == "DESC::protective-goggles-set"
    assert normalized.invoice.line_items[1].sku == "DESC::spill-kit-refill"
    assert normalized.purchase_order.line_items[1].sku == "DESC::spill-kit-refill"


def test_incomplete_extraction_is_blocked_before_verification():
    with pytest.raises(VerificationNormalizationError) as raised:
        normalize_verification_request(
            invoice_data={
                "supplier_name": "Acme Supplies",
                "invoice_date": "2026-03-18",
                "line_items": [],
                "total": 113.4,
            },
            purchase_order_data={
                "po_number": "PO-2001",
                "supplier_name": "Acme Supplies",
                "line_items": [],
            },
        )

    assert "Invoice is not ready for verification" in str(raised.value)
    assert "invoice_number" in str(raised.value)
    assert "subtotal" in str(raised.value)
    assert "tax" in str(raised.value)


def test_invalid_line_items_are_blocked_before_verification():
    with pytest.raises(VerificationNormalizationError) as raised:
        normalize_verification_request(
            invoice_data={
                "invoice_number": "INV-3001",
                "supplier_name": "Acme Supplies",
                "invoice_date": "2026-03-18",
                "subtotal": 20.0,
                "tax": 1.6,
                "total": 21.6,
                "line_items": [
                    {
                        "description": "Broken row",
                        "quantity": 2,
                        "unit_price": 10.0,
                    }
                ],
            },
            purchase_order_data=None,
    )

    assert "invoice.line_items[0]" in str(raised.value)
    assert "total_price/line_total" in str(raised.value)


def test_missing_verifier_ready_line_items_are_blocked_before_verification():
    with pytest.raises(VerificationNormalizationError) as raised:
        normalize_verification_request(
            invoice_data={
                "invoice_number": "INV-3100",
                "supplier_name": "Acme Supplies",
                "invoice_date": "2026-03-18",
                "subtotal": 55.0,
                "tax": 4.4,
                "total": 59.4,
                "line_items": [],
            },
            purchase_order_data={
                "po_number": "PO-3100",
                "supplier_name": "Acme Supplies",
                "line_items": [
                    {
                        "sku": "SKU-001",
                        "quantity": 10,
                        "unit_price": 5.5,
                        "total_price": 55.0,
                    }
                ],
            },
        )

    assert "Invoice is not ready for verification" in str(raised.value)
    assert "Missing verifier-ready line_items" in str(raised.value)


def test_ambiguous_line_items_are_blocked_before_verification():
    with pytest.raises(VerificationNormalizationError) as raised:
        normalize_verification_request(
            invoice_data={
                "invoice_number": "INV-3200",
                "supplier_name": "Acme Supplies",
                "invoice_date": "2026-03-18",
                "subtotal": 55.0,
                "tax": 4.4,
                "total": 59.4,
                "line_items": [
                    {
                        "sku": "SKU-001",
                        "quantity": 10,
                        "unit_price": 5.5,
                        "total_price": 55.0,
                    }
                ],
                "verification_blocked_reasons": [
                    "One or more line items could not be parsed reliably. Review line_items before verification."
                ],
            },
            purchase_order_data={
                "po_number": "PO-3200",
                "supplier_name": "Acme Supplies",
                "line_items": [
                    {
                        "sku": "SKU-001",
                        "quantity": 10,
                        "unit_price": 5.5,
                        "total_price": 55.0,
                    }
                ],
            },
        )

    assert "Invoice is not ready for verification" in str(raised.value)
    assert "could not be parsed reliably" in str(raised.value)


def test_ambiguous_description_based_fallback_is_blocked_before_verification():
    with pytest.raises(VerificationNormalizationError) as raised:
        normalize_verification_request(
            invoice_data={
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
            purchase_order_data={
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
        )

    assert "description-based fallback matching is too ambiguous" in str(raised.value).lower()
