from __future__ import annotations

from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field


class DocumentType(str, Enum):
    INVOICE = "invoice"
    PURCHASE_ORDER = "purchase_order"


class StoredFileInfo(BaseModel):
    original_filename: str
    content_type: str
    stored_path: str
    size_bytes: int = Field(..., ge=0)


class ExtractionResponse(BaseModel):
    request_id: Optional[str] = None
    document_type: DocumentType
    status: str
    text_source: Optional[str] = None
    warnings: list[str] = Field(default_factory=list)
    confidence_notes: list[str] = Field(default_factory=list)
    source_file: StoredFileInfo
    extracted_data: dict[str, Any]
