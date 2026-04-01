import asyncio
import json
from pathlib import Path
from datetime import datetime, timedelta, timezone

from app.main import extract_document, get_pilot_logs, get_pilot_metrics, verify_invoice
from app.models import RawVerificationRequest
from app.services import pilot_log
from app.services.extraction.models import DocumentType
from tests.backend.test_extraction_api import FakeRequest, build_text_pdf_bytes


def test_extract_document_appends_pilot_log_entry(tmp_path, monkeypatch):
    log_path = tmp_path / "pilot-decisions.jsonl"
    monkeypatch.setattr(pilot_log, "PILOT_LOG_DIRECTORY", tmp_path)
    monkeypatch.setattr(pilot_log, "PILOT_LOG_PATH", log_path)

    response = asyncio.run(
        extract_document(
            document_type=DocumentType.INVOICE,
            request=FakeRequest(
                "application/pdf",
                build_text_pdf_bytes(
                    "\n".join(
                        [
                            "Invoice",
                            "Supplier: Acme Supplies",
                            "Invoice Number: INV-9001",
                            "Invoice Date: 2026-03-18",
                            "Currency: USD",
                            "Item Code  Description  Qty  Unit Price  Line Total",
                            "SKU-001  Industrial Bolts  10  5.50  55.00",
                            "Subtotal: 55.00",
                            "Tax: 4.40",
                            "Total: 59.40",
                        ]
                    )
                ),
            ),
            x_upload_filename="invoice-upload.pdf",
            x_request_id="req-extract-log-1",
        )
    )

    entries = get_pilot_logs()["entries"]

    assert response.status == "complete"
    assert response.request_id == "req-extract-log-1"
    assert len(entries) == 1
    assert entries[0]["request_id"] == "req-extract-log-1"
    assert entries[0]["event_type"] == "extraction"
    assert entries[0]["filename"] == "invoice-upload.pdf"
    assert entries[0]["document_id"] == Path(response.source_file.stored_path).stem
    assert entries[0]["extraction_status"] == "complete"
    assert entries[0]["review_state"] == "ready_for_verification"
    assert entries[0]["fallback_modes"] == []


def test_verify_invoice_appends_blocked_pilot_log_entry(tmp_path, monkeypatch):
    log_path = tmp_path / "pilot-decisions.jsonl"
    monkeypatch.setattr(pilot_log, "PILOT_LOG_DIRECTORY", tmp_path)
    monkeypatch.setattr(pilot_log, "PILOT_LOG_PATH", log_path)

    try:
        verify_invoice(
            RawVerificationRequest(
                invoice={
                    "invoice_number": "INV-5005",
                    "supplier_name": "North Peak Safety",
                    "invoice_date": "2026-03-22",
                    "subtotal": 76.0,
                    "tax": 6.08,
                    "total": 82.08,
                    "line_items": [],
                },
                purchase_order={
                    "po_number": "PO-5005",
                    "supplier_name": "North Peak Safety",
                    "line_items": [
                        {
                            "sku": "NP-100",
                            "quantity": 3,
                            "unit_price": 18.0,
                            "total_price": 54.0,
                        }
                    ],
                },
                pilot_context={
                    "invoice": {
                        "document_id": "invoice-5005",
                        "filename": "invoice-e-missing-sku.pdf",
                        "extraction_status": "partial",
                        "review_state": "needs_human_review",
                        "fallback_modes": [],
                    },
                    "purchase_order": {
                        "document_id": "po-5005",
                        "filename": "po-e-clean.pdf",
                        "extraction_status": "complete",
                        "review_state": "ready_for_verification",
                        "fallback_modes": [],
                    },
                },
                existing_invoice_numbers=[],
            ),
            x_request_id="req-verify-log-1",
        )
    except Exception:
        pass

    entries = get_pilot_logs()["entries"]

    assert len(entries) == 1
    assert entries[0]["request_id"] == "req-verify-log-1"
    assert entries[0]["event_type"] == "verification"
    assert entries[0]["invoice_document_id"] == "invoice-5005"
    assert entries[0]["invoice_filename"] == "invoice-e-missing-sku.pdf"
    assert entries[0]["verification_result"] == "blocked"
    assert "Missing verifier-ready line_items" in entries[0]["blocked_reason"]


