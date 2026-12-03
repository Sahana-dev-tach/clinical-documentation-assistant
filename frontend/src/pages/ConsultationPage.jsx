import { FilePen, FileText, Lock, RefreshCw, RotateCcw, Stethoscope } from "lucide-react";
import { useState } from "react";

import FollowUpDecision, { hasFollowUpPlan } from "../components/FollowUpDecision.jsx";
import NoteReview from "../components/NoteReview.jsx";
import PatientRecord from "../components/PatientRecord.jsx";
import PatientSummary from "../components/PatientSummary.jsx";
import StatusMessage from "../components/StatusMessage.jsx";
import TranscriptInput from "../components/TranscriptInput.jsx";
import { IconButton, PageHeader } from "../components/ui.jsx";
import { useWorkflow } from "../hooks/useWorkflow.js";
import { startNoteWorkflow } from "../services/api.js";
import { checkSourceSegments, toSourceSegments } from "../utils/transcript.js";

// Remount the review whenever the backend returns new content or findings, so old
// confirmations and acknowledgements never carry over to changed content.
function reviewKey(view) {
  return JSON.stringify([
    view.thread_id, view.status, view.report, view.content, view.medication_changes, view.medication_report,
  ]);
}

// Shown instead of the transcript form once the consultation has a signed note.
function NoteLocked() {
  return (
    <section className="card" aria-label="Signed note">
      <div className="card__header card__header--plain">
        <h2 className="card__title">
          <Lock size={18} aria-hidden="true" /> Note signed and locked
        </h2>
      </div>
      <p className="text-muted">
        This consultation already has a signed clinical note. A signed note is final: it cannot be edited or
        replaced by a new draft. You can still create a follow-up request for this consultation.
      </p>
    </section>
  );
}

export default function ConsultationPage({ consultation, transcript, onTranscriptChange, onCreateFollowUp }) {
  const workflow = useWorkflow(consultation.consultation_id, "note");
  const [inputError, setInputError] = useState(null);
  // The record the side panel loaded, reused by the medication review (no second read).
  const [record, setRecord] = useState(null);
  const { view, busy } = workflow;
  // Locked when the dashboard reported a saved note, when this page just saved one, or
  // when the backend refused a new draft because a note was signed elsewhere.
  const lockedByServer = workflow.errorCode === "note_locked";
  const locked = (consultation.saved_note_count ?? 0) > 0 || view?.status === "saved" || lockedByServer;
  // A signed note with a follow-up plan needs a follow-up request or a "not needed"
  // decision: from the note just saved here, or as reported by the dashboard.
  const savedWithPlan = view?.status === "saved" && hasFollowUpPlan(view.content);
  const needsFollowUpDecision = savedWithPlan || (!view && consultation.follow_up_missing);
  const followUpDecision = needsFollowUpDecision && (
    <FollowUpDecision
      consultation={consultation}
      plan={savedWithPlan ? view.content.follow_up_plan : null}
      onCreate={onCreateFollowUp}
    />
  );

  function generate(event) {
    event.preventDefault();
    const segments = toSourceSegments(transcript);
    const problem = checkSourceSegments(segments);
    setInputError(problem);
    if (problem) return;
    workflow.start(() =>
      startNoteWorkflow(consultation.consultation_id, {
        patientId: consultation.patient.id,
        sourceSegments: segments,
      }),
    );
  }

  return (
    <div className="stack stack--lg">
      <PageHeader
        icon={Stethoscope}
        title="Consultation workspace"
        description="Draft a clinical note from the consultation, check it, and approve it. Nothing is saved until you approve."
      />
      <PatientSummary consultation={consultation} />

      <div className="workspace">
        <div className="stack workspace__main">
          {!view && locked && <NoteLocked />}
          {!view && followUpDecision}

          {!view && !locked && (
            <form className="card" onSubmit={generate}>
              <div className="card__header card__header--plain">
                <h2 className="card__title">
                  <FileText size={18} aria-hidden="true" /> Consultation transcript
                </h2>
              </div>
              <p className="text-muted">
                The backend drafts the note from this transcript and the patient record, runs the safety
                checks, and pauses for your review.
              </p>
              <TranscriptInput value={transcript} onChange={onTranscriptChange} disabled={busy} />
              {inputError && <StatusMessage tone="warning">{inputError}</StatusMessage>}
              <div className="actions">
                <button type="submit" className="button button--primary" disabled={busy}>
                  <FilePen size={16} aria-hidden="true" />
                  Generate draft note
                </button>
              </div>
            </form>
          )}

          {busy && (
            <StatusMessage tone="loading" title="Working...">
              The backend is running the clinical note workflow. Generation can take up to a minute.
            </StatusMessage>
          )}
          {workflow.error && !lockedByServer && (
            <StatusMessage tone="error" title="Request failed">
              {workflow.error}
            </StatusMessage>
          )}

          {view && (
            <>
              <div className="workflow-bar">
                <span className="workflow-bar__id" title="LangGraph thread used to resume this workflow">
                  Workflow {view.thread_id}
                </span>
                <div className="actions">
                  <IconButton icon={RefreshCw} size="small" disabled={busy} onClick={workflow.refresh}>
                    Refresh status
                  </IconButton>
                  {!locked && (
                    <IconButton icon={RotateCcw} size="small" disabled={busy} onClick={workflow.reset}>
                      Start a new note
                    </IconButton>
                  )}
                </div>
              </div>
              <NoteReview key={reviewKey(view)} view={view} busy={busy} onResume={workflow.resume} record={record} />
              {followUpDecision}
            </>
          )}
        </div>
        <aside className="stack workspace__side" aria-label="Patient context">
          <PatientRecord consultation={consultation} compact onLoaded={setRecord} />
        </aside>
      </div>
    </div>
  );
}
