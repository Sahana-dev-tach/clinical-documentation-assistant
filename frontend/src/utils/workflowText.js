// Display text for codes the backend returns. These are labels only: every decision
// (guardrails, approval, saving) is made by the backend.

export const NOTE_SECTION_LABELS = {
  presenting_complaint: "Presenting complaint",
  history_of_presenting_complaint: "History of presenting complaint",
  relevant_medical_history: "Relevant medical history",
  current_medications: "Current medications",
  allergies: "Allergies",
  examination_findings: "Examination findings",
  assessment: "Assessment",
  management_plan: "Management plan",
  follow_up_plan: "Follow-up plan",
};

export const DECISION_LABELS = {
  pass: "Passed checks",
  needs_review: "Needs review",
  block: "Blocked",
};

export const DECISION_HELP = {
  pass: "No issues were found. Read the content, confirm your review, then approve.",
  needs_review: "Some items need your attention. Check each one and tick it before approving.",
  block: "Blocking issues were found. This content cannot be approved.",
};

const SEVERITY_ORDER = { block: 0, needs_review: 1, info: 2 };

export function sortFindings(findings) {
  return [...findings].sort((a, b) => (SEVERITY_ORDER[a.severity] ?? 3) - (SEVERITY_ORDER[b.severity] ?? 3));
}

// "allergies.statements[0].name" -> "Allergies · statement 1 · name"
// "medication_changes[1].dose" -> "Medication 2 · dose"
export function fieldLabel(path) {
  const medication = path.match(/^medication_changes\[(\d+)\]\.?(.*)$/);
  if (medication) {
    const [, index, rest] = medication;
    const detail = rest.startsWith("allergy.") ? "allergy check" : rest.replaceAll("_", " ");
    return [`Medication ${Number(index) + 1}`, detail].filter(Boolean).join(" · ");
  }
  if (path === "medication_changes") return "Medications";
  const parts = path.split(".");
  const [first, ...rest] = parts;
  const section =
    NOTE_SECTION_LABELS[first] ??
    { follow_up: "Follow-up request", context: "Patient record", workflow: "Workflow", pipeline: "Safety checks" }[first] ??
    first;
  const details = rest.map((part) => {
    const statement = part.match(/^statements\[(\d+)\]$/);
    return statement ? `statement ${Number(statement[1]) + 1}` : part.replaceAll("_", " ");
  });
  return [section, ...details].join(" · ");
}

const ERROR_MESSAGES = {
  generation_not_configured: "Note generation is not configured on the backend (OpenAI key or model missing).",
  generation_timeout: "Note generation timed out. Start a new workflow to try again.",
  generation_rate_limited: "The AI service is rate limited. Wait a moment, then start a new workflow.",
  generation_auth_failed: "The backend could not authenticate with the AI service.",
  generation_request_rejected: "The AI service rejected the request. Check OPENAI_MODEL and optional settings such as OPENAI_TEMPERATURE in backend/.env.",
  generation_service_error: "The AI service is unavailable. Try again later.",
  generation_incomplete: "The AI service returned an incomplete draft.",
  generation_refused: "The AI service declined to draft this note.",
  generation_invalid_response: "The AI service returned a draft in an invalid format.",
  generation_failed: "Note generation failed.",
  audit_unavailable: "The audit log could not be written, so the workflow stopped.",
  record_unavailable: "The patient record is not available for this clinician and consultation.",
  mcp_unavailable: "The MCP server is unavailable.",
  mcp_error: "The MCP server returned an error.",
  approval_failed: "The approval could not be recorded. Nothing was saved.",
  note_locked: "This consultation already has a signed note, which is locked. This draft was not saved.",
  save_rejected: "The MCP server rejected the save. Nothing was saved.",
  save_outcome_unknown: "The save could not be confirmed. Check the record before trying again.",
};

export function errorText(code) {
  return ERROR_MESSAGES[code] ?? `The workflow stopped (${code ?? "unknown error"}).`;
}

const REFUSAL_MESSAGES = {
  REVIEW_NOT_CONFIRMED: "Confirm that you have reviewed the exact content before approving.",
  BLOCKING_FINDINGS: "The content has blocking findings and cannot be approved.",
  ACKNOWLEDGEMENT_MISMATCH: "Acknowledge every finding that needs review, then approve again.",
  INVALID_REVIEW: "The decision could not be read. Please try again.",
  MEDICATION_REVIEW_NOT_CONFIRMED: "Confirm every medication item in the medication review before approving.",
  MEDICATION_BLOCKING_FINDINGS: "A medication item has blocking findings. Fix it (Edit) or remove it (Reject), then approve.",
  MEDICATION_ACKNOWLEDGEMENT_MISMATCH: "Tick every medication finding that needs review, then approve again.",
  INVALID_EDIT: "The edit does not match the required structure. Check that documented sections have statements, not-documented sections have none, and no field is empty.",
};

export function refusalText(code) {
  return REFUSAL_MESSAGES[code] ?? `The backend refused the decision (${code}).`;
}
