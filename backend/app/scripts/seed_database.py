"""Insert a small, repeat-safe set of clearly fictional development records."""

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.connection import get_session_factory
from app.models import (
    Allergy,
    AllergyStatus,
    Consultation,
    MedicalCondition,
    Medication,
    Patient,
    User,
)

CLINICIAN_EMAIL = "example.clinician@example.invalid"
PATIENT_REFERENCE = "SYNTHETIC-DEMO-001"
CONSULTATION_STARTED_AT = datetime(2025, 1, 15, 10, 0, tzinfo=timezone.utc)


def seed_database(session: Session) -> None:
    """Create the example records only when their stable identifiers are absent."""
    clinician = session.scalar(
        select(User).where(User.email == CLINICIAN_EMAIL)
    )
    if clinician is None:
        clinician = User(
            email=CLINICIAN_EMAIL,
            display_name="Example Clinician (Fictional)",
        )
        session.add(clinician)

    patient = session.scalar(
        select(Patient).where(Patient.reference_code == PATIENT_REFERENCE)
    )
    if patient is None:
        patient = Patient(
            reference_code=PATIENT_REFERENCE,
            given_name="Fictional",
            family_name="Example",
        )
        session.add(patient)

    session.flush()

    consultation = session.scalar(
        select(Consultation).where(
            Consultation.patient_id == patient.id,
            Consultation.clinician_id == clinician.id,
            Consultation.started_at == CONSULTATION_STARTED_AT,
        )
    )
    if consultation is None:
        consultation = Consultation(
            patient=patient,
            clinician=clinician,
            started_at=CONSULTATION_STARTED_AT,
            status="completed",
        )
        session.add(consultation)

    medication = session.scalar(
        select(Medication).where(
            Medication.patient_id == patient.id,
            Medication.name == "Example medication (fictional)",
        )
    )
    if medication is None:
        session.add(
            Medication(
                patient=patient,
                name="Example medication (fictional)",
                status="current",
            )
        )

    condition = session.scalar(
        select(MedicalCondition).where(
            MedicalCondition.patient_id == patient.id,
            MedicalCondition.name == "Example condition (fictional)",
        )
    )
    if condition is None:
        session.add(
            MedicalCondition(
                patient=patient,
                name="Example condition (fictional)",
                status="active",
            )
        )

    allergy = session.scalar(
        select(Allergy).where(
            Allergy.patient_id == patient.id,
            Allergy.status == AllergyStatus.KNOWN_ALLERGY.value,
            Allergy.substance == "Example substance (fictional)",
        )
    )
    if allergy is None:
        session.add(
            Allergy(
                patient=patient,
                status=AllergyStatus.KNOWN_ALLERGY.value,
                substance="Example substance (fictional)",
                reaction="Example reaction (fictional)",
            )
        )


def main() -> None:
    """Run the seed operation in one transaction."""
    with get_session_factory().begin() as session:
        seed_database(session)
    print("Fictional development records are present.")


if __name__ == "__main__":
    main()
