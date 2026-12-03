"""Insert 50 clearly fictional patients with varied clinical records (repeat-safe).

    uv run python -m app.scripts.seed_synthetic_patients

Every patient is synthetic: invented names (surnames such as "Testwood" or "Mockford"),
reference codes SYNTHETIC-PT-001 ... SYNTHETIC-PT-050, and no NHS numbers. All patients
are assigned to the existing fictional development clinician, so they appear on that
clinician's dashboard.

Each patient follows one of eight record profiles (see PROFILES), covering confirmed,
absent, unknown, and conflicting allergy information; multiple medications; existing,
missing, incomplete, and ambiguous history.

Repeat-safe: a row is inserted only when an identical row (same stable keys) is not
already present, so running the script again inserts nothing new. Nothing is deleted.

Consultation status follows the note: a visit is "completed" only once its note is
signed (the MCP server completes it when the note is saved). Every synthetic visit is
seeded "in_progress", and each run corrects existing rows: a visit with a signed note
becomes "completed", any other one "in_progress". Cancelled visits are never changed.
"""

from collections import Counter
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.connection import get_session_factory
from app.models import (
    Allergy,
    ClinicalNote,
    Consultation,
    MedicalCondition,
    Medication,
    Patient,
    User,
)
from app.scripts.seed_database import CLINICIAN_EMAIL

PATIENT_COUNT = 50
FIRST_CONSULTATION = datetime(2026, 1, 5, 9, 0, tzinfo=timezone.utc)

GIVEN_NAMES = [
    "Alder", "Briar", "Cedar", "Dale", "Ember", "Fern", "Glen", "Hazel", "Iris", "Jasper",
    "Kestrel", "Linden", "Moss", "Nova", "Onyx", "Pebble", "Quill", "Rowan", "Sage", "Tansy",
    "Umber", "Vale", "Wren", "Yarrow", "Zephyr",
]
FAMILY_NAMES = ["Testwood", "Mockford", "Sampleton", "Demoley", "Fictionby"]

# Record profiles. Values are written exactly as given; None means "not recorded".
PROFILES = {
    "confirmed_allergies": {
        "allergies": [
            {"status": "known_allergy", "substance": "Penicillin", "reaction": "Rash",
             "severity": "moderate"},
            {"status": "known_allergy", "substance": "Latex", "reaction": "Contact dermatitis",
             "severity": "mild"},
        ],
        "medications": [
            {"name": "Cetirizine", "dose": "10 mg", "route": "oral", "frequency": "once daily",
             "status": "current"},
        ],
        "conditions": [{"name": "Allergic rhinitis", "status": "active"}],
    },
    "no_known_allergies": {
        "allergies": [{"status": "no_known_allergies"}],
        "medications": [
            {"name": "Paracetamol", "dose": "500 mg", "route": "oral",
             "frequency": "as required", "status": "current"},
        ],
        "conditions": [],
    },
    "unknown_allergy_status": {
        "allergies": [{"status": "unknown"}],
        "medications": [],
        "conditions": [{"name": "Migraine", "status": "active"}],
    },
    "multiple_medications": {
        "allergies": [{"status": "no_known_allergies"}],
        "medications": [
            {"name": "Metformin", "dose": "500 mg", "route": "oral", "frequency": "twice daily",
             "status": "current"},
            {"name": "Ramipril", "dose": "5 mg", "route": "oral", "frequency": "once daily",
             "status": "current"},
            {"name": "Atorvastatin", "dose": "20 mg", "route": "oral", "frequency": "at night",
             "status": "current"},
            {"name": "Amlodipine", "dose": "5 mg", "route": "oral", "frequency": "once daily",
             "status": "current"},
            {"name": "Gliclazide", "dose": "40 mg", "route": "oral", "frequency": "once daily",
             "status": "historical"},
        ],
        "conditions": [
            {"name": "Type 2 diabetes mellitus", "status": "active"},
            {"name": "Hypertension", "status": "active"},
        ],
    },
    "existing_conditions": {
        "allergies": [{"status": "known_allergy", "substance": "Ibuprofen",
                       "reaction": "Wheeze", "severity": "severe"}],
        "medications": [
            {"name": "Salbutamol", "dose": "100 micrograms", "route": "inhaled",
             "frequency": "as required", "status": "current"},
            {"name": "Beclometasone", "dose": "200 micrograms", "route": "inhaled",
             "frequency": "twice daily", "status": "current"},
        ],
        "conditions": [
            {"name": "Asthma", "status": "active"},
            {"name": "Appendicitis", "status": "resolved"},
            {"name": "Eczema", "status": "active"},
        ],
    },
    "no_recorded_history": {
        "allergies": [{"status": "not_documented"}],
        "medications": [],
        "conditions": [],
    },
    "incomplete_record": {
        # No date of birth, no allergy row, medication without dose/route/frequency.
        "no_date_of_birth": True,
        "allergies": [],
        "medications": [{"name": "Omeprazole", "status": "current"}],
        "conditions": [{"name": "Reflux", "status": "unknown"}],
    },
    "conflicting_information": {
        # Known allergy and "no known allergies" both recorded; statuses unknown.
        "allergies": [
            {"status": "known_allergy", "substance": "Codeine", "reaction": "Nausea",
             "severity": None},
            {"status": "no_known_allergies"},
        ],
        "medications": [
            {"name": "Sertraline", "dose": "50 mg", "route": "oral", "frequency": "once daily",
             "status": "unknown"},
            {"name": "Sertraline", "dose": "100 mg", "route": "oral", "frequency": "once daily",
             "status": "current"},
        ],
        "conditions": [{"name": "Depression", "status": "unknown"}],
    },
}
PROFILE_ORDER = list(PROFILES)


