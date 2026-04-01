import test from "node:test";
import assert from "node:assert/strict";

import {
  buildVerificationPayload,
  buildPilotContext,
  createInitialFormState,
  createVerificationSummary,
  extractDocumentId,
  formatStatusLabel,
  getDocumentPilotState,
  getFallbackModes,
  getWorkflowStatus,
  hasRequiredPilotUploads,
  parseExistingInvoiceNumbers,
  parseJsonInput,
  resolveAppMode
} from "../../src/lib/verification.js";

test("parseJsonInput returns parsed objects", () => {
  const value = parseJsonInput('{"invoice_number":"INV-1001"}', "Invoice payload");
  assert.equal(value.invoice_number, "INV-1001");
});

test("parseJsonInput throws a useful error for invalid JSON", () => {
  assert.throws(
    () => parseJsonInput("{not-json}", "Invoice payload"),
    /Invoice payload is not valid JSON\./
  );
});

test("parseExistingInvoiceNumbers trims blanks", () => {
  assert.deepEqual(parseExistingInvoiceNumbers("INV-1, INV-2,  ,INV-3"), [
    "INV-1",
    "INV-2",
    "INV-3"
  ]);
});

test("buildVerificationPayload shapes the API request in demo mode", () => {
  const payload = buildVerificationPayload(
    '{"invoice_number":"INV-1001"}',
    '{"po_number":"PO-1001"}',
    "INV-0001, INV-0002",
    null,
    { pilotMode: false, demoMode: true }
  );

  assert.deepEqual(payload, {
    invoice: { invoice_number: "INV-1001" },
    purchase_order: { po_number: "PO-1001" },
    existing_invoice_numbers: ["INV-0001", "INV-0002"]
  });
});

test("buildVerificationPayload includes pilot context when uploads are present", () => {
  const uploadResults = {
    invoice: {
      status: "complete",
      text_source: "ocr",
      confidence_notes: [
        "Medium confidence: verification may rely on exact description-based fallback matching for line_items without SKU values."
      ],
      extracted_data: {
        invoice_number: "INV-1001"
      },
      source_file: {
        original_filename: "invoice.pdf",
        stored_path: "/tmp/invoice-123.pdf"
      }
    },
    purchase_order: {
      status: "complete",
      text_source: "direct_pdf_text",
      confidence_notes: [],
      extracted_data: {
        po_number: "PO-1001"
      },
      source_file: {
        original_filename: "po.pdf",
        stored_path: "/tmp/po-456.pdf"
      }
    }
  };

  const payload = buildVerificationPayload(
    '{"invoice_number":"ignored"}',
    '{"po_number":"ignored"}',
    "",
    uploadResults,
    { pilotMode: true, demoMode: false }
  );

  assert.deepEqual(payload.pilot_context.invoice, {
    document_id: "invoice-123",
    filename: "invoice.pdf",
    extraction_status: "complete",
    review_state: "needs_human_review",
    text_source: "ocr",
    fallback_modes: ["ocr", "description_based_fallback"]
  });
  assert.equal(payload.invoice.invoice_number, "INV-1001");
  assert.equal(payload.purchase_order.po_number, "PO-1001");
});

test("buildVerificationPayload blocks pilot-mode verification without uploaded documents", () => {
  assert.throws(
    () =>
      buildVerificationPayload(
        '{"invoice_number":"INV-1001"}',
        '{"po_number":"PO-1001"}',
        "",
        null,
        { pilotMode: true, demoMode: false }
      ),
    /Pilot mode requires uploaded invoice and purchase order documents/
  );
});

test("createVerificationSummary explains mismatches clearly", () => {
  const summary = createVerificationSummary({
    status: "mismatch",
    mismatch_count: 2,
    mismatches: [
      { message: "Price mismatch for SKU-001." },
      { message: "Quantity mismatch for SKU-002." }
    ]
  });

  assert.match(summary, /Found 2 mismatches:/);
  assert.match(summary, /Price mismatch for SKU-001\./);
  assert.match(summary, /Quantity mismatch for SKU-002\./);
});

