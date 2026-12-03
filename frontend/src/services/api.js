// Central client for the FastAPI backend. UI components never call fetch directly.
//
// The backend owns identity, guardrails, approval, and persistence. This client only
// sends requests and turns failures into ApiError with a readable message. It never
// logs request or response bodies, because they contain clinical information.

// Set in frontend/.env (see .env.example). A trailing slash is ignored.
const API_BASE_URL = import.meta.env.VITE_API_BASE_URL?.replace(/\/+$/, "");
const DEFAULT_TIMEOUT_MS = 15_000;

// Sign-in: the session lives in an HttpOnly cookie that JavaScript cannot read. Every
// state-changing request also sends the session's CSRF token, which is kept only in
// memory (never in localStorage). When any request comes back 401, the app is told so it
// can return to the login page.
let csrfToken = null;
let onUnauthorized = null;
export function setCsrfToken(token) {
  csrfToken = token;
}
export function setUnauthorizedHandler(handler) {
  onUnauthorized = handler;
}
const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);
// Starting or resuming a workflow can include OpenAI generation and MCP calls.
const WORKFLOW_TIMEOUT_MS = 120_000;

export class ApiError extends Error {
  constructor(message, { status = null, code = null, detail = null } = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

const STATUS_MESSAGES = {
  401: "Please sign in.",
  403: "You do not have access to this record or workflow.",
  404: "Not found. The workflow may have expired after a backend restart.",
  409: "The workflow is busy or no longer waiting for review. Refresh its status.",
  422: "The backend rejected the request as invalid.",
  429: "Too many attempts. Please wait a few minutes and try again.",
  503: "A backend service is unavailable. Try again shortly.",
};

function errorMessage(status, data) {
  const detail = data?.detail;
  if (typeof detail === "string") return detail;
  if (detail?.message) return detail.message;
  if (Array.isArray(detail) && detail[0]?.msg) {
    return `${STATUS_MESSAGES[422]} ${detail[0].msg}`;
  }
  return STATUS_MESSAGES[status] ?? `The backend returned an error (HTTP ${status}).`;
}

export async function request(path, { method = "GET", body, timeoutMs = DEFAULT_TIMEOUT_MS, signInRequest = false } = {}) {
  if (!API_BASE_URL) {
    throw new ApiError("VITE_API_BASE_URL is not configured. Copy frontend/.env.example to .env.", {
      code: "not_configured",
    });
  }

  const headers = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (!SAFE_METHODS.has(method) && csrfToken) headers["X-CSRF-Token"] = csrfToken;

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  let response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      method,
      headers,
      credentials: "include", // send the HttpOnly session cookie
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: controller.signal,
    });
  } catch (error) {
    if (error.name === "AbortError") {
      throw new ApiError("The request timed out. Check the workflow status before retrying.", {
        code: "timeout",
      });
    }
    throw new ApiError("Could not reach the backend. Is it running?", { code: "network" });
  } finally {
    clearTimeout(timer);
  }

  const text = await response.text();
  let data = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      throw new ApiError("The backend sent an unexpected response.", {
        status: response.status,
        code: "unexpected_response",
      });
    }
  }
  if (!response.ok) {
    // An expired or missing session on a normal request: back to the login page.
    if (response.status === 401 && !signInRequest && onUnauthorized) onUnauthorized();
    throw new ApiError(errorMessage(response.status, data), {
      status: response.status,
      detail: data?.detail ?? null,
    });
  }
  return data;
}

// A workflow view must at least say which thread it is and what state it is in.
function checkWorkflowView(view) {
  if (typeof view?.thread_id !== "string" || typeof view?.status !== "string") {
    throw new ApiError("The backend sent an unexpected workflow response.", {
      code: "unexpected_response",
    });
  }
  return view;
}

export function getHealth() {
  return request("/api/health");
}

export async function listConsultations() {
  const rows = await request("/api/consultations");
  if (!Array.isArray(rows)) {
    throw new ApiError("The backend sent an unexpected consultation list.", {
      code: "unexpected_response",
    });
  }
  return rows;
}

// The clinician's follow-up requests that are pending scheduling, newest first. Read-only:
// requests are only ever created by the follow-up workflow, after approval.
export async function listPendingFollowUps() {
  const items = await request("/api/follow-up-requests?status=pending_scheduling");
  if (!Array.isArray(items)) {
    throw new ApiError("The backend sent an unexpected follow-up list.", { code: "unexpected_response" });
  }
  return items;
}

// Read-only patient record for one of the clinician's consultations. The backend reads
// it through the MCP get_patient_record tool, which checks access and audits the read.
export async function getPatientRecord(consultationId, patientId) {
  const record = await request(
    `/api/consultations/${consultationId}/patient-record?patient_id=${encodeURIComponent(patientId)}`,
  );
  if (!record?.patient || !record?.allergies || !record?.current_medications || !record?.medical_conditions) {
    throw new ApiError("The backend sent an unexpected patient record.", { code: "unexpected_response" });
  }
  return record;
}

export async function startNoteWorkflow(consultationId, { patientId, sourceSegments }) {
  const view = await request(`/api/consultations/${consultationId}/workflows/note`, {
    method: "POST",
    body: { patient_id: patientId, source_segments: sourceSegments },
    timeoutMs: WORKFLOW_TIMEOUT_MS,
  });
  return checkWorkflowView(view);
}

export async function startFollowUpWorkflow(consultationId, { patientId, sourceSegments, followUp }) {
  const view = await request(`/api/consultations/${consultationId}/workflows/follow-up`, {
    method: "POST",
    body: { patient_id: patientId, source_segments: sourceSegments, follow_up: followUp },
    timeoutMs: WORKFLOW_TIMEOUT_MS,
  });
  return checkWorkflowView(view);
}

// decision: { action: "approve" | "edit" | "reject", review_confirmed,
//             acknowledged_finding_ids, draft | follow_up }
export async function resumeWorkflow(threadId, decision) {
  const view = await request(`/api/workflows/${encodeURIComponent(threadId)}/resume`, {
    method: "POST",
    body: decision,
    timeoutMs: WORKFLOW_TIMEOUT_MS,
  });
  return checkWorkflowView(view);
}

export async function getWorkflow(threadId) {
  return checkWorkflowView(await request(`/api/workflows/${encodeURIComponent(threadId)}`));
}

// The clinician's decision that a signed note's follow-up plan needs no request. The
// reason is a fixed code: arranged_elsewhere, plan_changed, or patient_declined.
export function recordFollowUpNotNeeded(consultationId, { patientId, reason }) {
  return request(`/api/consultations/${consultationId}/follow-up-not-needed`, {
    method: "POST",
    body: { patient_id: patientId, reason },
  });
}

// ---- Sign-in -----------------------------------------------------------------------

// Returns { user: { id, name, email, role }, csrf_token }. The session cookie is set by
// the backend and never visible to this code.
export async function login(email, password) {
  const result = await request("/api/auth/login", {
    method: "POST",
    body: { email, password },
    signInRequest: true,
  });
  setCsrfToken(result.csrf_token);
  return result.user;
}

// The signed-in user after a page reload, or an ApiError with status 401.
export async function getCurrentUser() {
  const result = await request("/api/auth/me", { signInRequest: true });
  setCsrfToken(result.csrf_token);
  return result.user;
}

export async function logout() {
  try {
    await request("/api/auth/logout", { method: "POST", signInRequest: true });
  } finally {
    setCsrfToken(null);
  }
}
