"use client";

import { useState } from "react";

import {
  buildPilotApiHeaders,
  extractedDataToJson,
  fetchPilotLog,
  uploadDocumentForExtraction
} from "@/lib/extraction-api";
import {
  buildVerificationPayload,
  createInitialFormState,
  formatStatusLabel,
  getDocumentPilotState,
  getFallbackModes,
  getWorkflowStatus,
  createVerificationSummary,
  hasRequiredPilotUploads,
  resolveAppMode
} from "@/lib/verification";

const apiBaseUrl = process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000";
const pilotApiKey = process.env.NEXT_PUBLIC_PILOT_API_KEY || "";
const appMode = resolveAppMode();
const initialFormState = createInitialFormState(appMode);

function prettyPrint(value) {
  return JSON.stringify(value, null, 2);
}

function StatusBadge({ status }) {
  if (!status) {
    return null;
  }

  return <span className={`badge ${status}`}>{formatStatusLabel(status)}</span>;
}

function ExtractionDetails({ title, extractionResponse }) {
  if (!extractionResponse) {
    return (
      <div className="review-card placeholder">
        <p>{title} will appear here after a PDF upload.</p>
      </div>
    );
  }

  const reviewState = getDocumentPilotState(extractionResponse);
  const fallbackModes = getFallbackModes(extractionResponse);
  const blockedReasons = extractionResponse.extracted_data?.verification_blocked_reasons || [];

  return (
    <div className="review-card">
      <div className="review-card-header">
        <div>
          <p className="eyebrow">{title}</p>
          <h3>{extractionResponse.source_file.original_filename}</h3>
        </div>
        <div className="badge-stack">
          <StatusBadge status={reviewState} />
          <StatusBadge status={extractionResponse.status} />
        </div>
      </div>

      <dl className="review-meta">
        <div>
          <dt>Text source</dt>
          <dd>{extractionResponse.text_source || "direct_pdf_text"}</dd>
        </div>
        <div>
          <dt>OCR used</dt>
          <dd>{extractionResponse.text_source === "ocr" ? "Yes" : "No"}</dd>
        </div>
        <div>
          <dt>Description fallback</dt>
          <dd>
            {fallbackModes.includes("description_based_fallback") ? "Yes" : "No"}
          </dd>
        </div>
      </dl>

      {fallbackModes.length > 0 ? (
        <div className="chip-row">
          {fallbackModes.map((mode) => (
            <span key={mode} className="info-chip">
              {mode.replaceAll("_", " ")}
            </span>
          ))}
        </div>
      ) : null}

      {extractionResponse.warnings?.length > 0 ? (
        <div className="note-group warnings">
          <h4>Warnings</h4>
          <ul>
            {extractionResponse.warnings.map((warning) => (
              <li key={warning}>{warning}</li>
            ))}
          </ul>
        </div>
      ) : null}

      {blockedReasons.length > 0 ? (
        <div className="note-group blocked-reasons">
          <h4>Blocked reason</h4>
          <ul>
            {blockedReasons.map((reason) => (
              <li key={reason}>{reason}</li>
            ))}
          </ul>
        </div>
      ) : null}

      {extractionResponse.confidence_notes?.length > 0 ? (
        <div className="note-group confidence">
          <h4>Confidence notes</h4>
          <ul>
            {extractionResponse.confidence_notes.map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}

function PilotStatusPanel({
  workflowStatus,
  uploadResults,
  error,
  isExportingLog,
  onExportLog
}) {
  const reviewQueue = [
    {
      label: "Invoice",
      response: uploadResults.invoice
    },
    {
      label: "Purchase order",
      response: uploadResults.purchase_order
    }
  ].filter(({ response }) => {
    const reviewState = getDocumentPilotState(response);
    return reviewState === "needs_human_review" || reviewState === "blocked";
  });

  if (!workflowStatus && reviewQueue.length === 0 && !error) {
    return (
      <section className="result-panel placeholder">
        <p>Upload pilot documents to see review queue status and export decisions.</p>
      </section>
    );
  }

  return (
    <section className="result-panel">
      <div className="result-header">
        <div>
          <StatusBadge status={workflowStatus} />
          <h2>Pilot Review Status</h2>
        </div>
        <p>
          {workflowStatus === "ready_for_verification"
            ? "Both documents look ready for automated verification."
            : workflowStatus === "needs_human_review"
              ? "One or more documents should be reviewed before trusting the output."
              : workflowStatus === "blocked"
                ? "Verification is blocked until the document issues below are resolved."
                : workflowStatus === "matched"
                  ? "Verification completed with a matched outcome."
                  : "Verification completed with mismatches that should be reviewed."}
        </p>
      </div>

      {error ? <p className="form-error">{error}</p> : null}

      {reviewQueue.length > 0 ? (
        <ul className="pilot-queue">
          {reviewQueue.map(({ label, response }) => (
            <li key={label}>
              <strong>{label}</strong>
              <span>{formatStatusLabel(getDocumentPilotState(response))}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="no-mismatches">No documents are currently queued for manual review.</p>
      )}

      <button
        className="secondary-button export-link"
        type="button"
        disabled={isExportingLog}
        onClick={onExportLog}
      >
        {isExportingLog ? "Exporting log..." : "Export pilot decision log"}
      </button>
    </section>
  );
}

function ResultPanel({ result }) {
  if (!result) {
    return (
      <section className="result-panel placeholder">
        <p>Run a verification to see the mismatch summary and line-level reasons.</p>
      </section>
    );
  }

  return (
    <section className="result-panel">
      <div className="result-header">
        <div>
          <StatusBadge status={result.status} />
          <h2>Verification Result</h2>
        </div>
        <p>{createVerificationSummary(result)}</p>
      </div>

      <dl className="result-meta">
        <div>
          <dt>Invoice</dt>
          <dd>{result.invoice_number}</dd>
        </div>
        <div>
          <dt>Checked at</dt>
          <dd>{new Date(result.checked_at).toLocaleString()}</dd>
        </div>
        <div>
          <dt>Mismatch count</dt>
          <dd>{result.mismatch_count}</dd>
        </div>
      </dl>

      {result.mismatches.length > 0 ? (
        <ul className="mismatch-list">
          {result.mismatches.map((mismatch, index) => (
            <li key={`${mismatch.code}-${mismatch.sku || "general"}-${index}`}>
              <div className="mismatch-code">{mismatch.code}</div>
              <p>{mismatch.message}</p>
            </li>
          ))}
        </ul>
      ) : (
        <p className="no-mismatches">No mismatches detected.</p>
      )}
    </section>
  );
}

export function VerificationForm() {
  const [invoiceInput, setInvoiceInput] = useState(initialFormState.invoiceInput);
  const [poInput, setPoInput] = useState(initialFormState.poInput);
  const [existingInvoicesInput, setExistingInvoicesInput] = useState(
    initialFormState.existingInvoicesInput
  );
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [selectedFiles, setSelectedFiles] = useState({
    invoice: null,
    purchase_order: null
  });
  const [uploadResults, setUploadResults] = useState({
    invoice: null,
    purchase_order: null
  });
  const [uploadError, setUploadError] = useState("");
  const [uploadingDocumentType, setUploadingDocumentType] = useState("");
  const [isExportingLog, setIsExportingLog] = useState(false);
  const workflowStatus = getWorkflowStatus({
    invoiceUpload: uploadResults.invoice,
    purchaseOrderUpload: uploadResults.purchase_order,
    result,
    error
  });
  const hasUploadedDocuments = hasRequiredPilotUploads(uploadResults);
  const verifyButtonDisabled =
    isSubmitting || (appMode.pilotMode && !hasUploadedDocuments);

  async function handleDocumentUpload(documentType) {
    const file = selectedFiles[documentType];
    setUploadError("");
    setUploadingDocumentType(documentType);

    try {
      const extractionResponse = await uploadDocumentForExtraction({
        documentType,
        file,
        apiBaseUrl,
        pilotApiKey
      });

      if (documentType === "invoice") {
        setInvoiceInput(extractedDataToJson(extractionResponse));
      } else {
        setPoInput(extractedDataToJson(extractionResponse));
      }

      setUploadResults((currentResults) => ({
        ...currentResults,
        [documentType]: extractionResponse
      }));
      setResult(null);
      setError("");
    } catch (uploadException) {
      setUploadError(
        uploadException instanceof Error
          ? uploadException.message
          : "Unexpected error while uploading the PDF."
      );
    } finally {
      setUploadingDocumentType("");
    }
  }

  async function handleSubmit(event) {
    event.preventDefault();
    setError("");
    setIsSubmitting(true);

    try {
      const payload = buildVerificationPayload(
        invoiceInput,
        poInput,
        existingInvoicesInput,
        uploadResults,
        appMode
      );

      const response = await fetch(`${apiBaseUrl}/api/verify`, {
        method: "POST",
        headers: buildPilotApiHeaders(
          {
            "Content-Type": "application/json"
          },
          pilotApiKey
        ),
        body: JSON.stringify(payload)
      });

      const body = await response.json();

      if (!response.ok) {
        throw new Error(body.detail || "Verification failed.");
      }

      setResult(body);
    } catch (submitError) {
      setResult(null);
      setError(
        submitError instanceof Error
          ? submitError.message
          : "Unexpected error while verifying the invoice."
      );
    } finally {
      setIsSubmitting(false);
    }
  }

  async function handleExportPilotLog() {
    setError("");
    setIsExportingLog(true);

    try {
      const pilotLog = await fetchPilotLog({
        apiBaseUrl,
        pilotApiKey
      });
      const logBlob = new Blob([JSON.stringify(pilotLog, null, 2)], {
        type: "application/json"
      });
      const objectUrl = URL.createObjectURL(logBlob);
      const downloadLink = document.createElement("a");
      downloadLink.href = objectUrl;
      downloadLink.download = "pilot-decision-log.json";
      downloadLink.click();
      URL.revokeObjectURL(objectUrl);
    } catch (exportError) {
      setError(
        exportError instanceof Error
          ? exportError.message
          : "Unexpected error while exporting the pilot log."
      );
    } finally {
      setIsExportingLog(false);
    }
  }

  function loadMismatchScenario() {
    if (!appMode.showDemoControls) {
      return;
    }

    const mismatchInvoice = {
      invoice_number: "INV-1002",
      supplier_name: "Acme Supplies",
      invoice_date: "2026-03-18",
      line_items: [
        {
          sku: "SKU-001",
          description: "Industrial bolts",
          quantity: 11,
          unit_price: 5.75,
          total_price: 63.25
        },
        {
          sku: "SKU-404",
          description: "Unexpected line",
          quantity: 2,
          unit_price: 4,
          total_price: 8
        }
      ],
      subtotal: 71.25,
      tax: 5.7,
      total: 76.95
    };
    const mismatchPurchaseOrder = {
      po_number: "PO-1001",
      supplier_name: "Acme Supplies",
      line_items: [
        {
          sku: "SKU-001",
          description: "Industrial bolts",
          quantity: 10,
          unit_price: 5.5,
          total_price: 55
        },
        {
          sku: "SKU-002",
          description: "Safety gloves",
          quantity: 4,
          unit_price: 12.5,
          total_price: 50
        }
      ]
    };

    setInvoiceInput(prettyPrint(mismatchInvoice));
    setPoInput(prettyPrint(mismatchPurchaseOrder));
    setExistingInvoicesInput("INV-1002");
    setUploadResults({
      invoice: null,
      purchase_order: null
    });
    setResult(null);
    setError("");
  }

  function loadMatchScenario() {
    if (!appMode.showDemoControls) {
      return;
    }

    setInvoiceInput(initialFormState.invoiceInput);
    setPoInput(initialFormState.poInput);
    setExistingInvoicesInput(initialFormState.existingInvoicesInput);
    setUploadResults({
      invoice: null,
      purchase_order: null
    });
    setResult(null);
    setError("");
  }

  function updateSelectedFile(documentType, file) {
    setSelectedFiles((currentFiles) => ({
      ...currentFiles,
      [documentType]: file
    }));
    setUploadError("");
  }

  return (
    <div className="workspace-shell">
      <section className="hero-card">
        <div>
          <p className="eyebrow">Pilot workflow</p>
          <h1>Invoice verification pilot</h1>
          <p className="hero-copy">
            Upload documents to begin, review flagged issues, and verify only
            document-linked invoice and purchase order pairs.
          </p>
        </div>

        {appMode.showDemoControls ? (
          <div className="hero-actions">
            <button type="button" className="secondary-button" onClick={loadMatchScenario}>
              Load matching sample
            </button>
            <button type="button" className="secondary-button" onClick={loadMismatchScenario}>
              Load mismatch sample
            </button>
          </div>
        ) : null}
      </section>

      <div className="content-grid">
        <form className="editor-card" onSubmit={handleSubmit}>
          <section className="upload-panel">
            <div className="upload-panel-header">
              <div>
                <p className="eyebrow">Document ingestion</p>
                <h2>Upload documents to begin</h2>
              </div>
              <p className="upload-panel-copy">
                Uploaded PDFs are processed through direct PDF text extraction
                first, then OCR fallback when needed. Review flagged issues
                before verification.
              </p>
            </div>

            <div className="upload-grid">
              <div className="upload-card">
                <label htmlFor="invoice-pdf">Invoice PDF</label>
                <input
                  id="invoice-pdf"
                  name="invoice-pdf"
                  type="file"
                  accept="application/pdf"
                  onChange={(event) =>
                    updateSelectedFile("invoice", event.target.files?.[0] || null)
                  }
                />
                <button
                  type="button"
                  className="secondary-button"
                  disabled={uploadingDocumentType === "invoice"}
                  onClick={() => handleDocumentUpload("invoice")}
                >
                  {uploadingDocumentType === "invoice"
                    ? "Uploading invoice..."
                    : "Extract invoice PDF"}
                </button>
                {uploadResults.invoice ? (
                  <div className="upload-result">
                    <StatusBadge status={getDocumentPilotState(uploadResults.invoice)} />
                    <p>
                      Loaded {uploadResults.invoice.source_file.original_filename} into
                      the invoice review view.
                    </p>
                  </div>
                ) : null}
              </div>

              <div className="upload-card">
                <label htmlFor="po-pdf">Purchase order PDF</label>
                <input
                  id="po-pdf"
                  name="po-pdf"
                  type="file"
                  accept="application/pdf"
                  onChange={(event) =>
                    updateSelectedFile(
                      "purchase_order",
                      event.target.files?.[0] || null
                    )
                  }
                />
                <button
                  type="button"
                  className="secondary-button"
                  disabled={uploadingDocumentType === "purchase_order"}
                  onClick={() => handleDocumentUpload("purchase_order")}
                >
                  {uploadingDocumentType === "purchase_order"
                    ? "Uploading PO..."
                    : "Extract PO PDF"}
                </button>
                {uploadResults.purchase_order ? (
                  <div className="upload-result">
                    <StatusBadge
                      status={getDocumentPilotState(uploadResults.purchase_order)}
                    />
                    <p>
                      Loaded{" "}
                      {uploadResults.purchase_order.source_file.original_filename} into
                      the PO review view.
                    </p>
                  </div>
                ) : null}
              </div>
            </div>

            {uploadError ? <p className="form-error">{uploadError}</p> : null}

            <div className="review-grid">
              <ExtractionDetails
                title="Invoice review queue"
                extractionResponse={uploadResults.invoice}
              />
              <ExtractionDetails
                title="PO review queue"
                extractionResponse={uploadResults.purchase_order}
              />
            </div>
          </section>

          <div className="field-group">
            <label htmlFor="invoice-input">
              {appMode.pilotMode ? "Extracted invoice JSON" : "Invoice JSON"}
            </label>
            <textarea
              id="invoice-input"
              name="invoice-input"
              value={invoiceInput}
              onChange={
                appMode.allowManualJsonEditing
                  ? (event) => setInvoiceInput(event.target.value)
                  : undefined
              }
              rows={18}
              readOnly={appMode.pilotMode}
              placeholder={
                appMode.pilotMode
                  ? "Upload an invoice PDF to populate this view."
                  : undefined
              }
            />
          </div>

          <div className="field-group">
            <label htmlFor="po-input">
              {appMode.pilotMode ? "Extracted purchase order JSON" : "Purchase order JSON"}
            </label>
            <textarea
              id="po-input"
              name="po-input"
              value={poInput}
              onChange={
                appMode.allowManualJsonEditing
                  ? (event) => setPoInput(event.target.value)
                  : undefined
              }
              rows={18}
              readOnly={appMode.pilotMode}
              placeholder={
                appMode.pilotMode
                  ? "Upload a purchase order PDF to populate this view."
                  : undefined
              }
            />
          </div>

          {appMode.demoMode ? (
            <div className="field-group">
              <label htmlFor="existing-invoices">Existing invoice numbers</label>
              <input
                id="existing-invoices"
                name="existing-invoices"
                value={existingInvoicesInput}
                onChange={(event) => setExistingInvoicesInput(event.target.value)}
                placeholder="INV-0999, INV-1000"
              />
            </div>
          ) : null}

          {appMode.pilotMode && !hasUploadedDocuments ? (
            <p className="form-error">
              Pilot mode requires uploaded invoice and purchase order documents
              before verification.
            </p>
          ) : null}

          <button className="primary-button" type="submit" disabled={verifyButtonDisabled}>
            {isSubmitting ? "Checking documents..." : "Verify uploaded documents"}
          </button>

          {error ? <p className="form-error">{error}</p> : null}
        </form>

        <div className="side-panel-stack">
          <PilotStatusPanel
            workflowStatus={workflowStatus}
            uploadResults={uploadResults}
            error={error}
            isExportingLog={isExportingLog}
            onExportLog={handleExportPilotLog}
          />
          <ResultPanel result={result} />
        </div>
      </div>
    </div>
  );
}