def patient_plan(number: int) -> dict:
    """The fixed, deterministic details of synthetic patient ``number`` (1-based)."""
    profile_name = PROFILE_ORDER[(number - 1) % len(PROFILE_ORDER)]
    profile = PROFILES[profile_name]
    born = date(1940 + (number * 7) % 60, 1 + number % 12, 1 + (number * 3) % 28)
    started = FIRST_CONSULTATION + timedelta(days=number, hours=number % 8)
    # Every visit waits for its note; signing the note is what completes it.
    consultations = [(started, "in_progress")]
    if number % 5 == 0:
        consultations.append((started - timedelta(days=90), "in_progress"))  # earlier visit
    return {
        "reference_code": f"SYNTHETIC-PT-{number:03d}",
        "given_name": GIVEN_NAMES[(number - 1) % len(GIVEN_NAMES)],
        # Family names change every ten patients, so all 50 name pairs are distinct.
        "family_name": FAMILY_NAMES[(number - 1) // 10 % len(FAMILY_NAMES)],
        "date_of_birth": None if profile.get("no_date_of_birth") else born,
        "profile": profile_name,
        "consultations": consultations,
        **{key: profile[key] for key in ("allergies", "medications", "conditions")},
    }


def _add_if_missing(session: Session, counts: Counter, model, **values):
    """Return the row matching ``values``, inserting it only if it does not exist."""
    existing = session.scalar(select(model).filter_by(**values))
    if existing is not None:
        return existing
    row = model(**values)
    session.add(row)
    session.flush()
    counts[model.__tablename__] += 1
    return row


def _reconcile_status(session: Session, counts: Counter, consultation: Consultation,
                      planned: str) -> None:
    """Signed note → "completed"; otherwise the planned status. Never touches cancelled."""
    if consultation.status == "cancelled":
        return
    signed = session.scalar(
        select(ClinicalNote.id).where(ClinicalNote.consultation_id == consultation.id).limit(1)
    ) is not None
    wanted = "completed" if signed else planned
    if consultation.status != wanted:
        consultation.status = wanted
        session.flush()
        counts["consultation status corrections"] += 1


def seed_synthetic_patients(session: Session) -> Counter:
    """Insert any missing synthetic records and correct consultation statuses; return
    how many rows were inserted per table (plus status corrections)."""
    counts: Counter = Counter()
    clinician = session.scalar(select(User).where(User.email == CLINICIAN_EMAIL))
    if clinician is None:
        clinician = _add_if_missing(
            session, counts, User,
            email=CLINICIAN_EMAIL, display_name="Example Clinician (Fictional)",
        )

    for number in range(1, PATIENT_COUNT + 1):
        plan = patient_plan(number)
        patient = session.scalar(
            select(Patient).where(Patient.reference_code == plan["reference_code"])
        )
        if patient is None:
            patient = _add_if_missing(
                session, counts, Patient,
                reference_code=plan["reference_code"],
                given_name=plan["given_name"],
                family_name=plan["family_name"],
                date_of_birth=plan["date_of_birth"],
            )
        for started_at, status in plan["consultations"]:
            existing = session.scalar(select(Consultation).where(
                Consultation.patient_id == patient.id,
                Consultation.clinician_id == clinician.id,
                Consultation.started_at == started_at,
            ))
            if existing is None:
                _add_if_missing(session, counts, Consultation, patient_id=patient.id,
                                clinician_id=clinician.id, started_at=started_at, status=status)
            else:
                _reconcile_status(session, counts, existing, status)
        for allergy in plan["allergies"]:
            values = {"substance": None, "reaction": None, "severity": None, **allergy}
            _add_if_missing(session, counts, Allergy, patient_id=patient.id, **values)
        for medication in plan["medications"]:
            values = {"dose": None, "route": None, "frequency": None, **medication}
            _add_if_missing(session, counts, Medication, patient_id=patient.id, **values)
        for condition in plan["conditions"]:
            _add_if_missing(session, counts, MedicalCondition, patient_id=patient.id, **condition)
    return counts


def main() -> None:
    """Run the seed in one transaction and print what was inserted."""
    with get_session_factory().begin() as session:
        counts = seed_synthetic_patients(session)
    if not counts:
        print("All synthetic patient records are already present and consistent; nothing changed.")
        return
    print("Inserted or corrected synthetic records:")
    for table, count in sorted(counts.items()):
        print(f"  {table}: {count}")


if __name__ == "__main__":
    main()
