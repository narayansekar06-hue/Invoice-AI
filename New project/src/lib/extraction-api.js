const defaultApiBaseUrl =
  process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000";
const defaultPilotApiKey = process.env.NEXT_PUBLIC_PILOT_API_KEY || "";

export function buildPilotApiHeaders(
  headers = {},
  pilotApiKey = defaultPilotApiKey
) {
  if (!pilotApiKey) {
    return headers;
  }

  return {
    ...headers,
    "X-Pilot-Key": pilotApiKey
  };
}

export function isPdfFile(file) {
  if (!file) {
    return false;
  }

  const normalizedName = typeof file.name === "string" ? file.name.toLowerCase() : "";
  return file.type === "application/pdf" || normalizedName.endsWith(".pdf");
}

export function extractedDataToJson(extractionResponse) {
  return JSON.stringify(extractionResponse.extracted_data, null, 2);
}

export async function uploadDocumentForExtraction({
  documentType,
  file,
  apiBaseUrl = defaultApiBaseUrl,
  pilotApiKey = defaultPilotApiKey
}) {
  if (!file) {
    throw new Error("Select a PDF file before uploading.");
  }

  if (!isPdfFile(file)) {
    throw new Error("Only PDF files are supported right now.");
  }

  const response = await fetch(`${apiBaseUrl}/api/extract/${documentType}`, {
    method: "POST",
    headers: buildPilotApiHeaders(
      {
        "Content-Type": file.type || "application/pdf",
        "X-Upload-Filename": file.name || `${documentType}.pdf`
      },
      pilotApiKey
    ),
    body: file
  });

  const body = await response.json();

  if (!response.ok) {
    throw new Error(body.detail || "Document extraction failed.");
  }

  return body;
}

export async function fetchPilotLog({
  apiBaseUrl = defaultApiBaseUrl,
  pilotApiKey = defaultPilotApiKey
} = {}) {
  const response = await fetch(`${apiBaseUrl}/api/pilot/logs?limit=1000`, {
    headers: buildPilotApiHeaders({}, pilotApiKey)
  });
  const body = await response.json();

  if (!response.ok) {
    throw new Error(body.detail || "Pilot log export failed.");
  }

  return body;
}
