# Database Schema

The SQLAlchemy 2.0 models in `backend/app/models/` define the PostgreSQL schema.
Alembic revisions in `database/migrations/versions/` are the authoritative mechanism
for applying schema changes. The ten initial tables are users, patients,
medical_conditions, medications, allergies, consultations, clinical_notes, approvals,
follow_up_requests, and audit_events.

An empty allergy collection is not evidence of no known allergies. Allergy status is
recorded explicitly as unknown, not documented, no known allergies, or known allergy.
Each clinical note version is a separate row. An approved follow-up request is not an
appointment record.
