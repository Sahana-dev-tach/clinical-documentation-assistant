"""The synthetic patient seed: expected rows, repeat-safety, and record profiles.

Runs against the separate test database (skipped without TEST_DATABASE_URL); the
db_session fixture rolls everything back afterwards.
"""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Allergy, Consultation, MedicalCondition, Medication, Patient
from app.scripts.seed_synthetic_patients import PATIENT_COUNT, patient_plan, seed_synthetic_patients

PLANS = [patient_plan(n) for n in range(1, PATIENT_COUNT + 1)]


def _patient(session: Session, profile: str) -> Patient:
    reference = next(p["reference_code"] for p in PLANS if p["profile"] == profile)
    return session.scalar(select(Patient).where(Patient.reference_code == reference))


def _count(session: Session, model, patient: Patient) -> int:
    return session.scalar(select(func.count()).select_from(model).where(model.patient_id == patient.id))


def test_first_run_inserts_the_planned_rows_and_second_run_inserts_nothing(db_session: Session) -> None:
    first = seed_synthetic_patients(db_session)

    assert first["patients"] == PATIENT_COUNT
    assert first["consultations"] == sum(len(p["consultations"]) for p in PLANS)
    assert first["allergies"] == sum(len(p["allergies"]) for p in PLANS)
    assert first["medications"] == sum(len(p["medications"]) for p in PLANS)
    assert first["medical_conditions"] == sum(len(p["conditions"]) for p in PLANS)

    assert seed_synthetic_patients(db_session) == {}  # repeat-safe: nothing new


def test_records_are_clearly_synthetic(db_session: Session) -> None:
    seed_synthetic_patients(db_session)
    references = db_session.scalars(
        select(Patient.reference_code).where(Patient.reference_code.like("SYNTHETIC-PT-%"))
    ).all()

    assert len(references) == PATIENT_COUNT
    assert len({(p["given_name"], p["family_name"]) for p in PLANS}) == PATIENT_COUNT


def test_profiles_are_stored_as_designed(db_session: Session) -> None:
    seed_synthetic_patients(db_session)

    nka = _patient(db_session, "no_known_allergies")
    assert db_session.scalars(select(Allergy.status).where(Allergy.patient_id == nka.id)).all() == [
        "no_known_allergies"
    ]

    conflict = _patient(db_session, "conflicting_information")
    statuses = set(db_session.scalars(select(Allergy.status).where(Allergy.patient_id == conflict.id)))
    assert statuses == {"known_allergy", "no_known_allergies"}

    incomplete = _patient(db_session, "incomplete_record")
    assert incomplete.date_of_birth is None
    assert _count(db_session, Allergy, incomplete) == 0
    medication = db_session.scalar(select(Medication).where(Medication.patient_id == incomplete.id))
    assert (medication.dose, medication.route, medication.frequency) == (None, None, None)

    empty = _patient(db_session, "no_recorded_history")
    assert _count(db_session, MedicalCondition, empty) == 0
    assert _count(db_session, Medication, empty) == 0

    many = _patient(db_session, "multiple_medications")
    assert _count(db_session, Medication, many) == 5
    assert _count(db_session, Consultation, many) >= 1


def test_every_planned_visit_waits_for_its_note() -> None:
    # "completed" is reached only by signing the note, never by seeding.
    assert {status for plan in PLANS for _, status in plan["consultations"]} == {"in_progress"}


def test_rerun_corrects_consultation_statuses(db_session: Session) -> None:
    from app.models import ClinicalNote, User

    seed_synthetic_patients(db_session)
    patient = db_session.scalar(
        select(Patient).where(Patient.reference_code == PLANS[0]["reference_code"])
    )
    visit = db_session.scalar(select(Consultation).where(Consultation.patient_id == patient.id))
    other = db_session.scalar(
        select(Consultation).where(Consultation.patient_id != patient.id).limit(1)
    )
    # A signed note on an in-progress visit, and a visit whose status drifted.
    clinician = db_session.get(User, visit.clinician_id)
    db_session.add(ClinicalNote(consultation_id=visit.id, author_id=clinician.id, version=1,
                                content='{"assessment":"Synthetic."}'))
    other.status = "completed"  # completed without a signed note: not allowed
    db_session.flush()

    counts = seed_synthetic_patients(db_session)

    assert counts == {"consultation status corrections": 2}
    assert visit.status == "completed"  # signed note completes the visit
    assert other.status == "in_progress"  # no signed note, so not completed
    assert seed_synthetic_patients(db_session) == {}
