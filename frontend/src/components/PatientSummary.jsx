import { CalendarDays, UserRound } from "lucide-react";

import { PatientAvatar, StatusBadge } from "./ui.jsx";

// Basic patient and consultation details, using only fields the backend returns.
export function formatDate(value) {
  if (!value) return "Not recorded";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

// Age in whole years from an ISO date of birth, or null when it is not recorded.
export function ageFrom(dateOfBirth, today = new Date()) {
  if (!dateOfBirth) return null;
  const born = new Date(dateOfBirth);
  if (Number.isNaN(born.getTime())) return null;
  const age = today.getFullYear() - born.getFullYear();
  const beforeBirthday =
    today.getMonth() < born.getMonth() ||
    (today.getMonth() === born.getMonth() && today.getDate() < born.getDate());
  return beforeBirthday ? age - 1 : age;
}

export function formatDateOfBirth(dateOfBirth) {
  const age = ageFrom(dateOfBirth);
  return age === null ? "Not recorded" : `${formatDate(dateOfBirth)} (age ${age})`;
}

const CONSULTATION_TONE = { completed: "success", in_progress: "info", scheduled: "neutral", cancelled: "danger" };

// The patient header used on the consultation and follow-up screens.
export default function PatientSummary({ consultation }) {
  const { patient } = consultation;
  return (
    <section className="card patient-header" aria-label="Patient details">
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
          <dt>
            <CalendarDays size={13} aria-hidden="true" /> Consultation
          </dt>
          <dd>{formatDate(consultation.started_at)}</dd>
        </div>
        <div className="info-tile">
          <dt>Consultation status</dt>
          <dd>
            <StatusBadge tone={CONSULTATION_TONE[consultation.status] ?? "neutral"}>
              {consultation.status.replace("_", " ")}
            </StatusBadge>
          </dd>
        </div>
      </dl>
    </section>
  );
}
