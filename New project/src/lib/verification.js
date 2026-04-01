import {
  sampleExistingInvoices,
  sampleInvoice,
  samplePurchaseOrder
} from "./sample-data.js";

const currencyFormatter = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD"
});

const statusLabels = {
  ready_for_verification: "Ready for verification",
  matched: "Matched",
  mismatch: "Mismatch",
  needs_human_review: "Needs human review",
  blocked: "Blocked",
  complete: "Complete",
  partial: "Needs human review",
  ocr_required: "Blocked"
};

export function formatCurrency(value) {
  if (typeof value !== "number") {
    return "N/A";
  }

  return currencyFormatter.format(value);
}

export function parseJsonInput(value, label) {
  try {
    return JSON.parse(value);
  } catch (error) {
    throw new Error(`${label} is not valid JSON.`);
  }
}

export function parseExistingInvoiceNumbers(value) {
  return value
    .split(",")
    .map((entry) => entry.trim())
    .filter(Boolean);
}

function parseBooleanFlag(value, defaultValue) {
  if (typeof value !== "string") {
    return defaultValue;
  }

  const normalizedValue = value.trim().toLowerCase();
  if (["1", "true", "yes", "on"].includes(normalizedValue)) {
    return true;
  }
  if (["0", "false", "no", "off"].includes(normalizedValue)) {
    return false;
  }

  return defaultValue;
}

function prettyPrintJson(value) {
  return JSON.stringify(value, null, 2);
}

export function resolveAppMode({
  pilotMode = process.env.NEXT_PUBLIC_PILOT_MODE,
  demoMode = process.env.NEXT_PUBLIC_DEMO_MODE,
  devMode = process.env.NEXT_PUBLIC_DEV_MODE
} = {}) {
  const scaffoldingEnabled =
    parseBooleanFlag(demoMode, false) ||
    parseBooleanFlag(devMode, false) ||
    !parseBooleanFlag(pilotMode, true);

  return {
    pilotMode: !scaffoldingEnabled,
    demoMode: scaffoldingEnabled,
    showDemoControls: scaffoldingEnabled,
    allowManualJsonEditing: scaffoldingEnabled
  };
}

export function createInitialFormState(mode = resolveAppMode()) {
  if (mode.demoMode) {
    return {
      invoiceInput: prettyPrintJson(sampleInvoice),
      poInput: prettyPrintJson(samplePurchaseOrder),
      existingInvoicesInput: sampleExistingInvoices.join(", ")
    };
  }

  return {
    invoiceInput: "",
    poInput: "",
    existingInvoicesInput: ""
  };
}

export function buildVerificationPayload(
  invoiceInput,
  poInput,
  existingInvoicesInput,
  uploadResults = null,
  mode = resolveAppMode()
) {
  const pilotContext = buildPilotContext(uploadResults);

  if (mode.pilotMode) {
    if (!hasRequiredPilotUploads(uploadResults)) {
      throw new Error(
        "Pilot mode requires uploaded invoice and purchase order documents before verification."
      );
    }

    return {
      invoice: uploadResults.invoice.extracted_data,
      purchase_order: uploadResults.purchase_order.extracted_data,
      existing_invoice_numbers: [],
      pilot_context: pilotContext
    };
  }

  const payload = {
    invoice: parseJsonInput(invoiceInput, "Invoice payload"),
    purchase_order: parseJsonInput(poInput, "Purchase order payload"),
    existing_invoice_numbers: parseExistingInvoiceNumbers(existingInvoicesInput)
  };

  if (pilotContext) {
    payload.pilot_context = pilotContext;
  }

  return payload;
}

export function createVerificationSummary(result) {
  if (result.status === "matched") {
    return "Invoice matches the purchase order checks.";
  }

  const reasons = result.mismatches.map((mismatch) => mismatch.message);
  return `Found ${result.mismatch_count} mismatch${result.mismatch_count === 1 ? "" : "es"}: ${reasons.join(" ")}`;
}

export function formatStatusLabel(status) {
  return statusLabels[status] || status.replaceAll("_", " ");
}

export function getFallbackModes(extractionResponse) {
  if (!extractionResponse) {
    return [];
  }

  const fallbackModes = [];

  if (extractionResponse.text_source === "ocr") {
    fallbackModes.push("ocr");
  }

  if (
    extractionResponse.confidence_notes?.some((note) =>
      note.toLowerCase().includes("description-based fallback")
    )
  ) {
    fallbackModes.push("description_based_fallback");
  }

  if (
    extractionResponse.confidence_notes?.some((note) =>
      note.toLowerCase().includes("tax was recovered from total - subtotal")
    )
  ) {
    fallbackModes.push("tax_recovery");
  }

  return fallbackModes;
}

export function getDocumentPilotState(extractionResponse) {
  if (!extractionResponse) {
    return null;
  }

  if (extractionResponse.status === "ocr_required") {
    return "blocked";
  }

  const hasManualReviewConfidence = extractionResponse.confidence_notes?.some((note) => {
    const loweredNote = note.toLowerCase();
    return (
      loweredNote.startsWith("medium confidence") ||
      loweredNote.startsWith("low confidence")
    );
  });

  if (extractionResponse.status !== "complete" || hasManualReviewConfidence) {
    return "needs_human_review";
  }

  return "ready_for_verification";
}

export function getWorkflowStatus({
  invoiceUpload,
  purchaseOrderUpload,
  result,
  error
}) {
  if (error) {
    return "blocked";
  }

  if (result?.status === "matched" || result?.status === "mismatch") {
    return result.status;
  }

  const reviewStates = [invoiceUpload, purchaseOrderUpload]
    .map((uploadResult) => getDocumentPilotState(uploadResult))
    .filter(Boolean);

  if (reviewStates.includes("blocked")) {
    return "blocked";
  }

  if (reviewStates.includes("needs_human_review")) {
    return "needs_human_review";
  }

  if (
    reviewStates.length === 2 &&
    reviewStates.every((reviewState) => reviewState === "ready_for_verification")
  ) {
    return "ready_for_verification";
  }

  return null;
}

export function buildPilotContext(uploadResults) {
  if (!uploadResults) {
    return null;
  }

  const invoiceContext = buildPilotDocumentContext(uploadResults.invoice);
  const purchaseOrderContext = buildPilotDocumentContext(uploadResults.purchase_order);

  if (!invoiceContext && !purchaseOrderContext) {
    return null;
  }

  return {
    invoice: invoiceContext,
    purchase_order: purchaseOrderContext
  };
}

export function hasRequiredPilotUploads(uploadResults) {
  const pilotContext = buildPilotContext(uploadResults);

  return Boolean(
    pilotContext?.invoice?.document_id && pilotContext?.purchase_order?.document_id
  );
}

export function buildPilotDocumentContext(extractionResponse) {
  if (!extractionResponse) {
    return null;
  }

  return {
    document_id: extractDocumentId(extractionResponse),
    filename: extractionResponse.source_file?.original_filename || null,
    extraction_status: extractionResponse.status,
    review_state: getDocumentPilotState(extractionResponse),
    text_source: extractionResponse.text_source || null,
    fallback_modes: getFallbackModes(extractionResponse)
  };
}

export function extractDocumentId(extractionResponse) {
  const storedPath = extractionResponse?.source_file?.stored_path;
  if (typeof storedPath !== "string" || storedPath.length === 0) {
    return null;
  }

  const fileName = storedPath.split("/").pop() || "";
  return fileName.replace(/\.pdf$/i, "") || null;
}
