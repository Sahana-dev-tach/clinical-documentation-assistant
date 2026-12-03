# 📜 Migration revisions

Each file here is one Alembic schema change, applied in order:

| Revision | Change |
|---|---|
| `4487dc5c74e7` | Initial clinical documentation tables |
| `67134bd2e031` | Bind approvals to the exact pending note content |
| `b0edfa96fefe` | Follow-up approval scope |
| `1228e47a905b` | Extended audit event context and outcomes |
| `c3a91f5e2b7d` | Medication changes and the `medication_changes` approval purpose |
| `d7e4b2a1c9f0` | "No follow-up needed" decision on consultations |
| `e5a8c3d2f1b4` | Clinician sign-in: password hash, role, active flag, sessions (**current head**) |

Apply them from `backend/` with `uv run alembic upgrade head`.
