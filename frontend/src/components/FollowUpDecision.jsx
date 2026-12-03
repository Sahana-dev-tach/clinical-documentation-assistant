import { CalendarClock, CalendarPlus, CircleSlash } from "lucide-react";
import { useState } from "react";

import { ApiError, recordFollowUpNotNeeded } from "../services/api.js";
import StatusMessage from "./StatusMessage.jsx";

const NOT_DOCUMENTED = "Not documented in this consultation.";

export const NOT_NEEDED_REASONS = [
  ["arranged_elsewhere", "Follow-up arranged another way"],
  ["plan_changed", "Plan changed: no follow-up needed"],
  ["patient_declined", "Patient declined follow-up"],
];

// Same rule as the backend: the plan counts unless it is empty or "not documented".
export function hasFollowUpPlan(content) {
  const plan = content?.follow_up_plan;
  return typeof plan === "string" && plan.trim() !== "" && plan.trim() !== NOT_DOCUMENTED;
}

// Shown after a note with a follow-up plan is signed. The doctor must either create the
// follow-up request or record why none is needed; until then the dashboard flags it.
export default function FollowUpDecision({ consultation, plan, onCreate }) {
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [recorded, setRecorded] = useState(null);

  if (recorded) {
    return (
      <StatusMessage tone="success" title="Decision recorded">
        No follow-up request needed: {NOT_NEEDED_REASONS.find(([code]) => code === recorded)[1].toLowerCase()}.
      </StatusMessage>
    );
  }

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await recordFollowUpNotNeeded(consultation.consultation_id, {
        patientId: consultation.patient.id,
        reason,
      });
      setRecorded(reason);
    } catch (err) {
      setError(
        err instanceof ApiError && err.status === 502
          ? "The decision was not recorded. This consultation may already have a follow-up request or a decision: refresh the dashboard to check."
          : err instanceof ApiError
            ? err.message
            : "The decision could not be recorded. Please try again.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card" aria-label="Follow-up action required">
      <div className="card__header card__header--plain">
        <h2 className="card__title">
          <CalendarClock size={18} aria-hidden="true" /> Follow-up action required
        </h2>
      </div>
      <p>The signed note includes a follow-up plan{plan ? ":" : "."}</p>
      {plan && <p className="follow-up__reason">{plan}</p>}
      <p className="text-muted">
        Create the follow-up request, or record why none is needed. Until you do, this consultation is
        flagged &quot;Follow-up missing&quot; on the dashboard.
      </p>
      <div className="actions">
        <button type="button" className="button button--primary" disabled={busy} onClick={onCreate}>
          <CalendarPlus size={16} aria-hidden="true" />
          Create follow-up request
        </button>
      </div>
      <form className="actions" onSubmit={submit}>
        <label className="field">
          Or, no request needed because
          <select required value={reason} onChange={(event) => setReason(event.target.value)} disabled={busy}>
            <option value="">Select a reason...</option>
            {NOT_NEEDED_REASONS.map(([code, text]) => (
              <option key={code} value={code}>
                {text}
              </option>
            ))}
          </select>
        </label>
        <button type="submit" className="button" disabled={busy || !reason}>
          <CircleSlash size={16} aria-hidden="true" />
          No request needed
        </button>
      </form>
      {error && <StatusMessage tone="error">{error}</StatusMessage>}
    </section>
  );
}
