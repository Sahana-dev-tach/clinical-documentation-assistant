import { CircleCheck, CircleX, ClipboardCheck, Info, Pencil, TriangleAlert, UserCheck } from "lucide-react";
import { useState } from "react";

import { DECISION_HELP, DECISION_LABELS, fieldLabel, sortFindings } from "../utils/workflowText.js";
import { StatusBadge } from "./ui.jsx";

const SEVERITY = {
  block: { label: "Blocking", tone: "danger", icon: CircleX },
  needs_review: { label: "Needs review", tone: "warning", icon: TriangleAlert },
  info: { label: "Information", tone: "info", icon: Info },
};

// How the backend's overall decision is shown (the decision itself comes from the backend).
export const DECISION_STYLE = {
  pass: { tone: "success", icon: CircleCheck },
  needs_review: { tone: "warning", icon: TriangleAlert },
  block: { tone: "danger", icon: CircleX },
};

export function DecisionBadge({ decision }) {
  const style = DECISION_STYLE[decision] ?? { tone: "neutral" };
  return (
    <StatusBadge tone={style.tone} icon={style.icon}>
      {DECISION_LABELS[decision] ?? decision}
    </StatusBadge>
  );
}

// The backend's findings, most severe first. With onToggle, findings that need review
// get a checkbox.
export function FindingsList({ findings, acknowledged = [], onToggle }) {
  if (findings.length === 0) return <p className="text-muted">No findings.</p>;
  return (
    <ul className="findings">
      {sortFindings(findings).map((item) => {
        const severity = SEVERITY[item.severity] ?? { label: item.severity, tone: "neutral", icon: Info };
        const Icon = severity.icon;
        return (
          <li key={item.id} className={`finding finding--${item.severity}`}>
            <Icon className="finding__icon" size={18} aria-hidden="true" />
            <div className="finding__body">
              <p className="finding__message">{item.message}</p>
              <p className="finding__meta">
                <span className={`finding__severity finding__severity--${severity.tone}`}>{severity.label}</span>
                {" · "}
                {fieldLabel(item.field_path)}
              </p>
            </div>
            {onToggle && item.severity === "needs_review" && (
              <label className="check check--chip">
                <input
                  type="checkbox"
                  checked={acknowledged.includes(item.id)}
                  onChange={() => onToggle(item.id)}
                />
                I have checked this
              </label>
            )}
          </li>
        );
      })}
    </ul>
  );
}

// Shows the backend's guardrail report and collects the doctor's decision.
//
// The backend decides PASS / NEEDS_REVIEW / BLOCK and re-checks everything on
// approval. This panel only makes the doctor confirm review and tick each finding that
// needs review; it never approves on its own.
// medicationsReady / medicationsBlocked come from the separate medication review: the
// one approval also approves the medication changes, so it waits for that review too.
export default function ReviewPanel({
  report, busy, onApprove, onReject, onEdit, confirmText,
  medicationsReady = true, medicationsBlocked = false,
}) {
  const [confirmed, setConfirmed] = useState(false);
  const [acknowledged, setAcknowledged] = useState([]);

  const findings = report?.findings ?? [];
  const decision = report?.decision;
  const reviewIds = findings.filter((f) => f.severity === "needs_review").map((f) => f.id);
  const allAcknowledged = reviewIds.every((id) => acknowledged.includes(id));
  const blocked = decision === "block";
  const canApprove = confirmed && allAcknowledged && !blocked && medicationsReady && !medicationsBlocked && !busy;
  const tone = DECISION_STYLE[decision]?.tone ?? "neutral";

  function toggle(id) {
    setAcknowledged((ids) => (ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id]));
  }

  return (
    <section className={`card review review--${tone}`} aria-label="Safety review">
      <div className="card__header card__header--plain">
        <h3 className="card__title">
          <ClipboardCheck size={18} aria-hidden="true" /> Safety checks
        </h3>
        <DecisionBadge decision={decision} />
      </div>
      <p className={`review__help review__help--${tone}`}>{DECISION_HELP[decision]}</p>

      <FindingsList findings={findings} acknowledged={acknowledged} onToggle={toggle} />

      <div className="approval">
        <h4 className="approval__title">
          <UserCheck size={16} aria-hidden="true" /> Doctor approval
        </h4>
        {blocked ? (
          <p className="review__blocked">Blocked content cannot be approved.</p>
        ) : (
          <label className="check check--confirm">
            <input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} />
            {confirmText}
          </label>
        )}

        <div className="actions">
          {!blocked && (
            <button
              type="button"
              className="button button--primary"
              disabled={!canApprove}
              onClick={() => onApprove(acknowledged.filter((id) => reviewIds.includes(id)))}
            >
              <CircleCheck size={16} aria-hidden="true" />
              Approve and save
            </button>
          )}
          {onEdit && (
            <button type="button" className="button" disabled={busy} onClick={onEdit}>
              <Pencil size={16} aria-hidden="true" />
              Edit
            </button>
          )}
          <button type="button" className="button button--danger" disabled={busy} onClick={onReject}>
            <CircleX size={16} aria-hidden="true" />
            Reject
          </button>
        </div>
        {!blocked && !allAcknowledged && (
          <p className="hint">Tick every finding that needs review before approving.</p>
        )}
        {!blocked && medicationsBlocked && (
          <p className="hint">Fix or reject the blocked medication items before approving.</p>
        )}
        {!blocked && !medicationsBlocked && !medicationsReady && (
          <p className="hint">Confirm every medication item and tick its findings in the medication review.</p>
        )}
      </div>
    </section>
  );
}
