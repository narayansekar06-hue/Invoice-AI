from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from app.models import Invoice, Mismatch, PurchaseOrder, VerificationResponse


def _to_decimal(value: float) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"))


def _values_match(invoice_value: float, po_value: float) -> bool:
    return _to_decimal(invoice_value) == _to_decimal(po_value)


def verify_invoice_against_po(
    invoice: Invoice,
    purchase_order: Optional[PurchaseOrder],
    existing_invoice_numbers: Optional[list[str]] = None,
) -> VerificationResponse:
    mismatches: list[Mismatch] = []
    invoice_history = set(existing_invoice_numbers or [])

    if invoice.invoice_number in invoice_history:
        mismatches.append(
            Mismatch(
                code="duplicate_invoice",
                message=f"Invoice {invoice.invoice_number} already exists in the processed invoice history.",
            )
        )

    if purchase_order is None:
        mismatches.append(
            Mismatch(
                code="missing_po",
                message=f"No purchase order was supplied for invoice {invoice.invoice_number}.",
            )
        )
        return VerificationResponse(
            status="mismatch",
            invoice_number=invoice.invoice_number,
            mismatch_count=len(mismatches),
            mismatches=mismatches,
            checked_at=datetime.now(timezone.utc),
        )

    po_by_sku = {line_item.sku: line_item for line_item in purchase_order.line_items}
    matched_skus: set[str] = set()

    for invoice_item in invoice.line_items:
        po_item = po_by_sku.get(invoice_item.sku)

        if po_item is None:
            mismatches.append(
                Mismatch(
                    code="sku_mismatch",
                    sku=invoice_item.sku,
                    message=f"SKU {invoice_item.sku} does not exist on purchase order {purchase_order.po_number}.",
                )
            )
            continue

        matched_skus.add(invoice_item.sku)

        if not _values_match(invoice_item.quantity, po_item.quantity):
            mismatches.append(
                Mismatch(
                    code="quantity_mismatch",
                    sku=invoice_item.sku,
                    invoice_value=invoice_item.quantity,
                    po_value=po_item.quantity,
                    message=(
                        f"Quantity mismatch for SKU {invoice_item.sku}: "
                        f"invoice has {invoice_item.quantity}, PO has {po_item.quantity}."
                    ),
                )
            )

        if not _values_match(invoice_item.unit_price, po_item.unit_price):
            mismatches.append(
                Mismatch(
                    code="price_mismatch",
                    sku=invoice_item.sku,
                    invoice_value=invoice_item.unit_price,
                    po_value=po_item.unit_price,
                    message=(
                        f"Unit price mismatch for SKU {invoice_item.sku}: "
                        f"invoice has {invoice_item.unit_price}, PO has {po_item.unit_price}."
                    ),
                )
            )

        if not _values_match(invoice_item.total_price, po_item.total_price):
            mismatches.append(
                Mismatch(
                    code="price_mismatch",
                    sku=invoice_item.sku,
                    invoice_value=invoice_item.total_price,
                    po_value=po_item.total_price,
                    message=(
                        f"Total price mismatch for SKU {invoice_item.sku}: "
                        f"invoice has {invoice_item.total_price}, PO has {po_item.total_price}."
                    ),
                )
            )

    for po_item in purchase_order.line_items:
        if po_item.sku not in matched_skus:
            mismatches.append(
                Mismatch(
                    code="sku_mismatch",
                    sku=po_item.sku,
                    message=f"PO line SKU {po_item.sku} is missing from invoice {invoice.invoice_number}.",
                )
            )

    status = "matched" if not mismatches else "mismatch"

    return VerificationResponse(
        status=status,
        invoice_number=invoice.invoice_number,
        mismatch_count=len(mismatches),
        mismatches=mismatches,
        checked_at=datetime.now(timezone.utc),
    )
