from __future__ import annotations

import ipaddress
import os
import secrets
from typing import Optional
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware

from app.models import RawVerificationRequest, VerificationResponse
from app.services.extraction.base import (
    DocumentExtractionLimitError,
    delete_stored_document_file,
    persist_pdf_upload,
    prune_stale_uploads,
)
from app.services.extraction.ocr.mock import MockOcrTextProvider
from app.services.extraction.ocr.tesseract import TesseractOcrProvider
from app.services.extraction.pdf_text import PdfTextDocumentExtractor
from app.services.extraction.models import DocumentType, ExtractionResponse
from app.services.pilot_log import (
    build_pilot_metrics_summary,
    log_extraction_decision,
    log_verification_decision,
    read_pilot_log_entries,
)
from app.services.verification_adapter import (
    VerificationNormalizationError,
    normalize_verification_request,
)
from app.services.verifier import verify_invoice_against_po


DEFAULT_ALLOWED_ORIGINS = (
    "http://localhost:3000",
    "http://127.0.0.1:3000",
)


def _read_allowed_origins_from_environment() -> list[str]:
    configured_origins = os.getenv("BACKEND_CORS_ALLOWED_ORIGINS")
    if configured_origins is None:
        return list(DEFAULT_ALLOWED_ORIGINS)

    return [
        origin.strip()
        for origin in configured_origins.split(",")
        if origin.strip()
    ]


