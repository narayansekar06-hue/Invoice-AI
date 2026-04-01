from app.models import Invoice, PurchaseOrder
from app.services.verifier import verify_invoice_against_po


def make_invoice(**overrides):
    payload = {
        "invoice_number": "INV-1001",
        "supplier_name": "Acme Supplies",
        "invoice_date": "2026-03-18",
        "line_items": [
            {
                "sku": "SKU-001",
                "description": "Industrial bolts",
                "quantity": 10,
                "unit_price": 5.5,
                "total_price": 55,
            }
        ],
        "subtotal": 55,
        "tax": 4.4,
        "total": 59.4,
    }
    payload.update(overrides)
    return Invoice(**payload)


def make_purchase_order(**overrides):
    payload = {
        "po_number": "PO-1001",
        "supplier_name": "Acme Supplies",
        "line_items": [
            {
                "sku": "SKU-001",
                "description": "Industrial bolts",
                "quantity": 10,
                "unit_price": 5.5,
                "total_price": 55,
            }
        ],
    }
    payload.update(overrides)
    return PurchaseOrder(**payload)


def test_verifier_reports_match_when_invoice_aligns_with_po():
    result = verify_invoice_against_po(
        invoice=make_invoice(),
        purchase_order=make_purchase_order(),
        existing_invoice_numbers=["INV-0001"],
    )

    assert result.status == "matched"
    assert result.mismatch_count == 0
    assert result.mismatches == []


def test_verifier_flags_duplicate_and_missing_po():
    result = verify_invoice_against_po(
        invoice=make_invoice(),
        purchase_order=None,
        existing_invoice_numbers=["INV-1001"],
    )

    assert result.status == "mismatch"
    assert [mismatch.code for mismatch in result.mismatches] == [
        "duplicate_invoice",
        "missing_po",
    ]


def test_verifier_flags_quantity_and_price_mismatches():
    invoice = make_invoice(
        line_items=[
            {
                "sku": "SKU-001",
                "description": "Industrial bolts",
                "quantity": 12,
                "unit_price": 5.75,
                "total_price": 69,
            }
        ]
    )

    result = verify_invoice_against_po(
        invoice=invoice,
        purchase_order=make_purchase_order(),
        existing_invoice_numbers=[],
    )

    assert result.status == "mismatch"
    assert [mismatch.code for mismatch in result.mismatches] == [
        "quantity_mismatch",
        "price_mismatch",
        "price_mismatch",
    ]


def test_verifier_flags_sku_mismatches_in_both_directions():
    invoice = make_invoice(
        line_items=[
            {
                "sku": "SKU-404",
                "description": "Unexpected line",
                "quantity": 2,
                "unit_price": 7,
                "total_price": 14,
            }
        ]
    )

    result = verify_invoice_against_po(
        invoice=invoice,
        purchase_order=make_purchase_order(),
        existing_invoice_numbers=[],
    )

    assert result.status == "mismatch"
    assert [mismatch.code for mismatch in result.mismatches] == [
        "sku_mismatch",
        "sku_mismatch",
    ]
