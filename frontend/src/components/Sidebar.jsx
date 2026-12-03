import { CalendarClock, ClipboardCheck, FlaskConical, Hourglass, LayoutDashboard, Stethoscope } from "lucide-react";

import { PatientAvatar } from "./ui.jsx";

const PAGES = [
  { id: "dashboard", label: "Doctor dashboard", icon: LayoutDashboard, needsConsultation: false },
  { id: "pending-follow-ups", label: "Pending follow-ups", icon: Hourglass, needsConsultation: false },
  { id: "consultation", label: "Consultation workspace", icon: Stethoscope, needsConsultation: true },
  { id: "follow-up", label: "Follow-up request", icon: CalendarClock, needsConsultation: true },
];

export default function Sidebar({ currentPage, onNavigate, consultation }) {
  const patient = consultation?.patient;
  return (
    <nav className="sidebar" aria-label="Main navigation">
      <div className="sidebar__brand">
        <span className="sidebar__logo" aria-hidden="true">
          <ClipboardCheck size={20} />
        </span>
        <span className="sidebar__name">
          Clinical Documentation
          <span className="sidebar__name-sub">Assistant</span>
        </span>
      </div>

      <ul className="sidebar__list">
        {PAGES.map(({ id, label, icon: Icon, needsConsultation }) => (
          <li key={id}>
            <button
              type="button"
              className={`sidebar__link${currentPage === id ? " sidebar__link--active" : ""}`}
              aria-current={currentPage === id ? "page" : undefined}
              disabled={needsConsultation && !consultation}
              title={needsConsultation && !consultation ? "Select a consultation first" : undefined}
              onClick={() => onNavigate(id)}
            >
              <Icon size={18} aria-hidden="true" />
              {label}
            </button>
          </li>
        ))}
      </ul>

      <div className="sidebar__selection">
        <p className="sidebar__label">Selected patient</p>
        {patient ? (
          <div className="sidebar__patient">
            <PatientAvatar patient={patient} size="sm" />
            <div>
              <p className="sidebar__patient-name">
                {patient.given_name} {patient.family_name}
              </p>
              <p className="sidebar__muted">{patient.reference_code}</p>
            </div>
          </div>
        ) : (
          <p className="sidebar__muted">No consultation selected</p>
        )}
      </div>

      <div className="sidebar__footer">
        <p className="sidebar__dev">
          <FlaskConical size={14} aria-hidden="true" />
          Demo environment
        </p>
        <p className="sidebar__notice">Synthetic data only · Doctor review required</p>
      </div>
    </nav>
  );
}
