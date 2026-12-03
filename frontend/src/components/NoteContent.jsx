import { Clock, FileText, Quote } from "lucide-react";

import { NOTE_SECTION_LABELS } from "../utils/workflowText.js";
import { StatusBadge } from "./ui.jsx";

const NOT_DOCUMENTED = "Not documented in this consultation.";
const UNCERTAIN_PREFIX = "[Uncertain] ";

// Evidence citations from the backend draft, read-only.
export function Citations({ evidence }) {
  if (!evidence?.length) return null;
  return (
    <ul className="citations">
      {evidence.map((item, index) => (
        <li key={index}>
          <Quote size={13} aria-hidden="true" className="citations__icon" />
          <span className="citations__source">{item.source_id}</span> “{item.quote}”
        </li>
      ))}
    </ul>
  );
}

// The note exactly as the backend rendered it: this is the content the doctor approves.
// Missing information stays visible as "Not documented"; uncertain sections are marked.
export default function NoteContent({ content, draft }) {
  return (
    <section className="card" aria-label="Draft clinical note">
      <div className="card__header card__header--plain">
        <h3 className="card__title">
          <FileText size={18} aria-hidden="true" /> Draft clinical note
        </h3>
        <StatusBadge tone="warning" icon={Clock}>
          AI draft · doctor review required
        </StatusBadge>
      </div>
      <dl className="note">
        {Object.entries(NOTE_SECTION_LABELS).map(([name, label]) => {
          const text = content?.[name] ?? "Not provided by the backend.";
          const missing = text === NOT_DOCUMENTED;
          const uncertain = text.startsWith(UNCERTAIN_PREFIX);
          const evidence = draft?.[name]?.statements?.flatMap((s) => s.evidence ?? []) ?? [];
          return (
            <div key={name} className={`note__section${missing ? " note__section--missing" : ""}`}>
              <dt>
                {label}
                {uncertain && <StatusBadge tone="warning">Uncertain</StatusBadge>}
              </dt>
              <dd>{text}</dd>
              {evidence.length > 0 && (
                <details className="note__sources">
                  <summary>Sources ({evidence.length})</summary>
                  <Citations evidence={evidence} />
                </details>
              )}
            </div>
          );
        })}
      </dl>
    </section>
  );
}
