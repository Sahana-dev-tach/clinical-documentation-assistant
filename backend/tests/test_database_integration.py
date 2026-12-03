"""PostgreSQL connection, session, and CRUD tests using synthetic records."""

from datetime import datetime, timezone
from hashlib import sha256
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.database.connection import check_database_connection
from app.models import (
    Allergy,
    AllergyStatus,
    Approval,
    ApprovalDecision,
    AuditEvent,
    ClinicalNote,
    Consultation,
    FollowUpRequest,
    FollowUpStatus,
    MedicalCondition,
    Medication,
    Patient,
    User,
)


def test_database_connection(database_engine: Engine) -> None:
    check_database_connection(database_engine)


def test_session_factory_and_related_record_crud(db_session: Session) -> None:
    unique = uuid4().hex
    clinician = User(
        email=f"clinician-{unique}@example.invalid",
        display_name="Fictional Test Clinician",
    )
    patient = Patient(
        reference_code=f"SYNTHETIC-TEST-{unique}",
        given_name="Fictional",
        family_name="Test Patient",
    )
    db_session.add_all([clinician, patient])
    db_session.flush()

    condition = MedicalCondition(patient=patient, name="Synthetic example condition")
    medication = Medication(
        patient=patient,
        name="Synthetic example medication",
        status="current",
    )
    allergy = Allergy(
        patient=patient,
        status=AllergyStatus.KNOWN_ALLERGY.value,
        substance="Synthetic example substance",
        reaction="Synthetic example reaction",
    )
    consultation = Consultation(
        patient=patient,
        clinician=clinician,
        started_at=datetime.now(timezone.utc),
        status="completed",
    )
    db_session.add_all([condition, medication, allergy, consultation])
    db_session.flush()

    first_note = ClinicalNote(
        consultation=consultation,
        author=clinician,
        version=1,
        content="Synthetic version one.",
    )
    second_note = ClinicalNote(
        consultation=consultation,
        author=clinician,
        version=2,
        content="Synthetic version two.",
    )
    db_session.add_all([first_note, second_note])
    db_session.flush()

    approval = Approval(
        clinical_note=second_note,
        consultation=consultation,
        approved_content_hash=sha256(second_note.content.encode("utf-8")).hexdigest(),
        approved_version=second_note.version,
        approving_user=clinician,
        decision=ApprovalDecision.APPROVED.value,
        consumed_at=datetime.now(timezone.utc),
        comments="Synthetic test approval.",
    )
    follow_up = FollowUpRequest(
        consultation=consultation,
        requested_by=clinician,
        description="Synthetic follow-up request.",
        follow_up_type="routine review",
        requested_interval_value=2,
        requested_interval_unit="weeks",
        patient_response="accepted",
        status=FollowUpStatus.PENDING_SCHEDULING.value,
    )
    audit_event = AuditEvent(
        actor=clinician,
        action="synthetic_test_created",
        record_type="clinical_note",
        record_id=second_note.id,
        details={"source": "synthetic_test"},
    )
    db_session.add_all([approval, follow_up, audit_event])
    db_session.flush()

    saved_notes = db_session.scalars(
        select(ClinicalNote)
        .where(ClinicalNote.consultation_id == consultation.id)
        .order_by(ClinicalNote.version)
    ).all()

    assert [note.version for note in saved_notes] == [1, 2]
    assert saved_notes[1].approvals[0].approving_user.display_name == (
        "Fictional Test Clinician"
    )
    assert follow_up.scheduled_for is None
    assert patient.medical_conditions[0].name == "Synthetic example condition"
    assert patient.medications[0].name == "Synthetic example medication"
    assert patient.allergies[0].status == AllergyStatus.KNOWN_ALLERGY.value


def test_allergy_assessment_states_are_stored_explicitly(db_session: Session) -> None:
    patient_ids = []
    for status in AllergyStatus:
        patient = Patient(
            reference_code=f"SYNTHETIC-ALLERGY-{uuid4().hex}",
            given_name="Fictional",
            family_name="Allergy Test",
        )
        db_session.add(patient)
        db_session.flush()
        patient_ids.append(patient.id)
        db_session.add(
            Allergy(
                patient=patient,
                status=status.value,
                substance=(
                    "Synthetic example substance"
                    if status == AllergyStatus.KNOWN_ALLERGY
                    else None
                ),
            )
        )

    db_session.flush()
    stored_statuses = set(
        db_session.scalars(
            select(Allergy.status).where(Allergy.patient_id.in_(patient_ids))
        ).all()
    )
    assert stored_statuses == {status.value for status in AllergyStatus}
