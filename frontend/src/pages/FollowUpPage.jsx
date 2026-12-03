import {
  CalendarClock,
  Circle,
  CircleCheck,
  CircleX,
  Clock,
  FileText,
  RefreshCw,
  RotateCcw,
} from "lucide-react";
import { useState } from "react";

import FollowUpForm from "../components/FollowUpForm.jsx";
import PatientSummary from "../components/PatientSummary.jsx";
import ReviewPanel from "../components/ReviewPanel.jsx";
import StatusMessage from "../components/StatusMessage.jsx";
import TranscriptInput from "../components/TranscriptInput.jsx";
import { IconButton, PageHeader, StatusBadge } from "../components/ui.jsx";
import WorkflowOutcome from "../components/WorkflowOutcome.jsx";
import { useWorkflow } from "../hooks/useWorkflow.js";
import { startFollowUpWorkflow } from "../services/api.js";
import { checkSourceSegments, toSourceSegments } from "../utils/transcript.js";
import { refusalText } from "../utils/workflowText.js";

// A follow-up request is a request for scheduling, never a booked appointment.
function RequestNotice() {
  return (
    <StatusMessage tone="info" title="This is a request, not an appointment">
      Approving creates a follow-up request for the scheduling team. It does not book a date or time.
    </StatusMessage>
  );
}

const STEP_ICONS = { done: CircleCheck, current: Clock, stopped: CircleX, todo: Circle };

// Where the request is in its workflow, from the backend's status.
function FollowUpSteps({ view }) {
  const status = view?.status;
  const reached = !view ? 1 : status === "awaiting_review" ? 3 : status === "saved" ? 5 : null;
  const stopped = {
    blocked: [2, "Blocked by safety checks"],
    rejected: [3, "Rejected by doctor"],
    failed: [4, "Could not be created"],
    save_unconfirmed: [4, "Creation not confirmed"],
  }[status];
  const steps = ["Details entered", "Safety checks", "Doctor approval", "Request created"];
  return (
    <ol className="steps" aria-label="Follow-up request progress">
      {steps.map((text, index) => {
        const step = index + 1;
        let state = "todo";
        if (stopped) state = step < stopped[0] ? "done" : step === stopped[0] ? "stopped" : "todo";
        else if (step < reached) state = "done";
        else if (step === reached) state = "current";
        const Icon = STEP_ICONS[state];
        return (
          <li key={text} className={`steps__item steps__item--${state}`}>
            <Icon size={16} aria-hidden="true" />
            {state === "stopped" ? stopped[1] : text}
          </li>
        );
      })}
    </ol>
  );
}

function RequestSummary({ followUp }) {
  return (
    <section className="card" aria-label="Follow-up request">
      <div className="card__header card__header--plain">
        <h3 className="card__title">
          <CalendarClock size={18} aria-hidden="true" /> Follow-up request
        </h3>
        <StatusBadge tone="neutral">Clinician-entered</StatusBadge>
      </div>
      <dl className="info-grid">
        <div className="info-tile">
          <dt>Type</dt>
          <dd>{followUp.follow_up_type}</dd>
        </div>
        <div className="info-tile">
          <dt>Requested interval</dt>
          <dd>
            {followUp.requested_interval_value} {followUp.requested_interval_unit}
          </dd>
        </div>
        <div className="info-tile">
          <dt>Patient response</dt>
          <dd>{followUp.patient_response.replace("_", " ")}</dd>
        </div>
      </dl>
      <p className="follow-up__reason">
        <span className="text-muted">Clinical reason:</span> {followUp.clinical_reason}
      </p>
    </section>
  );
}

function SavedRequest({ view }) {
  const status = view.follow_up_request_status;
  return (
    <section className="card saved-request" aria-label="Created follow-up request">
      <span className="saved-request__icon" aria-hidden="true">
        <CalendarClock size={22} />
      </span>
      <div>
        <p className="eyebrow">Follow-up request submitted</p>
        {status ? (
          <p className="saved-request__status">
            Request status: <StatusBadge tone="warning" icon={Clock}>{status.replaceAll("_", " ")}</StatusBadge>
          </p>
        ) : (
          <p className="saved-request__status">The backend did not report the request status; check the record.</p>
        )}
        <p className="text-muted">
          Request {view.follow_up_request_id} was created through the MCP server. It is not an appointment: the
          date and time are arranged separately by scheduling.
        </p>
      </div>
    </section>
  );
}

function reviewKey(view) {
  return JSON.stringify([view.thread_id, view.status, view.report, view.follow_up]);
}