def test_stale_pilot_log_entries_are_pruned_by_retention_age(tmp_path, monkeypatch):
    log_path = tmp_path / "pilot-decisions.jsonl"
    monkeypatch.setattr(pilot_log, "PILOT_LOG_DIRECTORY", tmp_path)
    monkeypatch.setattr(pilot_log, "PILOT_LOG_PATH", log_path)
    monkeypatch.setenv("PILOT_LOG_RETENTION_SECONDS", "60")

    old_entry = {
        "logged_at": (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat(),
        "event_type": "extraction",
        "filename": "old.pdf",
    }
    fresh_entry = {
        "logged_at": datetime.now(timezone.utc).isoformat(),
        "event_type": "extraction",
        "filename": "fresh.pdf",
    }
    log_path.write_text(
        json.dumps(old_entry) + "\n" + json.dumps(fresh_entry) + "\n",
        encoding="utf-8",
    )

    entries = pilot_log.read_pilot_log_entries(limit=10)

    assert len(entries) == 1
    assert entries[0]["filename"] == "fresh.pdf"
    persisted_lines = log_path.read_text(encoding="utf-8").splitlines()
    assert len(persisted_lines) == 1


def test_pilot_log_entries_are_pruned_by_max_file_size(tmp_path, monkeypatch):
    log_path = tmp_path / "pilot-decisions.jsonl"
    monkeypatch.setattr(pilot_log, "PILOT_LOG_DIRECTORY", tmp_path)
    monkeypatch.setattr(pilot_log, "PILOT_LOG_PATH", log_path)
    monkeypatch.setenv("PILOT_LOG_RETENTION_SECONDS", "3600")
    monkeypatch.setenv("PILOT_LOG_MAX_BYTES", "220")

    pilot_log.append_pilot_log_entry(
        {
            "event_type": "extraction",
            "filename": "older.pdf",
            "payload": "x" * 120,
        }
    )
    pilot_log.append_pilot_log_entry(
        {
            "event_type": "extraction",
            "filename": "newer.pdf",
            "payload": "y" * 120,
        }
    )

    entries = pilot_log.read_pilot_log_entries(limit=10)

    assert len(entries) == 1
    assert entries[0]["filename"] == "newer.pdf"


def test_pilot_metrics_summary_aggregates_counts_from_sample_log_data(tmp_path, monkeypatch):
    log_path = tmp_path / "pilot-decisions.jsonl"
    monkeypatch.setattr(pilot_log, "PILOT_LOG_DIRECTORY", tmp_path)
    monkeypatch.setattr(pilot_log, "PILOT_LOG_PATH", log_path)
    monkeypatch.setenv("PILOT_LOG_RETENTION_SECONDS", "3600")
    monkeypatch.setenv("PILOT_LOG_MAX_BYTES", "100000")

    sample_entries = [
        {
            "logged_at": datetime.now(timezone.utc).isoformat(),
            "request_id": "req-1",
            "event_type": "extraction",
            "extraction_status": "complete",
            "review_state": "ready_for_verification",
            "fallback_modes": [],
            "text_source": "direct_pdf_text",
        },
        {
            "logged_at": datetime.now(timezone.utc).isoformat(),
            "request_id": "req-2",
            "event_type": "extraction",
            "extraction_status": "partial",
            "review_state": "needs_human_review",
            "fallback_modes": ["ocr", "description_based_fallback"],
            "text_source": "ocr",
        },
        {
            "logged_at": datetime.now(timezone.utc).isoformat(),
            "request_id": "req-3",
            "event_type": "extraction",
            "extraction_status": "ocr_required",
            "review_state": "blocked",
            "fallback_modes": [],
            "text_source": "ocr_required",
        },
        {
            "logged_at": datetime.now(timezone.utc).isoformat(),
            "request_id": "req-4",
            "event_type": "verification",
            "verification_result": "matched",
        },
        {
            "logged_at": datetime.now(timezone.utc).isoformat(),
            "request_id": "req-5",
            "event_type": "verification",
            "verification_result": "mismatch",
        },
        {
            "logged_at": datetime.now(timezone.utc).isoformat(),
            "request_id": "req-6",
            "event_type": "verification",
            "verification_result": "blocked",
        },
    ]
    log_path.write_text(
        "".join(json.dumps(entry) + "\n" for entry in sample_entries),
        encoding="utf-8",
    )

    metrics = get_pilot_metrics(x_request_id="req-metrics-1")

    assert metrics["request_id"] == "req-metrics-1"
    assert metrics["total_extraction_events"] == 3
    assert metrics["total_verification_events"] == 3
    assert metrics["extraction_complete_count"] == 1
    assert metrics["extraction_partial_count"] == 1
    assert metrics["extraction_blocked_count"] == 1
    assert metrics["verification_matched_count"] == 1
    assert metrics["verification_mismatch_count"] == 1
    assert metrics["verification_blocked_count"] == 1
    assert metrics["ocr_usage_count"] == 1
    assert metrics["description_based_fallback_count"] == 1
    assert metrics["needs_human_review_count"] == 1


def test_pilot_log_path_can_be_configured(monkeypatch, tmp_path):
    configured_log_path = tmp_path / "persistent-logs" / "pilot.jsonl"
    monkeypatch.setenv("PILOT_LOG_PATH", str(configured_log_path))

    pilot_log.append_pilot_log_entry(
        {
            "request_id": "req-configured-log-1",
            "event_type": "verification",
            "verification_result": "matched",
        }
    )

    assert configured_log_path.exists()
    persisted_entries = pilot_log.read_pilot_log_entries(limit=10)
    assert persisted_entries[0]["request_id"] == "req-configured-log-1"
