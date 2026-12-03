"""Model metadata and relationship tests that do not require a database."""

import pytest

from app.database.base import Base
from app.database.connection import (
    DatabaseConfigurationError,
    create_database_engine,
)
from app.models import AllergyStatus, ApprovalDecision, FollowUpStatus


def test_metadata_contains_all_required_tables() -> None:
    assert set(Base.metadata.tables) == {
        "users",
        "patients",
        "medical_conditions",
        "medications",
        "allergies",
        "consultations",
        "clinical_notes",
        "approvals",
        "follow_up_requests",
        "audit_events",
        "user_sessions",
    }


def test_foreign_keys_link_records_to_their_owners() -> None:
    consultations = Base.metadata.tables["consultations"]
    notes = Base.metadata.tables["clinical_notes"]
    approvals = Base.metadata.tables["approvals"]
    follow_ups = Base.metadata.tables["follow_up_requests"]

    assert {foreign_key.target_fullname for foreign_key in consultations.foreign_keys} == {
        "patients.id",
        "users.id",
    }
    assert {foreign_key.target_fullname for foreign_key in notes.foreign_keys} == {
        "consultations.id",
        "users.id",
    }
    assert {foreign_key.target_fullname for foreign_key in approvals.foreign_keys} == {
        "clinical_notes.id",
        "consultations.id",
        "follow_up_requests.id",
        "users.id",
    }
    assert {foreign_key.target_fullname for foreign_key in follow_ups.foreign_keys} == {
        "consultations.id",
        "users.id",
    }


def test_clinical_state_values_are_explicit() -> None:
    assert {status.value for status in AllergyStatus} == {
        "unknown",
        "not_documented",
        "no_known_allergies",
        "known_allergy",
    }
    assert {decision.value for decision in ApprovalDecision} == {
        "approved",
        "rejected",
    }
    assert {status.value for status in FollowUpStatus} == {
        "pending_approval",
        "approved",
        "pending_scheduling",
        "scheduled",
        "rejected",
        "cancelled",
    }


def test_database_engine_rejects_non_postgresql_urls() -> None:
    with pytest.raises(DatabaseConfigurationError, match="PostgreSQL"):
        create_database_engine("sqlite:///:memory:")
