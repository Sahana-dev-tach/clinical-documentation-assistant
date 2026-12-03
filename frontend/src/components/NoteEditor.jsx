import { Pencil, Plus, Send, Trash2, X } from "lucide-react";
import { useState } from "react";

import { NOTE_SECTION_LABELS } from "../utils/workflowText.js";
import { Citations } from "./NoteContent.jsx";

// Edit the structured draft (the backend's NoteDraft JSON). Submitting sends it back to
// the workflow, which validates it again before it can be approved.
//
// A statement the doctor changes or adds is marked "clinician_authored": the doctor is
// now its author. Evidence citations are read-only here: an edited statement keeps its
// original citations (so the backend checks the new wording against the same quote),
// and a new statement has none. The editor never creates or changes a citation.

const STATUS_OPTIONS = [
  ["documented", "Documented"],
  ["uncertain", "Uncertain"],
  ["not_documented", "Not documented"],
];

export default function NoteEditor({ draft, busy, onSubmit, onCancel }) {
  const [sections, setSections] = useState(() => structuredClone(draft));

  function updateSection(name, changes) {
    setSections((current) => ({ ...current, [name]: { ...current[name], ...changes } }));
  }

  function updateStatement(name, index, changes) {
    const statements = sections[name].statements.map((statement, i) =>
      i === index ? { ...statement, ...changes, provenance: "clinician_authored" } : statement,
    );
    updateSection(name, { statements });
  }

  function removeStatement(name, index) {
    updateSection(name, { statements: sections[name].statements.filter((_, i) => i !== index) });
  }

  function addStatement(name) {
    const added = { kind: "text", provenance: "clinician_authored", text: "", evidence: [] };
    updateSection(name, { statements: [...(sections[name].statements ?? []), added] });
  }

  function submit(event) {
    event.preventDefault();
    onSubmit(sections);
  }

  return (
    <form className="card editor" onSubmit={submit} aria-label="Edit draft note">
      <div className="card__header card__header--plain">
        <h3 className="card__title">
          <Pencil size={18} aria-hidden="true" /> Edit draft
        </h3>
      </div>
      <p className="hint">
        Your edits are checked again by the backend before you can approve. A section marked
        &quot;Not documented&quot; must have no statements; other sections need at least one.
        Citations cannot be edited: if your wording no longer matches its cited source, the
        safety checks will flag it.
      </p>
      {Object.entries(NOTE_SECTION_LABELS).map(([name, label]) => {
        const section = sections[name];
        const statements = section.statements ?? [];
        return (
          <fieldset key={name} className="editor__section">
            <legend>{label}</legend>
            <label className="field field--inline">
              Section status
              <select
                value={section.status}
                onChange={(event) => updateSection(name, { status: event.target.value })}
              >
                {STATUS_OPTIONS.map(([value, text]) => (
                  <option key={value} value={value}>
                    {text}
                  </option>
                ))}
              </select>
            </label>
            {statements.map((statement, index) => (
              <div key={index} className="editor__statement">
                <StatementFields
                  statement={statement}
                  onChange={(changes) => updateStatement(name, index, changes)}
                />
                {statement.evidence?.length ? (
                  <Citations evidence={statement.evidence} />
                ) : (
                  <p className="citations__none">
                    No citation{statement.provenance === "clinician_authored" ? " (clinician-authored)" : ""}
                  </p>
                )}
                <button type="button" className="button button--small button--ghost" onClick={() => removeStatement(name, index)}>
                  <Trash2 size={15} aria-hidden="true" />
                  Remove
                </button>
              </div>
            ))}
            <button type="button" className="button button--small" onClick={() => addStatement(name)}>
              <Plus size={15} aria-hidden="true" />
              Add statement
            </button>
          </fieldset>
        );
      })}
      <div className="actions">
        <button type="submit" className="button button--primary" disabled={busy}>
          <Send size={16} aria-hidden="true" />
          Submit edits for validation
        </button>
        <button type="button" className="button" disabled={busy} onClick={onCancel}>
          <X size={16} aria-hidden="true" />
          Cancel
        </button>
      </div>
    </form>
  );
}

// Empty optional fields are sent as null, never as an invented value.
const optional = (value) => (value.trim() === "" ? null : value);

function StatementFields({ statement, onChange }) {
  if (statement.kind === "medication") {
    return (
      <div className="editor__grid">
        {["name", "dose", "route", "frequency", "duration"].map((field) => (
          <label key={field} className="field">
            {field[0].toUpperCase() + field.slice(1)}
            <input
              value={statement[field] ?? ""}
              onChange={(event) =>
                onChange({ [field]: field === "name" ? event.target.value : optional(event.target.value) })
              }
            />
          </label>
        ))}
      </div>
    );
  }
  if (statement.kind === "diagnosis") {
    return (
      <div className="editor__grid">
        <label className="field">
          Diagnosis
          <input value={statement.term} onChange={(event) => onChange({ term: event.target.value })} />
        </label>
        <label className="field">
          Certainty
          <select value={statement.certainty} onChange={(event) => onChange({ certainty: event.target.value })}>
            <option value="confirmed">Confirmed</option>
            <option value="suspected">Suspected</option>
            <option value="differential">Differential</option>
          </select>
        </label>
      </div>
    );
  }
  if (statement.kind === "absence") {
    return <p className="editor__absence">Recorded absence of {statement.category} (structured statement)</p>;
  }
  // "text" and "finding" statements both have free text.
  return (
    <label className="field">
      {statement.kind === "finding" ? "Examination finding" : "Statement"}
      <textarea rows={2} value={statement.text} onChange={(event) => onChange({ text: event.target.value })} />
    </label>
  );
}
