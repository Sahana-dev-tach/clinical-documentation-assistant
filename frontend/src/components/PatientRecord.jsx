import { Activity, CircleHelp, History, Pill, RefreshCw, ShieldCheck, TriangleAlert } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { ApiError, getPatientRecord } from "../services/api.js";
import StatusMessage from "./StatusMessage.jsx";
import { IconButton, LoadingState, StatusBadge } from "./ui.jsx";

// The patient's recorded allergies, current medications, and medical history, exactly as
// the backend returns them (via the audited MCP get_patient_record tool). Confirmed,
// recorded-absent, unknown, and missing information are shown differently; nothing is
// filled in.

const ALLERGY_SUMMARY = {
  no_known_allergies: ["No known allergies (recorded)", "success", "Recorded absence"],
  unknown: ["Allergy status recorded as unknown", "warning", "Unknown"],
  not_documented: ["Allergy status recorded as not documented", "warning", "Not documented"],
};

const notRecorded = <span className="text-subtle">not recorded</span>;

function Missing({ children }) {
  return (
    <p className="record__empty">
      <CircleHelp size={15} aria-hidden="true" />
      {children}
    </p>
  );
}

function Allergies({ items }) {
  if (items.length === 0) return <Missing>No allergy information recorded. Status is unknown.</Missing>;
  const known = items.filter((item) => item.status === "known_allergy");
  const summaries = items.filter((item) => item.status !== "known_allergy");
  return (
    <>
      {known.length > 0 && summaries.some((item) => item.status === "no_known_allergies") && (
        <p className="record__conflict">
          <TriangleAlert size={15} aria-hidden="true" />
          Conflicting entries: the record lists known allergies and &quot;no known allergies&quot;.
        </p>
      )}
      <ul className="record__list">
        {known.map((item, index) => (
          <li key={`known-${index}`}>
            <div className="record__line">
              <strong>{item.substance}</strong>
              <StatusBadge tone="danger">Confirmed allergy</StatusBadge>
            </div>
            <span className="record__meta">
              Reaction: {item.reaction ?? notRecorded} · Severity: {item.severity ?? notRecorded}
            </span>
          </li>
        ))}
        {summaries.map((item, index) => {
          const [text, tone, badge] = ALLERGY_SUMMARY[item.status] ?? [item.status, "neutral", item.status];
          return (
            <li key={`summary-${index}`}>
              <div className="record__line">
                <span>{text}</span>
                <StatusBadge tone={tone}>{badge}</StatusBadge>
              </div>
            </li>
          );
        })}
      </ul>
    </>
  );
}

export function medicationDetails(item) {
  return [item.strength, item.dose, item.route, item.frequency, item.duration].filter(Boolean);
}

export function Medications({ items }) {
  if (items.length === 0) return <Missing>No current medications recorded.</Missing>;
  return (
    <ul className="record__list">
      {items.map((item, index) => {
        const details = medicationDetails(item);
        return (
          <li key={index}>
            <div className="record__line">
              <strong>{item.name}</strong>
              {item.status !== "current" && <StatusBadge tone="warning">status: {item.status}</StatusBadge>}
            </div>
            <span className="record__meta">
              {details.length ? details.join(" · ") : <>Dose, route, and frequency {notRecorded}</>}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

// Changed and discontinued medications stay in the record as history; nothing is deleted.
function MedicationHistory({ items }) {
  if (items.length === 0) return <Missing>No earlier medications recorded.</Missing>;
  return (
    <ul className="record__list">
      {items.map((item) => (
        <li key={item.id}>
          <div className="record__line">
            <strong>{item.name}</strong>
            <StatusBadge tone="neutral">{item.ended_in_consultation_id ? "Changed or stopped" : "Historical"}</StatusBadge>
          </div>
          <span className="record__meta">
            {medicationDetails(item).join(" · ") || "Details not recorded"}
            {item.ended_on && ` · ended ${item.ended_on}`}
          </span>
        </li>
      ))}
    </ul>
  );
}

const CONDITION_TONE = { active: "info", resolved: "neutral", unknown: "warning" };

function Conditions({ items }) {
  if (items.length === 0) return <Missing>No medical history recorded.</Missing>;
  return (
    <ul className="record__list">
      {items.map((item, index) => (
        <li key={index}>
          <div className="record__line">
            <strong>{item.name}</strong>
            <StatusBadge tone={CONDITION_TONE[item.status] ?? "neutral"}>{item.status}</StatusBadge>
          </div>
        </li>
      ))}
    </ul>
  );
}

function RecordBlock({ icon: Icon, title, children }) {
  return (
    <div className="record__block">
      <h4 className="record__heading">
        <Icon size={16} aria-hidden="true" />
        {title}
      </h4>
      {children}
    </div>
  );
}

// onLoaded (optional) receives the record, so a page can reuse it without a second read.
export default function PatientRecord({ consultation, compact = false, onLoaded }) {
  const [record, setRecord] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);
  const consultationId = consultation.consultation_id;
  const patientId = consultation.patient.id;

  const load = useCallback(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    getPatientRecord(consultationId, patientId)
      .then((result) => {
        if (cancelled) return;
        setRecord(result);
        onLoaded?.(result);
      })
      .catch((err) => !cancelled && setError(err instanceof ApiError ? err.message : "Could not load the record."))
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
    // onLoaded is intentionally not a dependency: a new callback must not trigger a re-read.
  }, [consultationId, patientId]);

  useEffect(load, [load]);

  return (
    <section className={`card record${compact ? " record--compact" : ""}`} aria-label="Patient record">
      <div className="card__header card__header--plain">
        <h3 className="card__title">
          <Activity size={17} aria-hidden="true" /> Clinical record
        </h3>
      </div>
      {loading && <LoadingState title="Loading record..." />}
      {error && (
        <StatusMessage tone="error" title="Record not available">
          {error}
          <div className="status__actions">
            <IconButton icon={RefreshCw} size="small" onClick={load}>
              Retry
            </IconButton>
          </div>
        </StatusMessage>
      )}
      {record && !loading && (
        <div className="record__sections">
          <RecordBlock icon={ShieldCheck} title="Allergies">
            <Allergies items={record.allergies.items} />
          </RecordBlock>
          <RecordBlock icon={Pill} title="Current medications">
            <Medications items={record.current_medications.items} />
          </RecordBlock>
          <RecordBlock icon={Activity} title="Medical history">
            <Conditions items={record.medical_conditions.items} />
          </RecordBlock>
          {record.medication_history && (
            <RecordBlock icon={History} title="Medication history">
              <MedicationHistory items={record.medication_history.items} />
            </RecordBlock>
          )}
        </div>
      )}
      <p className="record__source">From the patient record via the audited MCP read.</p>
    </section>
  );
}
