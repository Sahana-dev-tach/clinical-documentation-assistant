import { CircleX, Pencil, Pill, Quote, ShieldAlert, Stethoscope } from "lucide-react";
import { useState } from "react";

import { Medications } from "./PatientRecord.jsx";
import { FindingsList } from "./ReviewPanel.jsx";
import { StatusBadge } from "./ui.jsx";

// Separate review of the medication changes the backend extracted from the consultation.
//
// Everything here is checked by the backend: an edit or a rejection is sent back as an
// "edit" decision and validated again; approval needs every item confirmed and every
// finding that needs review acknowledged. This is documentation only: approving never
// issues, signs, or sends a prescription.

export const ACTIONS = {
  new: { label: "New prescription", tone: "accent", confirm: "I confirm this new prescription." },
  change: { label: "Dose or frequency change", tone: "info", confirm: "I confirm this change." },
  discontinue: { label: "Discontinued", tone: "warning", confirm: "I confirm this medication is stopped." },
  existing: { label: "Existing (still taking)", tone: "neutral", confirm: "I confirm the patient still takes this." },
};

const DETAIL_FIELDS = [
  ["strength", "Strength"], ["dose", "Dose"], ["route", "Route"], ["frequency", "Frequency"],
  ["duration", "Duration"], ["start_date", "Start date"], ["end_date", "End date"],
];

// Findings for one item have paths like "medication_changes[2].dose".
export function itemFindings(report, index) {
  const prefix = `medication_changes[${index}]`;
  return (report?.findings ?? []).filter((f) => f.field_path === prefix || f.field_path.startsWith(`${prefix}.`));
}

export function batchFindings(report) {
  return (report?.findings ?? []).filter((f) => !/^medication_changes\[\d+\]/.test(f.field_path));
}

export function medicationsReady(changes, report, confirmed, acknowledged) {
  const reviewIds = (report?.findings ?? []).filter((f) => f.severity === "needs_review").map((f) => f.id);
  return (
    report?.decision !== "block" &&
    changes.every((_, index) => confirmed.includes(index)) &&
    reviewIds.every((id) => acknowledged.includes(id))
  );
}

