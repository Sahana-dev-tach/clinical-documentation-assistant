import { ArrowLeft, ArrowRight, CalendarClock, CalendarX2, Hourglass, RefreshCw, UserRound } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import PatientRecord from "../components/PatientRecord.jsx";
import { formatDate, formatDateOfBirth } from "../components/PatientSummary.jsx";
import {
  EmptyState,
  ErrorMessage,
  IconButton,
  LoadingState,
  PageHeader,
  PatientAvatar,
  StatusBadge,
} from "../components/ui.jsx";
import { ApiError, listPendingFollowUps } from "../services/api.js";
import { ConsultationStatus } from "./DashboardPage.jsx";

// Read-only view of requests waiting for the clinic team to schedule them. Nothing on
// this screen schedules, confirms, or changes a request.

export function formatTimeframe(value, unit) {
  if (!value || !unit) return "Not recorded";
  return `${value} ${value === 1 ? unit.replace(/s$/, "") : unit}`;
}

const fullName = (patient) => `${patient.given_name} ${patient.family_name}`;

function PendingBadge() {
  return (
    <StatusBadge tone="warning" icon={Hourglass}>
      Pending scheduling
    </StatusBadge>
  );
}

function FollowUpList({ items, selectedId, onSelect }) {
  return (
    <ul className="patient-list" aria-label="Pending follow-up requests">
      {items.map((item) => {
        const patient = item.consultation.patient;
        const selected = item.follow_up_request_id === selectedId;
        return (
          <li key={item.follow_up_request_id}>
            <button
              type="button"
              className={`follow-up-list__item${selected ? " follow-up-list__item--selected" : ""}`}
              aria-pressed={selected}
              onClick={() => onSelect(item.follow_up_request_id)}
            >
              <PatientAvatar patient={patient} />
              <span className="patient-list__text">
                <span className="patient-list__name">{fullName(patient)}</span>
                <span className="patient-list__meta">
                  {patient.reference_code} · {item.follow_up_type ?? "Follow-up"} in{" "}
                  {formatTimeframe(item.requested_interval_value, item.requested_interval_unit)}
                </span>
                <span className="follow-up-list__reason">{item.clinical_reason}</span>
              </span>
              <span className="follow-up-list__side">
                <PendingBadge />
                <span className="patient-list__meta">Requested {formatDate(item.created_at)}</span>
              </span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}

function FollowUpDetails({ item, onOpenConsultation }) {
  const { consultation } = item;
  const { patient } = consultation;
  return (
    <div className="stack">
      <section className="card" aria-label="Follow-up request details">
        <div className="card__header card__header--plain">
          <h2 className="card__title">
            <CalendarClock size={18} aria-hidden="true" /> Follow-up request
          </h2>
          <PendingBadge />
        </div>
        <dl className="info-grid">
          <div className="info-tile">
            <dt>Follow-up type</dt>
            <dd>{item.follow_up_type ?? "Not recorded"}</dd>
          </div>
          <div className="info-tile">
            <dt>Requested timeframe</dt>
            <dd>{formatTimeframe(item.requested_interval_value, item.requested_interval_unit)}</dd>
          </div>
          <div className="info-tile">
            <dt>Requested on</dt>
            <dd>{formatDate(item.created_at)}</dd>
          </div>
          <div className="info-tile">
            <dt>Patient response</dt>
            <dd>{item.patient_response ?? "Not recorded"}</dd>
          </div>
        </dl>
        <h3 className="section-title">Reason for follow-up</h3>
        <p>{item.clinical_reason}</p>
        <dl className="info-grid">
          <div className="info-tile">
            <dt>Follow-up request ID</dt>
            <dd className="mono-id">{item.follow_up_request_id}</dd>
          </div>
          <div className="info-tile">
            <dt>Consultation ID</dt>
            <dd className="mono-id">{consultation.consultation_id}</dd>
          </div>
        </dl>
        <p className="text-muted">
          This request is waiting for the clinic team to schedule it. It is not a confirmed
          appointment, and it cannot be scheduled or changed from this screen.
        </p>
      </section>

      <section className="card" aria-label="Patient and consultation">
        <div className="profile">
          <PatientAvatar patient={patient} size="lg" />
          <div>
            <p className="eyebrow">
              <UserRound size={13} aria-hidden="true" /> Patient
            </p>
            <h2 className="profile__name">{fullName(patient)}</h2>
            <p className="profile__reference">{patient.reference_code}</p>
          </div>
        </div>
        <dl className="info-grid">
          <div className="info-tile">
            <dt>Patient ID</dt>
            <dd className="mono-id">{patient.id}</dd>
          </div>
          <div className="info-tile">
            <dt>Date of birth</dt>
            <dd>{formatDateOfBirth(patient.date_of_birth)}</dd>
          </div>
          <div className="info-tile">
            <dt>Consultation</dt>
            <dd>
              {formatDate(consultation.started_at)} <ConsultationStatus status={consultation.status} />
            </dd>
          </div>
        </dl>
        <div className="status__actions">
          <IconButton size="small" variant="primary" onClick={() => onOpenConsultation(consultation)}>
            Open consultation workspace
            <ArrowRight size={15} aria-hidden="true" />
          </IconButton>
        </div>
      </section>

      {/* Read through the existing endpoint (MCP get_patient_record, access-checked and audited). */}
      <PatientRecord key={consultation.consultation_id} consultation={consultation} />
    </div>
  );
}

export default function PendingFollowUpsPage({ onBack, onOpenConsultation }) {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [selectedId, setSelectedId] = useState(null);

  const load = useCallback(() => {
    setLoading(true);
    setError(null);
    listPendingFollowUps()
      .then(setItems)
      .catch((err) => setError(err instanceof ApiError ? err.message : "Could not load follow-up requests."))
      .finally(() => setLoading(false));
  }, []);

  useEffect(load, [load]);

  const header = (
    <PageHeader
      icon={Hourglass}
      title="Pending follow-ups"
      description="Approved follow-up requests waiting for the clinic team to schedule them. View only."
      actions={
        <>
          <IconButton icon={ArrowLeft} onClick={onBack}>
            Back to dashboard
          </IconButton>
          {!loading && (
            <IconButton icon={RefreshCw} variant="ghost" onClick={load}>
              Refresh
            </IconButton>
          )}
        </>
      }
    />
  );

  if (loading) {
    return (
      <div className="stack">
        {header}
        <LoadingState title="Loading pending follow-ups..." />
      </div>
    );
  }
  if (error) {
    return (
      <div className="stack">
        {header}
        <ErrorMessage title="Pending follow-ups could not be loaded" onRetry={load}>
          <p>{error}</p>
        </ErrorMessage>
      </div>
    );
  }
  if (items.length === 0) {
    return (
      <div className="stack">
        {header}
        <section className="card">
          <EmptyState icon={CalendarX2} title="No follow-ups pending scheduling">
            Approved follow-up requests appear here until the clinic team schedules them.
            Create one from a consultation&apos;s Follow-up request screen.
          </EmptyState>
        </section>
      </div>
    );
  }

  const selected = items.find((item) => item.follow_up_request_id === selectedId);
  const patientCount = new Set(items.map((item) => item.consultation.patient.id)).size;

  return (
    <div className="stack stack--lg">
      {header}
      <div className="split">
        <section className="card card--flush" aria-label="Pending follow-ups">
          <div className="card__header">
            <h2 className="card__title">Pending scheduling</h2>
            <span className="card__hint">
              {items.length} request{items.length === 1 ? "" : "s"} · {patientCount} patient
              {patientCount === 1 ? "" : "s"}
            </span>
          </div>
          <FollowUpList items={items} selectedId={selectedId} onSelect={setSelectedId} />
        </section>

        {selected ? (
          <FollowUpDetails item={selected} onOpenConsultation={onOpenConsultation} />
        ) : (
          <section className="card">
            <EmptyState icon={CalendarClock} title="No request selected">
              Select a request to see its details, the patient, and the consultation.
            </EmptyState>
          </section>
        )}
      </div>
    </div>
  );
}
