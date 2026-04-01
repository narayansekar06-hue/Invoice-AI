from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from app.services.extraction.models import DocumentType


@dataclass
class ParsedDocumentResult:
    status: str
    extracted_data: dict[str, Any]
    warnings: list[str] = field(default_factory=list)
    confidence_notes: list[str] = field(default_factory=list)


class StructuredDocumentParser(Protocol):
    def parse(self, document_type: DocumentType, raw_text: str) -> ParsedDocumentResult:
        ...