export default function FollowUpPage({ consultation, transcript, onTranscriptChange }) {
  const workflow = useWorkflow(consultation.consultation_id, "follow_up");
  const [editing, setEditing] = useState(false);
  const [inputError, setInputError] = useState(null);
  const { view, busy } = workflow;
  const segments = toSourceSegments(transcript);

  function start(followUp) {
    const problem = checkSourceSegments(segments);
    setInputError(problem);
    if (problem) return;
    workflow.start(() =>
      startFollowUpWorkflow(consultation.consultation_id, {
        patientId: consultation.patient.id,
        sourceSegments: segments,
        followUp,
      }),
    );
  }

  async function submitEdit(followUp) {
    const next = await workflow.resume({ action: "edit", follow_up: followUp });
    if (next && next.refusal_code !== "INVALID_EDIT") setEditing(false);
  }

  return (
    <div className="stack stack--lg">
      <PageHeader
        icon={CalendarClock}
        title="Follow-up request"
        description="Record the follow-up you agreed with the patient. It is checked, then approved by you, and sent for scheduling."
      />
      <PatientSummary consultation={consultation} />
      <FollowUpSteps view={view} />

      <div className="workspace">
        <div className="stack workspace__main">
          {!view && (
            <>
              <section className="card">
                <div className="card__header card__header--plain">
                  <h2 className="card__title">
                    <FileText size={18} aria-hidden="true" /> Consultation transcript
                  </h2>
                </div>
                <p className="text-muted">The follow-up request is checked against this transcript.</p>
                <TranscriptInput value={transcript} onChange={onTranscriptChange} disabled={busy} rows={6} />
                {inputError && <StatusMessage tone="warning">{inputError}</StatusMessage>}
              </section>
              <FollowUpForm segments={segments} busy={busy} submitLabel="Check follow-up request" onSubmit={start} />
            </>
          )}

          {busy && <StatusMessage tone="loading" title="Working..." />}
          {workflow.error && (
            <StatusMessage tone="error" title="Request failed">
              {workflow.error}
            </StatusMessage>
          )}

          {view && (
            <div className="stack" key={reviewKey(view)}>
              <div className="workflow-bar">
                <span className="workflow-bar__id" title="LangGraph thread used to resume this workflow">
                  Workflow {view.thread_id}
                </span>
                <div className="actions">
                  <IconButton icon={RefreshCw} size="small" disabled={busy} onClick={workflow.refresh}>
                    Refresh status
                  </IconButton>
                  <IconButton icon={RotateCcw} size="small" disabled={busy} onClick={workflow.reset}>
                    Start a new request
                  </IconButton>
                </div>
              </div>

              {view.status === "saved" && <SavedRequest view={view} />}
              {view.status !== "saved" && view.status !== "awaiting_review" && <WorkflowOutcome view={view} />}

              {view.status === "awaiting_review" && (
                <>
                  {view.refusal_code && (
                    <StatusMessage tone="warning" title="Decision not accepted">
                      {refusalText(view.refusal_code)}
                    </StatusMessage>
                  )}
                  {editing ? (
                    <FollowUpForm
                      initialDraft={view.follow_up}
                      segments={segments}
                      busy={busy}
                      submitLabel="Submit edits for validation"
                      onSubmit={submitEdit}
                      onCancel={() => setEditing(false)}
                    />
                  ) : (
                    <>
                      <RequestSummary followUp={view.follow_up} />
                      <ReviewPanel
                        report={view.report}
                        busy={busy}
                        confirmText="I have reviewed this follow-up request."
                        onApprove={(ids) =>
                          workflow.resume({ action: "approve", review_confirmed: true, acknowledged_finding_ids: ids })
                        }
                        onReject={() => workflow.resume({ action: "reject" })}
                        onEdit={() => setEditing(true)}
                      />
                    </>
                  )}
                </>
              )}
            </div>
          )}
        </div>
        <aside className="stack workspace__side" aria-label="Request guidance">
          <RequestNotice />
          <section className="card">
            <h3 className="card__title">
              <Clock size={17} aria-hidden="true" /> Pending scheduling vs. appointment
            </h3>
            <ul className="guidance">
              <li>
                <strong>Pending scheduling</strong> — the request exists; no date or time has been arranged.
              </li>
              <li>
                <strong>Appointment</strong> — only exists once the scheduling team books it, outside this
                application.
              </li>
            </ul>
          </section>
        </aside>
      </div>
    </div>
  );
}