test("pilot status helpers classify review states and fallback modes", () => {
  const extractionResponse = {
    status: "complete",
    text_source: "ocr",
    confidence_notes: [
      "Medium confidence: line_items were parsed from a structured description-only table.",
      "Medium confidence: verification may rely on exact description-based fallback matching for line_items without SKU values."
    ],
    source_file: {
      original_filename: "invoice.pdf",
      stored_path: "/tmp/invoice-123.pdf"
    }
  };

  assert.equal(getDocumentPilotState(extractionResponse), "needs_human_review");
  assert.deepEqual(getFallbackModes(extractionResponse), [
    "ocr",
    "description_based_fallback"
  ]);
  assert.equal(extractDocumentId(extractionResponse), "invoice-123");
  assert.equal(formatStatusLabel("ready_for_verification"), "Ready for verification");
});

test("getWorkflowStatus prioritizes blocked, review, and result states", () => {
  assert.equal(
    getWorkflowStatus({
      invoiceUpload: { status: "complete", confidence_notes: [], text_source: "direct_pdf_text" },
      purchaseOrderUpload: { status: "complete", confidence_notes: [], text_source: "direct_pdf_text" },
      result: null,
      error: ""
    }),
    "ready_for_verification"
  );

  assert.equal(
    getWorkflowStatus({
      invoiceUpload: {
        status: "complete",
        confidence_notes: ["Medium confidence: line_items were parsed from a structured description-only table."],
        text_source: "ocr"
      },
      purchaseOrderUpload: null,
      result: null,
      error: ""
    }),
    "needs_human_review"
  );

  assert.equal(
    getWorkflowStatus({
      invoiceUpload: null,
      purchaseOrderUpload: null,
      result: { status: "matched" },
      error: ""
    }),
    "matched"
  );
});

test("buildPilotContext returns null without upload results", () => {
  assert.equal(buildPilotContext(null), null);
});

test("pilot mode hides demo controls and does not preload synthetic data", () => {
  const pilotMode = resolveAppMode({
    pilotMode: "true",
    demoMode: "false",
    devMode: "false"
  });
  const initialFormState = createInitialFormState(pilotMode);

  assert.equal(pilotMode.pilotMode, true);
  assert.equal(pilotMode.showDemoControls, false);
  assert.equal(pilotMode.allowManualJsonEditing, false);
  assert.equal(initialFormState.invoiceInput, "");
  assert.equal(initialFormState.poInput, "");
  assert.equal(initialFormState.existingInvoicesInput, "");
});

test("app mode defaults to pilot-safe behavior", () => {
  const appMode = resolveAppMode({});
  const initialFormState = createInitialFormState(appMode);

  assert.equal(appMode.pilotMode, true);
  assert.equal(appMode.showDemoControls, false);
  assert.equal(appMode.allowManualJsonEditing, false);
  assert.equal(initialFormState.invoiceInput, "");
  assert.equal(initialFormState.poInput, "");
});

test("demo mode re-enables scaffolding intentionally", () => {
  const demoMode = resolveAppMode({
    pilotMode: "true",
    demoMode: "true",
    devMode: "false"
  });
  const initialFormState = createInitialFormState(demoMode);

  assert.equal(demoMode.pilotMode, false);
  assert.equal(demoMode.showDemoControls, true);
  assert.equal(demoMode.allowManualJsonEditing, true);
  assert.match(initialFormState.invoiceInput, /"invoice_number": "INV-1001"/);
});

test("pilot upload linkage requires both uploaded documents", () => {
  assert.equal(
    hasRequiredPilotUploads({
      invoice: {
        status: "complete",
        source_file: {
          original_filename: "invoice.pdf",
          stored_path: "/tmp/invoice-123.pdf"
        }
      },
      purchase_order: {
        status: "complete",
        source_file: {
          original_filename: "po.pdf",
          stored_path: "/tmp/po-456.pdf"
        }
      }
    }),
    true
  );

  assert.equal(
    hasRequiredPilotUploads({
      invoice: {
        status: "complete",
        source_file: {
          original_filename: "invoice.pdf",
          stored_path: "/tmp/invoice-123.pdf"
        }
      },
      purchase_order: null
    }),
    false
  );
});