function ItemEditor({ change, index, busy, onSave, onCancel }) {
  const [values, setValues] = useState(() =>
    Object.fromEntries([["name", change.name], ...DETAIL_FIELDS.map(([key]) => [key, change[key] ?? ""])]),
  );
  const set = (key) => (event) => setValues((current) => ({ ...current, [key]: event.target.value }));

  function submit(event) {
    event.preventDefault();
    const edited = { ...change, provenance: "clinician_authored" };
    for (const [key, value] of Object.entries(values)) edited[key] = value.trim() === "" ? null : value.trim();
    onSave(edited);
  }

  return (
    <form className="med-editor" onSubmit={submit} aria-label={`Edit ${change.name}`}>
      <label className="field">
        Medication name
        <input id={`med-${index}-name`} value={values.name} onChange={set("name")} required />
      </label>
      <div className="med-editor__grid">
        {DETAIL_FIELDS.map(([key, label]) => (
          <label key={key} className="field">
            {label}
            <input
              id={`med-${index}-${key}`}
              type={key.endsWith("_date") ? "date" : "text"}
              value={values[key]}
              onChange={set(key)}
              placeholder="Not stated"
            />
          </label>
        ))}
      </div>
      <p className="hint">Leave a field empty if it was not stated. Your edit is checked again before approval.</p>
      <div className="actions">
        <button type="submit" className="button button--primary" disabled={busy}>
          Save and re-check
        </button>
        <button type="button" className="button" disabled={busy} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function Conflicts({ conflicts }) {
  if (conflicts.length === 0) return null;
  return (
    <div className="med-conflict" role="alert">
      <ShieldAlert size={18} aria-hidden="true" />
      <div>
        {conflicts.map((conflict, index) => (
          <p key={index}>
            <strong>Possible allergy conflict:</strong> the record lists{" "}
            <strong>{conflict.allergy_substance}</strong>
            {conflict.match === "same_class" && ` (same drug class: ${conflict.drug_class})`}. Recorded reaction:{" "}
            {conflict.reaction ?? "not recorded"}
            {conflict.severity ? ` · severity ${conflict.severity}` : ""}.
          </p>
        ))}
        <p className="med-conflict__note">
          Shown exactly as recorded. The recorded reaction alone does not show whether this is an immune-mediated
          allergy. Review it before confirming; the allergy record is never changed here.
        </p>
      </div>
    </div>
  );
}

function MedicationItem({ change, index, report, conflicts, confirmed, acknowledged, busy, onToggleConfirm, onToggleAck, onSave, onReject }) {
  const [editing, setEditing] = useState(false);
  const [rejecting, setRejecting] = useState(false);
  const action = ACTIONS[change.action] ?? { label: change.action, tone: "neutral", confirm: "I confirm this item." };
  const findings = itemFindings(report, index);
  const blocked = findings.some((f) => f.severity === "block");

  return (
    <li className={`med-item${blocked ? " med-item--blocked" : ""}`} aria-label={`${action.label}: ${change.name}`}>
      <div className="med-item__header">
        <div className="med-item__title">
          <StatusBadge tone={action.tone}>{action.label}</StatusBadge>
          <strong>{change.name}</strong>
          {change.provenance === "clinician_authored" && <span className="text-muted">edited by you</span>}
        </div>
        {!editing && (
          <div className="actions">
            <button type="button" className="button button--small" disabled={busy} onClick={() => setEditing(true)}>
              <Pencil size={14} aria-hidden="true" /> Edit
            </button>
            <button type="button" className="button button--small button--danger" disabled={busy} onClick={() => setRejecting(true)}>
              <CircleX size={14} aria-hidden="true" /> Reject
            </button>
          </div>
        )}
      </div>

      {rejecting && (
        <div className="med-reject" role="group" aria-label="Confirm rejection">
          <span>Remove this incorrectly extracted medication? Nothing about it will be saved.</span>
          <button type="button" className="button button--small button--danger" disabled={busy} onClick={() => onReject(index)}>
            Remove it
          </button>
          <button type="button" className="button button--small" onClick={() => setRejecting(false)}>
            Keep it
          </button>
        </div>
      )}

      {editing ? (
        <ItemEditor change={change} index={index} busy={busy} onCancel={() => setEditing(false)} onSave={(edited) => onSave(index, edited)} />
      ) : (
        <>
          <dl className="med-item__details">
            {DETAIL_FIELDS.map(([key, label]) => (
              <div key={key}>
                <dt>{label}</dt>
                <dd>{change[key] ?? <span className="text-subtle">Not stated</span>}</dd>
              </div>
            ))}
          </dl>
          {change.evidence?.map((item, i) => (
            <p key={i} className="med-item__quote">
              <Quote size={14} aria-hidden="true" /> {item.quote}
            </p>
          ))}
          <Conflicts conflicts={conflicts} />
          {findings.length > 0 && <FindingsList findings={findings} acknowledged={acknowledged} onToggle={onToggleAck} />}
          {blocked ? (
            <p className="review__blocked">Fix this item (Edit) or remove it (Reject) before approving.</p>
          ) : (
            <label className="check check--confirm">
              <input type="checkbox" checked={confirmed} onChange={() => onToggleConfirm(index)} />
              {action.confirm}
            </label>
          )}
        </>
      )}
    </li>
  );
}

export default function MedicationReview({ changes, report, conflicts = [], record, busy, confirmed, acknowledged, onToggleConfirm, onToggleAck, onEdit }) {
  const batch = batchFindings(report);

  function saveItem(index, edited) {
    onEdit(changes.map((change, i) => (i === index ? edited : change)));
  }

  function rejectItem(index) {
    onEdit(changes.filter((_, i) => i !== index));
  }

  return (
    <section className="card med-review" aria-label="Medication review">
      <div className="card__header card__header--plain">
        <h3 className="card__title">
          <Pill size={18} aria-hidden="true" /> Medication review
        </h3>
        {changes.length > 0 && (
          <StatusBadge tone={report?.decision === "block" ? "danger" : report?.decision === "needs_review" ? "warning" : "success"}>
            {changes.length} item{changes.length === 1 ? "" : "s"}
          </StatusBadge>
        )}
      </div>
      <p className="med-review__notice">
        <Stethoscope size={15} aria-hidden="true" /> Documentation only. Approving records these changes in the
        patient&apos;s medication list; it does not issue, sign, or send a prescription.
      </p>

      {record && (
        <div className="med-review__existing">
          <h4 className="section-title">Current medications in the record</h4>
          <Medications items={record.current_medications.items} />
        </div>
      )}

      {changes.length === 0 ? (
        <p className="text-muted">No medication was started, changed, or stopped in this consultation.</p>
      ) : (
        <>
          <h4 className="section-title">From this consultation</h4>
          {batch.length > 0 && <FindingsList findings={batch} acknowledged={acknowledged} onToggle={onToggleAck} />}
          <ul className="med-list">
            {changes.map((change, index) => (
              <MedicationItem
                key={`${index}-${change.name}`}
                change={change}
                index={index}
                report={report}
                conflicts={conflicts.filter((c) => c.change_index === index)}
                confirmed={confirmed.includes(index)}
                acknowledged={acknowledged}
                busy={busy}
                onToggleConfirm={onToggleConfirm}
                onToggleAck={onToggleAck}
                onSave={saveItem}
                onReject={rejectItem}
              />
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
