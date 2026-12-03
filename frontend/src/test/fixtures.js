// Synthetic data shaped like the backend's real responses. No real patient data.

export const CONSULTATION = {
  consultation_id: "11111111-1111-4111-8111-111111111111",
  status: "completed",
  started_at: "2026-01-02T09:00:00+00:00",
  patient: {
    id: "22222222-2222-4222-8222-222222222222",
    reference_code: "SYNTHETIC-DEMO-001",
    given_name: "Fictional",
    family_name: "Demo Patient",
    date_of_birth: "1980-01-01",
  },
};

const notDocumented = { status: "not_documented", statements: [] };

export const DRAFT = {
  presenting_complaint: notDocumented,
  history_of_presenting_complaint: {
    status: "documented",
    statements: [
      {
        kind: "text",
        provenance: "ai_generated",
        text: "Patient reports a dry cough for three days",
        evidence: [{ source_id: "s1", quote: "Patient reports a dry cough for three days" }],
      },
    ],
  },
  relevant_medical_history: notDocumented,
  current_medications: notDocumented,
  allergies: notDocumented,
  examination_findings: notDocumented,
  assessment: notDocumented,
  management_plan: notDocumented,
  follow_up_plan: notDocumented,
};

export const CONTENT = {
  presenting_complaint: "Not documented in this consultation.",
  history_of_presenting_complaint: "Patient reports a dry cough for three days",
  relevant_medical_history: "Not documented in this consultation.",
  current_medications: "Not documented in this consultation.",
  allergies: "Not documented in this consultation.",
  examination_findings: "Not documented in this consultation.",
  assessment: "Not documented in this consultation.",
  management_plan: "Not documented in this consultation.",
  follow_up_plan: "Not documented in this consultation.",
};

export const REVIEW_FINDING = {
  id: "aaaa1111bbbb2222",
  code: "ALLERGY_ABSENCE_FROM_CONSULTATION_ONLY",
  severity: "needs_review",
  field_path: "allergies.statements[0]",
  message: "Recorded allergy status is unknown; absence relies on the consultation only.",
};

export const BLOCK_FINDING = {
  id: "cccc3333dddd4444",
  code: "EVIDENCE_QUOTE_NOT_FOUND",
  severity: "block",
  field_path: "assessment.statements[0]",
  message: "Evidence quote does not appear in the cited source.",
};

export function noteView(overrides = {}) {
  return {
    thread_id: "thread-note-1",
    workflow_type: "note",
    status: "awaiting_review",
    report: { findings: [], decision: "pass" },
    draft: DRAFT,
    content: CONTENT,
    refusal_code: null,
    ...overrides,
  };
}

export const FOLLOW_UP = {
  follow_up_type: "Cough review",
  requested_interval_value: 2,
  requested_interval_unit: "weeks",
  clinical_reason: "Review cough",
  patient_response: "accepted",
  provenance: "clinician_authored",
  evidence: [{ source_id: "s2", quote: "review in 2 weeks" }],
};

export function followUpView(overrides = {}) {
  return {
    thread_id: "thread-follow-up-1",
    workflow_type: "follow_up",
    status: "awaiting_review",
    report: { findings: [], decision: "pass" },
    follow_up: FOLLOW_UP,
    refusal_code: null,
    appointment_confirmed: false,
    ...overrides,
  };
}

// Shape returned by GET /api/consultations/{id}/patient-record (MCP get_patient_record).
export const RECORD = {
  patient: CONSULTATION.patient,
  medical_conditions: { information_status: "available", items: [{ name: "Asthma", status: "active" }] },
  current_medications: {
    information_status: "available",
    items: [{ name: "Salbutamol", dose: "100 micrograms", route: "inhaled", frequency: "as required",
              status: "current", started_on: null, ended_on: null }],
  },
  allergies: {
    information_status: "available",
    items: [{ status: "known_allergy", substance: "Penicillin", reaction: "Rash", severity: "moderate" }],
  },
};

// Shape returned by GET /api/follow-up-requests?status=pending_scheduling.
export function pendingFollowUp(overrides = {}) {
  return {
    follow_up_request_id: "44444444-4444-4444-8444-444444444444",
    status: "pending_scheduling",
    follow_up_type: "routine review",
    clinical_reason: "Review cough in 2 weeks if it persists",
    requested_interval_value: 2,
    requested_interval_unit: "weeks",
    patient_response: "accepted",
    created_at: "2026-01-02T10:00:00+00:00",
    consultation: CONSULTATION,
    ...overrides,
  };
}

// Medication review fixtures (shapes returned in a note workflow view).
export const AMOXICILLIN_CHANGE = {
  action: "new",
  name: "Amoxicillin",
  strength: null,
  dose: "500 mg",
  route: "oral",
  frequency: "three times daily",
  duration: null,
  start_date: null,
  end_date: null,
  record_source_id: null,
  provenance: "ai_generated",
  evidence: [{ source_id: "s4", quote: "Start amoxicillin 500 mg oral three times daily" }],
};

export const ALLERGY_CONFLICT_FINDING = {
  id: "med0allergy00001",
  code: "MEDICATION_ALLERGY_CONFLICT",
  severity: "needs_review",
  field_path: "medication_changes[0].allergy.record.allergies.0",
  message: "Possible conflict with a recorded allergy. Check the recorded substance and reaction before saving.",
};

export const INTERACTIONS_INFO = {
  id: "medinteractions1",
  code: "MEDICATION_INTERACTIONS_NOT_CHECKED",
  severity: "info",
  field_path: "medication_changes",
  message: "Drug interactions were not checked: no verified interaction source is configured.",
};

export const FREQUENCY_BLOCK = {
  id: "med0frequency001",
  code: "MEDICATION_DETAILS_INCOMPLETE",
  severity: "block",
  field_path: "medication_changes[0].frequency",
  message: "A prescription or change needs a dose or strength and a frequency before it can be saved.",
};

export function medicationView(overrides = {}) {
  return noteView({
    medication_changes: [AMOXICILLIN_CHANGE],
    medication_report: { decision: "needs_review", findings: [ALLERGY_CONFLICT_FINDING, INTERACTIONS_INFO] },
    medication_conflicts: [{
      change_index: 0, medication: "Amoxicillin", allergy_substance: "Penicillin", reaction: "Nausea",
      severity: null, match: "same_class", drug_class: "penicillins",
    }],
    ...overrides,
  });
}
