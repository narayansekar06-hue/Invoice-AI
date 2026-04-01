from __future__ import annotations

from typing import Optional

from pypdf import PdfReader

from app.services.extraction.base import (
    DocumentExtractionLimitError,
    DocumentExtractor,
    StoredDocument,
)
from app.services.extraction.models import ExtractionResponse
from app.services.extraction.ocr.base import OcrProviderError, OcrTextProvider
from app.services.extraction.parsers.rule_based import RuleBasedStructuredParser


class PdfTextDocumentExtractor(DocumentExtractor):
    def __init__(
        self,
        ocr_provider: Optional[OcrTextProvider] = None,
        max_page_count: int = 20,
    ) -> None:
        self.parser = RuleBasedStructuredParser()
        self.ocr_provider = ocr_provider
        self.max_page_count = max(1, max_page_count)

    def extract(self, stored_document: StoredDocument) -> ExtractionResponse:
        try:
            raw_text = self._extract_direct_pdf_text(stored_document)
            if raw_text:
                return self._parse_text(
                    stored_document=stored_document,
                    raw_text=raw_text,
                    text_source="direct_pdf_text",
                )

            if self.ocr_provider is not None:
                try:
                    ocr_text = (self.ocr_provider.extract_text(stored_document) or "").strip()
                except OcrProviderError as exc:
                    return self._build_ocr_required_response(
                        stored_document=stored_document,
                        warning=str(exc),
                    )

                if ocr_text:
                    return self._parse_text(
                        stored_document=stored_document,
                        raw_text=ocr_text,
                        text_source="ocr",
                    )

                return self._build_ocr_required_response(
                    stored_document=stored_document,
                    warning=(
                        "No extractable text was found in this PDF, and OCR did not return usable text."
                    ),
                )

            return self._build_ocr_required_response(
                stored_document=stored_document,
                warning=(
                    "No extractable text was found in this PDF. OCR is required for scanned or image-based documents."
                ),
            )
        except DocumentExtractionLimitError:
            raise
        except Exception:
            return self._build_ocr_required_response(
                stored_document=stored_document,
                warning=(
                    "Direct PDF text extraction failed. OCR is required for this document type or PDF encoding."
                ),
            )

    def _extract_direct_pdf_text(self, stored_document: StoredDocument) -> str:
        reader = PdfReader(stored_document.source_file.stored_path)
        page_count = len(reader.pages)
        if page_count > self.max_page_count:
            raise DocumentExtractionLimitError(
                (
                    "PDF page limit exceeded. "
                    f"Maximum allowed is {self.max_page_count} pages; received {page_count}."
                )
            )
        extracted_pages = []

        for page in reader.pages:
            page_text = (page.extract_text() or "").strip()
            if page_text:
                extracted_pages.append(page_text)

        return "\n\n".join(extracted_pages).strip()

    def _parse_text(
        self,
        stored_document: StoredDocument,
        raw_text: str,
        text_source: str,
    ) -> ExtractionResponse:
        parsed_document = self.parser.parse(stored_document.document_type, raw_text)

        return ExtractionResponse(
            document_type=stored_document.document_type,
            status=parsed_document.status,
            text_source=text_source,
            warnings=parsed_document.warnings,
            confidence_notes=parsed_document.confidence_notes,
            source_file=stored_document.source_file,
            extracted_data=parsed_document.extracted_data,
        )

    def _build_ocr_required_response(
        self,
        stored_document: StoredDocument,
        warning: str,
    ) -> ExtractionResponse:
        return ExtractionResponse(
            document_type=stored_document.document_type,
            status="ocr_required",
            text_source="ocr_required",
            warnings=[warning],
            confidence_notes=[],
            source_file=stored_document.source_file,
            extracted_data={},
        )
