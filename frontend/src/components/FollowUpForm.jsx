import { CalendarClock, Send, X } from "lucide-react";
import { useState } from "react";

import { findSegmentWithQuote } from "../utils/transcript.js";

// Clinician-entered follow-up details, shaped as the backend's FollowUpDraft.
// Nothing here is generated: every value comes from the doctor.

const EMPTY = {
  follow_up_type: "",
  requested_interval_value: "",
  requested_interval_unit: "weeks",
  clinical_reason: "",
  patient_response: "",
  quote: "",
};

function fromDraft(draft) {
  if (!draft) return EMPTY;
  return {
    follow_up_type: draft.follow_up_type,
    requested_interval_value: String(draft.requested_interval_value),
    requested_interval_unit: draft.requested_interval_unit,
    clinical_reason: draft.clinical_reason,
    patient_response: draft.patient_response,
    quote: draft.evidence?.[0]?.quote ?? "",
  };
}

export default function FollowUpForm({ initialDraft, segments, busy, submitLabel, onSubmit, onCancel }) {
  const [values, setValues] = useState(() => fromDraft(initialDraft));
  const [error, setError] = useState(null);

  function set(field) {
    return (event) => setValues((current) => ({ ...current, [field]: event.target.value }));
  }

  function submit(event) {
    event.preventDefault();
    const quote = values.quote.trim();
    let evidence = [];
    if (quote) {
      const segment = findSegmentWithQuote(segments, quote);
      if (!segment) {
        setError("The supporting quote must be copied exactly from the transcript.");
        return;
      }
      evidence = [{ source_id: segment.id, quote }];
    }
    setError(null);
    onSubmit({
      follow_up_type: values.follow_up_type.trim(),
      requested_interval_value: Number(values.requested_interval_value),
      requested_interval_unit: values.requested_interval_unit,
      clinical_reason: values.clinical_reason.trim(),
      patient_response: values.patient_response,
      provenance: "clinician_authored",
      evidence,
    });
  }

  return (
    <form className="card" onSubmit={submit} aria-label="Follow-up details">
      <div className="card__header card__header--plain">
        <h3 className="card__title">
          <CalendarClock size={18} aria-hidden="true" /> Follow-up details
        </h3>
      </div>
      <p className="text-muted">
        Enter the follow-up you agreed with the patient. These details are yours: nothing here is
        generated. They are checked against the transcript before you can approve.
      </p>
      <div className="editor__grid">
        <label className="field">
          Follow-up type
          <input required maxLength={80} value={values.follow_up_type} onChange={set("follow_up_type")} />
        </label>
        <label className="field">
          Requested interval
          <input
            required
            type="number"
            min={1}
            value={values.requested_interval_value}
            onChange={set("requested_interval_value")}
          />
        </label>
        <label className="field">
          Interval unit
          <select value={values.requested_interval_unit} onChange={set("requested_interval_unit")}>
            <option value="days">Days</option>
            <option value="weeks">Weeks</option>
            <option value="months">Months</option>
            <option value="years">Years</option>
          </select>
        </label>
        <label className="field">
          Patient response
          <select required value={values.patient_response} onChange={set("patient_response")}>
            <option value="">Select...</option>
            <option value="accepted">Accepted</option>
            <option value="declined">Declined</option>
            <option value="not_documented">Not documented</option>
          </select>
        </label>
      </div>
      <label className="field">
        Clinical reason
        <textarea required rows={2} maxLength={2000} value={values.clinical_reason} onChange={set("clinical_reason")} />
      </label>
      <label className="field">
        Supporting quote from the transcript (optional)
        <input value={values.quote} onChange={set("quote")} placeholder="review in 2 weeks if the cough persists" />
        <span className="field__hint">
          Copy the words exactly from one transcript line. It is cited as the evidence for this request.
        </span>
      </label>
      {error && <p className="field__error" role="alert">{error}</p>}
      <div className="actions">
        <button type="submit" className="button button--primary" disabled={busy}>
          <Send size={16} aria-hidden="true" />
          {submitLabel}
        </button>
        {onCancel && (
          <button type="button" className="button" disabled={busy} onClick={onCancel}>
            <X size={16} aria-hidden="true" />
            Cancel
          </button>
        )}
      </div>
    </form>
  );
}
