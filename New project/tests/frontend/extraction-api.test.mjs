import test from "node:test";
import assert from "node:assert/strict";

import {
  buildPilotApiHeaders,
  extractedDataToJson,
  fetchPilotLog,
  isPdfFile,
  uploadDocumentForExtraction
} from "../../src/lib/extraction-api.js";

test("isPdfFile accepts MIME type and filename based PDFs", () => {
  assert.equal(isPdfFile({ name: "invoice.pdf", type: "" }), true);
  assert.equal(isPdfFile({ name: "invoice.bin", type: "application/pdf" }), true);
  assert.equal(isPdfFile({ name: "invoice.txt", type: "text/plain" }), false);
});

test("extractedDataToJson pretty prints extracted payloads", () => {
  const json = extractedDataToJson({
    extracted_data: {
      invoice_number: "INV-1001",
      supplier_name: "Acme Supplies"
    }
  });

  assert.match(json, /"invoice_number": "INV-1001"/);
  assert.match(json, /"supplier_name": "Acme Supplies"/);
});

test("uploadDocumentForExtraction posts the PDF with filename headers", async () => {
  const originalFetch = global.fetch;
  const fakeFile = {
    name: "invoice.pdf",
    type: "application/pdf"
  };
  let capturedCall;

  global.fetch = async (url, options) => {
    capturedCall = { url, options };
    return {
      ok: true,
      async json() {
        return {
          document_type: "invoice",
          status: "complete",
          source_file: {
            original_filename: "invoice.pdf"
          },
          extracted_data: {
            invoice_number: "INV-MOCK-1001"
          }
        };
      }
    };
  };

  try {
    const result = await uploadDocumentForExtraction({
      documentType: "invoice",
      file: fakeFile,
      apiBaseUrl: "http://127.0.0.1:8000"
    });

    assert.equal(
      capturedCall.url,
      "http://127.0.0.1:8000/api/extract/invoice"
    );
    assert.equal(capturedCall.options.method, "POST");
    assert.equal(capturedCall.options.headers["Content-Type"], "application/pdf");
    assert.equal(capturedCall.options.headers["X-Upload-Filename"], "invoice.pdf");
    assert.equal(capturedCall.options.body, fakeFile);
    assert.equal(result.document_type, "invoice");
  } finally {
    global.fetch = originalFetch;
  }
});

test("buildPilotApiHeaders adds the shared pilot key only when configured", () => {
  assert.deepEqual(buildPilotApiHeaders({ Accept: "application/json" }, ""), {
    Accept: "application/json"
  });
  assert.deepEqual(
    buildPilotApiHeaders({ Accept: "application/json" }, "pilot-secret"),
    {
      Accept: "application/json",
      "X-Pilot-Key": "pilot-secret"
    }
  );
});

test("fetchPilotLog includes the pilot key header when provided", async () => {
  const originalFetch = global.fetch;
  let capturedCall;

  global.fetch = async (url, options) => {
    capturedCall = { url, options };
    return {
      ok: true,
      async json() {
        return {
          entries: []
        };
      }
    };
  };

  try {
    const result = await fetchPilotLog({
      apiBaseUrl: "http://127.0.0.1:8000",
      pilotApiKey: "pilot-secret"
    });

    assert.equal(
      capturedCall.url,
      "http://127.0.0.1:8000/api/pilot/logs?limit=1000"
    );
    assert.equal(capturedCall.options.headers["X-Pilot-Key"], "pilot-secret");
    assert.deepEqual(result, { entries: [] });
  } finally {
    global.fetch = originalFetch;
  }
});

test("uploadDocumentForExtraction rejects non-PDF files before fetch", async () => {
  await assert.rejects(
    () =>
      uploadDocumentForExtraction({
        documentType: "invoice",
        file: { name: "invoice.txt", type: "text/plain" },
        apiBaseUrl: "http://127.0.0.1:8000"
      }),
    /Only PDF files are supported right now\./
  );
});
