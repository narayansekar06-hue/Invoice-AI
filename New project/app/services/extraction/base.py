from __future__ import annotations

import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from uuid import uuid4

from app.services.extraction.models import DocumentType, ExtractionResponse, StoredFileInfo

UPLOAD_DIRECTORY = Path(tempfile.gettempdir()) / "invoice-po-verifier-uploads"


def get_upload_directory() -> Path:
    configured_directory = os.getenv("UPLOAD_STORAGE_DIR", "").strip()
    if configured_directory:
        return Path(configured_directory).expanduser()

    return UPLOAD_DIRECTORY


class DocumentExtractionLimitError(Exception):
    def __init__(self, message: str, status_code: int = 413) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class StoredDocument:
    document_type: DocumentType
    source_file: StoredFileInfo


class DocumentExtractor(Protocol):
    def extract(self, stored_document: StoredDocument) -> ExtractionResponse:
        ...


def persist_pdf_upload(
    document_type: DocumentType,
    original_filename: str,
    content_type: str,
    file_bytes: bytes,
) -> StoredDocument:
    safe_name = Path(original_filename or f"{document_type.value}.pdf").name
    suffix = Path(safe_name).suffix if Path(safe_name).suffix.lower() == ".pdf" else ".pdf"

    upload_directory = get_upload_directory()
    upload_directory.mkdir(parents=True, exist_ok=True)

    stored_path = upload_directory / f"{document_type.value}-{uuid4().hex}{suffix}"
    stored_path.write_bytes(file_bytes)

    return StoredDocument(
        document_type=document_type,
        source_file=StoredFileInfo(
            original_filename=safe_name,
            content_type=content_type,
            stored_path=str(stored_path),
            size_bytes=len(file_bytes),
        ),
    )


def delete_stored_document_file(stored_document: StoredDocument) -> None:
    stored_path = Path(stored_document.source_file.stored_path)
    try:
        stored_path.unlink(missing_ok=True)
    except TypeError:
        if stored_path.exists():
            stored_path.unlink()


def prune_stale_uploads(max_age_seconds: int | None) -> int:
    upload_directory = get_upload_directory()
    if not upload_directory.exists() or max_age_seconds is None or max_age_seconds <= 0:
        return 0

    cutoff_timestamp = time.time() - max_age_seconds
    deleted_count = 0

    for candidate in upload_directory.glob("*.pdf"):
        try:
            if candidate.stat().st_mtime < cutoff_timestamp:
                candidate.unlink()
                deleted_count += 1
        except FileNotFoundError:
            continue

    return deleted_count
