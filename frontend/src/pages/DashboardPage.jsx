import {
  ArrowRight,
  CalendarClock,
  CalendarX2,
  ClipboardList,
  FileCheck,
  FileClock,
  LayoutDashboard,
  Lock,
  RefreshCw,
  Search,
  UserRound,
  Users,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import PatientRecord from "../components/PatientRecord.jsx";
import { formatDate, formatDateOfBirth } from "../components/PatientSummary.jsx";
import {
  EmptyState,
  ErrorMessage,
  IconButton,
  LoadingState,
  MetricCard,
  PageHeader,
  PatientAvatar,
  StatusBadge,
} from "../components/ui.jsx";
import { ApiError, listConsultations } from "../services/api.js";

// The backend returns one row per consultation (newest first); the dashboard lists
// each patient once, with their consultations newest first.
function groupByPatient(rows) {
  const patients = new Map();
  for (const row of rows) {
    const entry = patients.get(row.patient.id) ?? { patient: row.patient, consultations: [] };
    entry.consultations.push(row);
    patients.set(row.patient.id, entry);
  }
  return [...patients.values()];
}

function matches(patient, search) {
  const text = `${patient.given_name} ${patient.family_name} ${patient.reference_code}`;
  return text.toLowerCase().includes(search.trim().toLowerCase());
}

const label = (value) => value.replaceAll("_", " ");

// One badge per consultation. A visit is "completed" only when its note is signed (the
// MCP server completes it on save), so the status also tells the note's state.
const STATUS_BADGES = {
  in_progress: { tone: "warning", icon: FileClock, text: "In progress · note pending" },
  completed: { tone: "success", icon: Lock, text: "Completed · note signed" },
  scheduled: { tone: "neutral", icon: null, text: "Scheduled" },
  cancelled: { tone: "danger", icon: null, text: "Cancelled" },
};

export function ConsultationStatus({ status }) {
  const badge = STATUS_BADGES[status] ?? { tone: "neutral", icon: null, text: label(status) };
  return (
    <StatusBadge tone={badge.tone} icon={badge.icon}>
      {badge.text}
    </StatusBadge>
  );
}

// Patient filters. Each one is a plain test on a consultation row; a patient matches
// when any of their consultations matches.
export const FILTERS = [
  { id: "all", label: "All", test: () => true },
  { id: "in_progress", label: "In progress", test: (row) => row.status === "in_progress" },
  { id: "completed", label: "Completed", test: (row) => row.status === "completed" },
  { id: "follow_up", label: "Follow-up pending", test: (row) => (row.pending_follow_up_count ?? 0) > 0 },
  { id: "follow_up_missing", label: "Follow-up missing", test: (row) => row.follow_up_missing === true },
];

function FilterBar({ rows, value, onChange }) {
  return (
    <div className="filters" role="group" aria-label="Filter patients by status">
      {FILTERS.map((filter) => (
        <button
          key={filter.id}
          type="button"
          className={`button button--small${filter.id === value ? " button--primary" : ""}`}
          aria-pressed={filter.id === value}
          onClick={() => onChange(filter.id)}
        >
          {`${filter.label} (${groupByPatient(rows.filter(filter.test)).length})`}
        </button>
      ))}
    </div>
  );
}

// Most recent activity first: a signed note or a new follow-up brings an older visit
// back to the top, not only the visit date.
export function mostRecent(rows, count) {
  const time = (row) => Date.parse(row.last_activity_at ?? row.started_at);
  return [...rows].sort((a, b) => time(b) - time(a)).slice(0, count);
}

function FollowUpBadge({ consultation }) {
  // The signed note has a follow-up plan, but no request and no "not needed" decision.
  if (consultation.follow_up_missing) {
    return (
      <StatusBadge tone="danger" icon={CalendarX2} title="Create the follow-up request or record that none is needed.">
        Follow-up missing
      </StatusBadge>
    );
  }
  if (!consultation.latest_follow_up_status) return null;
  return (
    <StatusBadge tone="info" icon={CalendarClock}>
      {`Follow-up: ${label(consultation.latest_follow_up_status)}`}
    </StatusBadge>
  );
}

function RecentConsultations({ rows, onOpen }) {
  return (
    <section className="card card--flush" aria-label="Recent consultations">
      <div className="card__header">
        <h2 className="card__title">Recent consultations</h2>
        <span className="card__hint">Latest {rows.length} by activity</span>
      </div>
      <ul className="row-list">
        {rows.map((row) => (
          <li key={row.consultation_id} className="row-list__item">
            <PatientAvatar patient={row.patient} />
            <div className="row-list__main">
              <p className="row-list__title">
                {row.patient.given_name} {row.patient.family_name}
              </p>
              <p className="row-list__meta">
                {row.patient.reference_code} · Visit {formatDate(row.started_at)}
                {row.last_activity_at && row.last_activity_at !== row.started_at
                  ? ` · Last activity ${formatDate(row.last_activity_at)}`
                  : ""}
              </p>
            </div>
            <div className="row-list__badges">
              <ConsultationStatus status={row.status} />
              <FollowUpBadge consultation={row} />
            </div>
            <IconButton
              size="small"
              variant="ghost"
              aria-label={`Open consultation for ${row.patient.given_name} ${row.patient.family_name}`}
              onClick={() => onOpen(row)}
            >
              Open
              <ArrowRight size={15} aria-hidden="true" />
            </IconButton>
          </li>
        ))}
      </ul>
    </section>
  );
}

function PatientDetails({ entry, onOpen }) {
  const { patient, consultations } = entry;
  return (
    <div className="stack">
      <section className="card" aria-label="Selected patient">
        <div className="profile">
          <PatientAvatar patient={patient} size="lg" />
          <div>
            <p className="eyebrow">
              <UserRound size={13} aria-hidden="true" /> Patient
            </p>
            <h2 className="profile__name">
              {patient.given_name} {patient.family_name}
            </h2>
            <p className="profile__reference">{patient.reference_code}</p>
          </div>
        </div>
        <dl className="info-grid">
          <div className="info-tile">
            <dt>Date of birth</dt>
            <dd>{formatDateOfBirth(patient.date_of_birth)}</dd>
          </div>
          <div className="info-tile">
            <dt>Consultations</dt>
            <dd>{consultations.length}</dd>
          </div>
          <div className="info-tile">
            <dt>Last consultation</dt>
            <dd>{formatDate(consultations[0].started_at)}</dd>
          </div>
        </dl>

        <h3 className="section-title">Consultations</h3>
        <ul className="row-list row-list--compact">
          {consultations.map((consultation) => (
            <li key={consultation.consultation_id} className="row-list__item">
              <div className="row-list__main">
                <p className="row-list__title">{formatDate(consultation.started_at)}</p>
                <div className="row-list__badges">
                  <ConsultationStatus status={consultation.status} />
                  <FollowUpBadge consultation={consultation} />
                </div>
              </div>
              <IconButton size="small" variant="primary" onClick={() => onOpen(consultation)}>
                Open workspace
                <ArrowRight size={15} aria-hidden="true" />
              </IconButton>
            </li>
          ))}
        </ul>
      </section>
      {/* The record is read for the most recent consultation, which the MCP server checks
          belongs to this clinician. */}
      <PatientRecord key={patient.id} consultation={consultations[0]} />
    </div>
  );
}

export default function DashboardPage({ onOpenConsultation, onOpenPendingFollowUps }) {
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [search, setSearch] = useState("");
  const [selectedId, setSelectedId] = useState(null);
  const [filter, setFilter] = useState("all");

  const load = useCallback(() => {
    setLoading(true);
    setError(null);
    listConsultations()
      .then(setRows)
      .catch((err) => setError(err instanceof ApiError ? err.message : "Could not load patients."))
      .finally(() => setLoading(false));
  }, []);

  useEffect(load, [load]);

  const header = (
    <PageHeader
      icon={LayoutDashboard}
      title="Doctor dashboard"
      description="Your patients and consultations. Open a consultation to draft, review, and approve documentation."
      actions={
        !loading && (
          <IconButton icon={RefreshCw} variant="ghost" onClick={load}>
            Refresh
          </IconButton>
        )
      }
    />
  );

  if (loading) {
    return (
      <div className="stack">
        {header}
        <LoadingState title="Loading your patients..." />
      </div>
    );
  }
  if (error) {
    return (
      <div className="stack">
        {header}
        <ErrorMessage title="Patients could not be loaded" onRetry={load}>
          <p>{error}</p>
        </ErrorMessage>
      </div>
    );
  }
  if (rows.length === 0) {
    return (
      <div className="stack">
        {header}
        <EmptyState icon={Users} title="No consultations assigned to you">
          Load the synthetic dataset: <code>uv run python -m app.scripts.seed_synthetic_patients</code>{" "}
          (see backend/README.md).
        </EmptyState>
      </div>
    );
  }

  // The status filter and the search narrow "My patients" only. The summary cards, the
  // recent list, and the selected patient's details always use every consultation.
  const allPatients = groupByPatient(rows);
  const filtered = rows.filter(FILTERS.find((f) => f.id === filter).test);
  const patients = groupByPatient(filtered).filter((entry) => matches(entry.patient, search));
  const selected = allPatients.find((entry) => entry.patient.id === selectedId);
  const signedNotes = rows.filter((row) => (row.saved_note_count ?? 0) > 0).length;
  // Every pending request counts (a consultation can have more than one), matching the
  // Pending follow-ups screen, which lists the same requests.
  const pendingFollowUps = rows.reduce((sum, row) => sum + (row.pending_follow_up_count ?? 0), 0);
  const missingFollowUps = rows.filter((row) => row.follow_up_missing).length;

  return (
    <div className="stack stack--lg">
      {header}

      <section className="metrics" aria-label="Summary">
        <MetricCard icon={Users} value={allPatients.length} label="Patients" tone="accent" />
        <MetricCard icon={ClipboardList} value={rows.length} label="Consultations" tone="info" />
        <MetricCard icon={FileCheck} value={signedNotes} label="Signed notes" tone="success" />
        <MetricCard
          icon={CalendarClock}
          value={pendingFollowUps}
          label="Follow-ups pending scheduling"
          tone="warning"
          onClick={onOpenPendingFollowUps}
          actionLabel="View pending follow-ups"
        />
        <MetricCard
          icon={CalendarX2}
          value={missingFollowUps}
          label="Follow-ups missing"
          tone="danger"
          onClick={() => setFilter("follow_up_missing")}
          actionLabel="Show patients with a missing follow-up"
        />
      </section>

      <RecentConsultations rows={mostRecent(rows, 5)} onOpen={onOpenConsultation} />

      <div className="split">
        <section className="card card--flush" aria-label="Patients">
          <div className="card__header">
            <h2 className="card__title">My patients</h2>
            <span className="card__hint">
              {patients.length === allPatients.length
                ? `${allPatients.length} patients`
                : `${patients.length} of ${allPatients.length} patients`}
            </span>
          </div>
          <div className="card__body stack">
            <FilterBar rows={rows} value={filter} onChange={setFilter} />
            <label className="field">
              Search by name or reference
              <span className="search">
                <Search size={16} aria-hidden="true" />
                <input
                  type="search"
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                  placeholder="e.g. Hazel or SYNTHETIC-PT-008"
                />
              </span>
            </label>
          </div>
          {patients.length === 0 ? (
            <EmptyState icon={Search} title="No matching patients">
              {search ? <>Nothing matches &quot;{search}&quot; with this filter.</> : "No patients match this filter."}
            </EmptyState>
          ) : (
            <ul className="patient-list">
              {patients.map(({ patient, consultations }) => (
                <li key={patient.id}>
                  <button
                    type="button"
                    className={`patient-list__item${patient.id === selectedId ? " patient-list__item--selected" : ""}`}
                    aria-pressed={patient.id === selectedId}
                    onClick={() => setSelectedId(patient.id)}
                  >
                    <PatientAvatar patient={patient} />
                    <span className="patient-list__text">
                      <span className="patient-list__name">
                        {patient.given_name} {patient.family_name}
                      </span>
                      <span className="patient-list__meta">
                        {patient.reference_code} · DOB {formatDateOfBirth(patient.date_of_birth)}
                      </span>
                      <span className="patient-list__meta">
                        Last consultation {formatDate(consultations[0].started_at)} · {consultations.length}{" "}
                        consultation{consultations.length === 1 ? "" : "s"}
                      </span>
                      <span className="row-list__badges">
                        <ConsultationStatus status={consultations[0].status} />
                        {consultations.some((c) => c.follow_up_missing) && (
                          <FollowUpBadge consultation={{ follow_up_missing: true }} />
                        )}
                      </span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>

        {selected ? (
          <PatientDetails entry={selected} onOpen={onOpenConsultation} />
        ) : (
          <section className="card">
            <EmptyState icon={UserRound} title="No patient selected">
              Select a patient to see their record and consultations.
            </EmptyState>
          </section>
        )}
      </div>
    </div>
  );
}
