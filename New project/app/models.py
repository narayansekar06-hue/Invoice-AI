from __future__ import annotations

from datetime import date, datetime
from typing import Any, Optional

from pydantic import BaseModel, Field


class LineItem(BaseModel):
    sku: str = Field(..., min_length=1)
    description: Optional[str] = None
    quantity: float = Field(..., gt=0)
    unit_price: float = Field(..., ge=0)
    total_price: float = Field(..., ge=0)


class Invoice(BaseModel):
    invoice_number: str = Field(..., min_length=1)
    supplier_name: str = Field(..., min_length=1)
    invoice_date: date
    line_items: list[LineItem] = Field(default_factory=list)
    subtotal: float = Field(..., ge=0)
    tax: float = Field(..., ge=0)
    total: float = Field(..., ge=0)


class PurchaseOrder(BaseModel):
    po_number: str = Field(..., min_length=1)
    supplier_name: str = Field(..., min_length=1)
    line_items: list[LineItem] = Field(default_factory=list)


class PilotDocumentContext(BaseModel):
    document_id: Optional[str] = None
    filename: Optional[str] = None
    extraction_status: Optional[str] = None
    review_state: Optional[str] = None
    text_source: Optional[str] = None
    fallback_modes: list[str] = Field(default_factory=list)


class PilotContext(BaseModel):
    invoice: Optional[PilotDocumentContext] = None
    purchase_order: Optional[PilotDocumentContext] = None


class RawVerificationRequest(BaseModel):
    invoice: dict[str, Any]
    purchase_order: Optional[dict[str, Any]] = None
    existing_invoice_numbers: list[str] = Field(default_factory=list)
    pilot_context: Optional[PilotContext] = None


class VerificationRequest(BaseModel):
    invoice: Invoice
    purchase_order: Optional[PurchaseOrder] = None
    existing_invoice_numbers: list[str] = Field(default_factory=list)


class Mismatch(BaseModel):
    code: str
    message: str
    sku: Optional[str] = None
    invoice_value: Optional[float] = None
    po_value: Optional[float] = None


class VerificationResponse(BaseModel):
    request_id: Optional[str] = None
    status: str
    invoice_number: str
    mismatch_count: int
    mismatches: list[Mismatch]
    checked_at: datetime
