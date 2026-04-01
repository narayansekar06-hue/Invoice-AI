from __future__ import annotations

from typing import Optional, Protocol

from app.services.extraction.base import StoredDocument


class OcrProviderError(RuntimeError):
    pass


class OcrTextProvider(Protocol):
    def extract_text(self, stored_document: StoredDocument) -> Optional[str]:
        ...
