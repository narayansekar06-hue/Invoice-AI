from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from app.services.extraction.models import ExtractionResponse

PILOT_LOG_DIRECTORY = Path(tempfile.gettempdir()) / "invoice-po-verifier-pilot"
PILOT_LOG_PATH = PILOT_LOG_DIRECTORY / "pilot-decisions.jsonl"
DEFAULT_PILOT_LOG_RETENTION_SECONDS = 7 * 24 * 60 * 60
DEFAULT_PILOT_LOG_MAX_BYTES = 1 * 1024 * 1024


def _read_int_from_environment(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def get_pilot_log_path() -> Path:
    configured_path = os.getenv("PILOT_LOG_PATH", "").strip()
    if configured_path:
        return Path(configured_path).expanduser()

    configured_directory = os.getenv("PILOT_LOG_DIR", "").strip()
    if configured_directory:
        return Path(configured_directory).expanduser() / "pilot-decisions.jsonl"

    return PILOT_LOG_PATH


def get_pilot_log_directory() -> Path:
    return get_pilot_log_path().parent


def append_pilot_log_entry(entry: dict[str, Any]) -> None:
    pilot_log_directory = get_pilot_log_directory()
    pilot_log_path = get_pilot_log_path()
    pilot_log_directory.mkdir(parents=True, exist_ok=True)
    payload = {
        "logged_at": datetime.now(timezone.utc).isoformat(),
        **entry,
    }
    with pilot_log_path.open("a", encoding="utf-8") as log_file:
        log_file.write(json.dumps(payload, ensure_ascii=True) + "\n")
    prune_pilot_log_entries()


def read_pilot_log_entries(limit: int = 200) -> list[dict[str, Any]]:
    prune_pilot_log_entries()
    entries = _load_all_pilot_log_entries()
    return list(reversed(entries[-limit:]))


def build_pilot_metrics_summary() -> dict[str, int]:
    entries = _load_all_pilot_log_entries()
    extraction_entries = [
        entry for entry in entries if entry.get("event_type") == "extraction"
    ]
    verification_entries = [
        entry for entry in entries if entry.get("event_type") == "verification"
    ]

    return {
        "total_extraction_events": len(extraction_entries),
        "total_verification_events": len(verification_entries),
        "extraction_complete_count": sum(
            entry.get("extraction_status") == "complete" for entry in extraction_entries
        ),
        "extraction_partial_count": sum(
            entry.get("extraction_status") == "partial" for entry in extraction_entries
        ),
        "extraction_blocked_count": sum(
            (
                entry.get("review_state") == "blocked"
                or entry.get("extraction_status") == "ocr_required"
            )
            for entry in extraction_entries
        ),
        "verification_matched_count": sum(
            entry.get("verification_result") == "matched"
            for entry in verification_entries
        ),
        "verification_mismatch_count": sum(
            entry.get("verification_result") == "mismatch"
            for entry in verification_entries
        ),
        "verification_blocked_count": sum(
            entry.get("verification_result") == "blocked"
            for entry in verification_entries
        ),
        "ocr_usage_count": sum(
            _entry_uses_fallback_mode(entry, "ocr") for entry in extraction_entries
        ),
        "description_based_fallback_count": sum(
            _entry_uses_fallback_mode(entry, "description_based_fallback")
            for entry in extraction_entries
        ),
        "needs_human_review_count": sum(
            entry.get("review_state") == "needs_human_review"
            for entry in extraction_entries
        ),
    }


def prune_pilot_log_entries(
    max_age_seconds: Optional[int] = None,
    max_bytes: Optional[int] = None,
) -> int:
    pilot_log_path = get_pilot_log_path()
    if not pilot_log_path.exists():
        return 0

    normalized_max_age_seconds = (
        _read_int_from_environment(
            "PILOT_LOG_RETENTION_SECONDS",
            DEFAULT_PILOT_LOG_RETENTION_SECONDS,
        )
        if max_age_seconds is None
        else max_age_seconds
    )
    normalized_max_bytes = (
        _read_int_from_environment("PILOT_LOG_MAX_BYTES", DEFAULT_PILOT_LOG_MAX_BYTES)
        if max_bytes is None
        else max_bytes
    )

    current_timestamp = datetime.now(timezone.utc)
    cutoff = (
        current_timestamp - timedelta(seconds=normalized_max_age_seconds)
        if normalized_max_age_seconds is not None and normalized_max_age_seconds > 0
        else None
    )

    original_lines = pilot_log_path.read_text(encoding="utf-8").splitlines()
    retained_entries: list[dict[str, Any]] = []

    for line in original_lines:
        stripped_line = line.strip()
        if not stripped_line:
            continue
        try:
            parsed_entry = json.loads(stripped_line)
        except json.JSONDecodeError:
            continue

        if cutoff is not None:
            logged_at = _parse_logged_at(parsed_entry.get("logged_at"))
            if logged_at is None or logged_at < cutoff:
                continue

        retained_entries.append(parsed_entry)

    serialized_lines = [json.dumps(entry, ensure_ascii=True) for entry in retained_entries]

    if normalized_max_bytes is not None and normalized_max_bytes > 0:
        total_size = 0
        bounded_lines: list[str] = []
        for line in reversed(serialized_lines):
            encoded_size = len((line + "\n").encode("utf-8"))
            if bounded_lines and total_size + encoded_size > normalized_max_bytes:
                break
            bounded_lines.append(line)
            total_size += encoded_size
        serialized_lines = list(reversed(bounded_lines))

    rewritten_content = "".join(f"{line}\n" for line in serialized_lines)
    original_content = "".join(f"{line}\n" for line in original_lines if line.strip())

    if rewritten_content == original_content:
        return 0

    pilot_log_directory = get_pilot_log_directory()
    pilot_log_directory.mkdir(parents=True, exist_ok=True)
    pilot_log_path.write_text(rewritten_content, encoding="utf-8")
    return max(0, len(original_lines) - len(serialized_lines))


def log_extraction_decision(response: ExtractionResponse, request_id: str) -> None:
    append_pilot_log_entry(
        {
            "request_id": request_id,
            "event_type": "extraction",
            "document_type": response.document_type.value,
            "document_id": extract_document_id(response.source_file.stored_path),
            "filename": response.source_file.original_filename,
            "extraction_status": response.status,
            "review_state": derive_review_state(response),
            "verification_result": None,
            "blocked_reason": derive_blocked_reason(
                response.status,
                response.warnings,
                response.extracted_data.get("verification_blocked_reasons"),
            ),
            "fallback_modes": derive_fallback_modes(response),
            "text_source": response.text_source,
            "warnings": response.warnings,
            "confidence_notes": response.confidence_notes,
        }
    )


def log_verification_decision(
    *,
    request_id: str,
    pilot_context: Optional[dict[str, Any]],
    verification_result: Optional[str],
    blocked_reason: Optional[str],
) -> None:
    append_pilot_log_entry(
        {
            "request_id": request_id,
            "event_type": "verification",
            "invoice_document_id": _context_value(pilot_context, "invoice", "document_id"),
            "invoice_filename": _context_value(pilot_context, "invoice", "filename"),
            "invoice_extraction_status": _context_value(
                pilot_context,
                "invoice",
                "extraction_status",
            ),
            "invoice_review_state": _context_value(pilot_context, "invoice", "review_state"),
            "invoice_fallback_modes": _context_value(
                pilot_context,
                "invoice",
                "fallback_modes",
                default=[],
            ),
            "purchase_order_document_id": _context_value(
                pilot_context,
                "purchase_order",
                "document_id",
            ),
            "purchase_order_filename": _context_value(
                pilot_context,
                "purchase_order",
                "filename",
            ),
            "purchase_order_extraction_status": _context_value(
                pilot_context,
                "purchase_order",
                "extraction_status",
            ),
            "purchase_order_review_state": _context_value(
                pilot_context,
                "purchase_order",
                "review_state",
            ),
            "purchase_order_fallback_modes": _context_value(
                pilot_context,
                "purchase_order",
                "fallback_modes",
                default=[],
            ),
            "verification_result": verification_result,
            "blocked_reason": blocked_reason,
        }
    )


def extract_document_id(stored_path: str) -> str:
    return Path(stored_path).stem


def _parse_logged_at(raw_value: Any) -> Optional[datetime]:
    if not isinstance(raw_value, str) or not raw_value.strip():
        return None

    normalized_value = raw_value.strip()
    if normalized_value.endswith("Z"):
        normalized_value = normalized_value[:-1] + "+00:00"

    try:
        parsed_datetime = datetime.fromisoformat(normalized_value)
    except ValueError:
        return None

    if parsed_datetime.tzinfo is None:
        return parsed_datetime.replace(tzinfo=timezone.utc)

    return parsed_datetime.astimezone(timezone.utc)


def _load_all_pilot_log_entries() -> list[dict[str, Any]]:
    pilot_log_path = get_pilot_log_path()
    if not pilot_log_path.exists():
        return []

    entries: list[dict[str, Any]] = []
    for line in pilot_log_path.read_text(encoding="utf-8").splitlines():
        stripped_line = line.strip()
        if not stripped_line:
            continue
        try:
            entries.append(json.loads(stripped_line))
        except json.JSONDecodeError:
            continue

    return entries


def derive_review_state(response: ExtractionResponse) -> str:
    if response.status == "ocr_required":
        return "blocked"
    if response.status != "complete":
        return "needs_human_review"
    if any(_is_medium_or_low_confidence(note) for note in response.confidence_notes):
        return "needs_human_review"
    return "ready_for_verification"


def derive_fallback_modes(response: ExtractionResponse) -> list[str]:
    fallback_modes: list[str] = []
    if response.text_source == "ocr":
        fallback_modes.append("ocr")
    if any("description-based fallback" in note.lower() for note in response.confidence_notes):
        fallback_modes.append("description_based_fallback")
    if any("tax was recovered from total - subtotal" in note.lower() for note in response.confidence_notes):
        fallback_modes.append("tax_recovery")
    return fallback_modes


def derive_blocked_reason(
    status: str,
    warnings: list[str],
    blocked_reasons: Any,
) -> Optional[str]:
    normalized_reasons = _normalize_blocked_reasons(blocked_reasons)
    if normalized_reasons:
        return " ".join(normalized_reasons)
    if status == "ocr_required" and warnings:
        return warnings[0]
    return None


def _normalize_blocked_reasons(raw_value: Any) -> list[str]:
    if raw_value is None:
        return []
    if isinstance(raw_value, str):
        stripped_value = raw_value.strip()
        return [stripped_value] if stripped_value else []
    if isinstance(raw_value, list):
        normalized_reasons = []
        for item in raw_value:
            stripped_value = str(item).strip()
            if stripped_value:
                normalized_reasons.append(stripped_value)
        return normalized_reasons
    stripped_value = str(raw_value).strip()
    return [stripped_value] if stripped_value else []


def _entry_uses_fallback_mode(entry: dict[str, Any], fallback_mode: str) -> bool:
    raw_modes = entry.get("fallback_modes", [])
    if isinstance(raw_modes, list):
        return fallback_mode in raw_modes
    return False


def _is_medium_or_low_confidence(note: str) -> bool:
    lowered_note = note.lower()
    return lowered_note.startswith("medium confidence") or lowered_note.startswith(
        "low confidence"
    )


def _context_value(
    pilot_context: Optional[dict[str, Any]],
    document_key: str,
    field_name: str,
    default: Any = None,
) -> Any:
    if pilot_context is None:
        return default

    document_context = pilot_context.get(document_key)
    if not isinstance(document_context, dict):
        return default

    return document_context.get(field_name, default)
