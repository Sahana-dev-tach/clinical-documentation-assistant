import { useState } from "react";

import { errorText, refusalText } from "../utils/workflowText.js";
import MedicationReview, { medicationsReady } from "./MedicationReview.jsx";
import NoteContent from "./NoteContent.jsx";
import NoteEditor from "./NoteEditor.jsx";
import ReviewPanel from "./ReviewPanel.jsx";
import StatusMessage from "./StatusMessage.jsx";
import WorkflowOutcome from "./WorkflowOutcome.jsx";

// What happened to the medication changes after the note was saved. Never says a
// medication was saved unless the MCP server confirmed it.
function MedicationOutcome({ view }) {
  if (!view.medication_status) return null;
  if (view.medication_status === "saved") {
    const created = view.medication_result?.created_medication_ids?.length;
    const ended = view.medication_result?.ended_medication_ids?.length;
    return (
      <StatusMessage tone="success" title="Medication changes saved">
        Recorded in the patient&apos;s medication list through the MCP server
        {view.medication_result ? ` (${created} added or updated, ${ended} ended)` : ""}. No prescription was issued
        or sent.
      </StatusMessage>
    );
  }
  return (
    <StatusMessage
      tone={view.medication_status === "save_unconfirmed" ? "warning" : "error"}
      title={view.medication_status === "save_unconfirmed" ? "Medication changes not confirmed" : "Medication changes not saved"}
    >
      {errorText(view.medication_error_code)} The note itself was saved.
    </StatusMessage>
  );
}

// Doctor review of a paused note workflow. Every action becomes a resume decision that
// the backend checks: approve (with confirmation and acknowledgements), edit (validated
// again, then reviewed again), or reject.
export default function NoteReview({ view, busy, onResume, record }) {
  const [editing, setEditing] = useState(false);
  const [medConfirmed, setMedConfirmed] = useState([]);
  const [medAcknowledged, setMedAcknowledged] = useState([]);
  const changes = view.medication_changes ?? [];

  if (view.status === "saved") {
    return (
      <>
        <StatusMessage tone="success" title="Note approved and saved">
          Saved through the MCP server as note {view.note_id}
          {view.version != null && `, version ${view.version}`}.
        </StatusMessage>
        <MedicationOutcome view={view} />
      </>
    );
  }
  if (view.status !== "awaiting_review") {
    return <WorkflowOutcome view={view} />;
  }

  async function submitEdit(draft) {
    const next = await onResume({ action: "edit", draft });
    // Stay in the editor if the backend could not accept the edited structure.
    if (next && next.refusal_code !== "INVALID_EDIT") setEditing(false);
  }

  const toggle = (setter) => (value) =>
    setter((items) => (items.includes(value) ? items.filter((x) => x !== value) : [...items, value]));

  const medicationReviewIds = (view.medication_report?.findings ?? [])
    .filter((f) => f.severity === "needs_review")
    .map((f) => f.id);

  function approve(ids) {
    const decision = { action: "approve", review_confirmed: true, acknowledged_finding_ids: ids };
    if (changes.length > 0) {
      decision.medications_confirmed = true;
      decision.acknowledged_medication_finding_ids = medAcknowledged.filter((id) => medicationReviewIds.includes(id));
    }
    return onResume(decision);
  }

  return (
    <>
      {view.refusal_code && (
        <StatusMessage tone="warning" title="Decision not accepted">
          {refusalText(view.refusal_code)}
        </StatusMessage>
      )}
      {editing ? (
        <NoteEditor
          draft={view.draft}
          busy={busy}
          onSubmit={submitEdit}
          onCancel={() => setEditing(false)}
        />
      ) : (
        <>
          <NoteContent content={view.content} draft={view.draft} />
          <MedicationReview
            changes={changes}
            report={view.medication_report}
            conflicts={view.medication_conflicts ?? []}
            record={record}
            busy={busy}
            confirmed={medConfirmed}
            acknowledged={medAcknowledged}
            onToggleConfirm={toggle(setMedConfirmed)}
            onToggleAck={toggle(setMedAcknowledged)}
            onEdit={(edited) => onResume({ action: "edit", medication_changes: edited })}
          />
          <ReviewPanel
            report={view.report}
            busy={busy}
            confirmText="I have reviewed the exact note content shown above."
            medicationsReady={changes.length === 0 || medicationsReady(changes, view.medication_report, medConfirmed, medAcknowledged)}
            medicationsBlocked={changes.length > 0 && view.medication_report?.decision === "block"}
            onApprove={approve}
            onReject={() => onResume({ action: "reject" })}
            onEdit={() => setEditing(true)}
          />
        </>
      )}
    </>
  );
}