app = FastAPI(
    title="Invoice PO Verifier API",
    version="0.1.0",
    description="Verify extracted supplier invoices against purchase orders.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_read_allowed_origins_from_environment(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

PILOT_API_KEY_HEADER = "X-Pilot-Key"
REQUEST_ID_HEADER = "X-Request-ID"
DEFAULT_MAX_PDF_UPLOAD_BYTES = 10 * 1024 * 1024
DEFAULT_MAX_PDF_PAGE_COUNT = 20
DEFAULT_OCR_TIMEOUT_SECONDS = 20
DEFAULT_UPLOAD_RETENTION_SECONDS = 24 * 60 * 60
DEFAULT_DELETE_UPLOAD_AFTER_EXTRACTION = True
DEFAULT_PILOT_MODE = True


def _read_int_from_environment(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _read_bool_from_environment(name: str, default: bool) -> bool:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default

    normalized_value = raw_value.strip().lower()
    if normalized_value in {"1", "true", "yes", "on"}:
        return True
    if normalized_value in {"0", "false", "no", "off"}:
        return False
    return default


def _resolve_request_host(request: Request) -> Optional[str]:
    if request.client and request.client.host:
        return request.client.host

    return None


def _resolve_request_id(x_request_id: Optional[str]) -> str:
    if not isinstance(x_request_id, str):
        return f"req_{uuid4().hex}"

    normalized_request_id = x_request_id.strip()
    if normalized_request_id:
        return normalized_request_id

    return f"req_{uuid4().hex}"


def _is_demo_mode() -> bool:
    return _read_bool_from_environment("DEMO_MODE", False) or _read_bool_from_environment(
        "DEV_MODE",
        False,
    )


def _is_pilot_mode() -> bool:
    if _is_demo_mode():
        return False

    return _read_bool_from_environment("PILOT_MODE", DEFAULT_PILOT_MODE)


def _has_uploaded_document_linkage(pilot_context: Optional[dict[str, object]]) -> bool:
    if not isinstance(pilot_context, dict):
        return False

    invoice_context = pilot_context.get("invoice")
    purchase_order_context = pilot_context.get("purchase_order")

    if not isinstance(invoice_context, dict) or not isinstance(purchase_order_context, dict):
        return False

    return bool(
        str(invoice_context.get("document_id") or "").strip()
        and str(purchase_order_context.get("document_id") or "").strip()
    )


def _is_loopback_host(host: Optional[str]) -> bool:
    if not host:
        return False

    normalized_host = host.strip().lower()
    if normalized_host in {"localhost", "testclient"}:
        return True

    try:
        return ipaddress.ip_address(normalized_host).is_loopback
    except ValueError:
        return False


def require_pilot_access(
    request: Request,
    x_pilot_key: Optional[str] = Header(None, alias=PILOT_API_KEY_HEADER),
) -> None:
    configured_key = os.getenv("PILOT_API_KEY", "").strip()

    if configured_key:
        provided_key = (x_pilot_key or "").strip()
        if not provided_key or not secrets.compare_digest(provided_key, configured_key):
            raise HTTPException(
                status_code=401,
                detail=f"Unauthorized. Provide a valid {PILOT_API_KEY_HEADER} header.",
            )
        return

    if _is_loopback_host(_resolve_request_host(request)):
        return

    raise HTTPException(
        status_code=403,
        detail=(
            "Pilot API access is limited to localhost until PILOT_API_KEY is configured."
        ),
    )


def create_document_extractor_from_environment() -> PdfTextDocumentExtractor:
    ocr_provider_name = os.getenv("OCR_PROVIDER", "").strip().lower()
    max_page_count = max(
        1,
        _read_int_from_environment("MAX_PDF_PAGE_COUNT", DEFAULT_MAX_PDF_PAGE_COUNT),
    )

    if ocr_provider_name == "tesseract":
        return PdfTextDocumentExtractor(
            ocr_provider=TesseractOcrProvider(
                tesseract_cmd=os.getenv("TESSERACT_CMD", "tesseract"),
                pdftoppm_cmd=os.getenv("PDFTOPPM_CMD", "pdftoppm"),
                lang=os.getenv("TESSERACT_LANG", "eng"),
                dpi=_read_int_from_environment("TESSERACT_DPI", 300),
                timeout_seconds=_read_int_from_environment(
                    "OCR_TIMEOUT_SECONDS",
                    DEFAULT_OCR_TIMEOUT_SECONDS,
                ),
            ),
            max_page_count=max_page_count,
        )

    if ocr_provider_name == "mock":
        return PdfTextDocumentExtractor(
            ocr_provider=MockOcrTextProvider(),
            max_page_count=max_page_count,
        )

    return PdfTextDocumentExtractor(max_page_count=max_page_count)


document_extractor = create_document_extractor_from_environment()


@app.get("/api/health")
def healthcheck() -> dict[str, str]:
    return {"status": "ok"}


@app.post(
    "/api/extract/{document_type}",
    response_model=ExtractionResponse,
    dependencies=[Depends(require_pilot_access)],
)
async def extract_document(
    document_type: DocumentType,
    request: Request,
    x_upload_filename: Optional[str] = Header(None, alias="X-Upload-Filename"),
    x_request_id: Optional[str] = Header(None, alias=REQUEST_ID_HEADER),
) -> ExtractionResponse:
    request_id = _resolve_request_id(x_request_id)
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()

    if content_type != "application/pdf":
        raise HTTPException(status_code=415, detail="Only PDF uploads are supported right now.")

    file_bytes = await request.body()

    if not file_bytes:
        raise HTTPException(status_code=400, detail="Uploaded PDF was empty.")

    max_upload_bytes = max(
        1,
        _read_int_from_environment("MAX_PDF_UPLOAD_BYTES", DEFAULT_MAX_PDF_UPLOAD_BYTES),
    )
    if len(file_bytes) > max_upload_bytes:
        raise HTTPException(
            status_code=413,
            detail=(
                "PDF upload size limit exceeded. "
                f"Maximum allowed is {max_upload_bytes} bytes; received {len(file_bytes)}."
            ),
        )

    stored_document = persist_pdf_upload(
        document_type=document_type,
        original_filename=x_upload_filename or f"{document_type.value}.pdf",
        content_type=content_type,
        file_bytes=file_bytes,
    )

    try:
        extraction_response = document_extractor.extract(stored_document).model_copy(
            update={"request_id": request_id}
        )
    except DocumentExtractionLimitError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    finally:
        if _read_bool_from_environment(
            "DELETE_UPLOAD_AFTER_EXTRACTION",
            DEFAULT_DELETE_UPLOAD_AFTER_EXTRACTION,
        ):
            delete_stored_document_file(stored_document)

        prune_stale_uploads(
            _read_int_from_environment(
                "UPLOAD_RETENTION_SECONDS",
                DEFAULT_UPLOAD_RETENTION_SECONDS,
            )
        )
    log_extraction_decision(extraction_response, request_id)
    return extraction_response


@app.get("/api/pilot/logs", dependencies=[Depends(require_pilot_access)])
def get_pilot_logs(
    limit: int = 200,
    x_request_id: Optional[str] = Header(None, alias=REQUEST_ID_HEADER),
) -> dict[str, object]:
    return {
        "request_id": _resolve_request_id(x_request_id),
        "entries": read_pilot_log_entries(limit=max(1, min(limit, 1000))),
    }


@app.get("/api/pilot/metrics", dependencies=[Depends(require_pilot_access)])
def get_pilot_metrics(
    x_request_id: Optional[str] = Header(None, alias=REQUEST_ID_HEADER),
) -> dict[str, object]:
    return {
        "request_id": _resolve_request_id(x_request_id),
        **build_pilot_metrics_summary(),
    }


@app.post(
    "/api/verify",
    response_model=VerificationResponse,
    dependencies=[Depends(require_pilot_access)],
)
def verify_invoice(
    payload: RawVerificationRequest,
    x_request_id: Optional[str] = Header(None, alias=REQUEST_ID_HEADER),
) -> VerificationResponse:
    request_id = _resolve_request_id(x_request_id)
    pilot_context = payload.pilot_context.model_dump() if payload.pilot_context else None

    if _is_pilot_mode() and not _has_uploaded_document_linkage(pilot_context):
        blocked_reason = (
            "Pilot mode requires uploaded invoice and purchase order documents before verification."
        )
        log_verification_decision(
            request_id=request_id,
            pilot_context=pilot_context,
            verification_result="blocked",
            blocked_reason=blocked_reason,
        )
        raise HTTPException(status_code=422, detail=blocked_reason)

    try:
        normalized_payload = normalize_verification_request(
            invoice_data=payload.invoice,
            purchase_order_data=payload.purchase_order,
            existing_invoice_numbers=payload.existing_invoice_numbers,
        )
    except VerificationNormalizationError as exc:
        log_verification_decision(
            request_id=request_id,
            pilot_context=pilot_context,
            verification_result="blocked",
            blocked_reason=str(exc),
        )
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    verification_response = verify_invoice_against_po(
        invoice=normalized_payload.invoice,
        purchase_order=normalized_payload.purchase_order,
        existing_invoice_numbers=normalized_payload.existing_invoice_numbers,
    ).model_copy(update={"request_id": request_id})
    log_verification_decision(
        request_id=request_id,
        pilot_context=pilot_context,
        verification_result=verification_response.status,
        blocked_reason=None,
    )
    return verification_response
