from __future__ import annotations

from typing import Mapping, Optional

from app.services.extraction.base import StoredDocument
from app.services.extraction.models import DocumentType
from app.services.extraction.ocr.base import OcrTextProvider


class MockOcrTextProvider(OcrTextProvider):
    def __init__(
        self,
        responses_by_filename: Optional[Mapping[str, str]] = None,
        responses_by_document_type: Optional[Mapping[DocumentType, str]] = None,
    ) -> None:
        self.responses_by_filename = dict(responses_by_filename or {})
        self.responses_by_document_type = dict(responses_by_document_type or {})

    def extract_text(self, stored_document: StoredDocument) -> Optional[str]:
        filename = stored_document.source_file.original_filename
        if filename in self.responses_by_filename:
            return self.responses_by_filename[filename]

        return self.responses_by_document_type.get(stored_document.document_type)
