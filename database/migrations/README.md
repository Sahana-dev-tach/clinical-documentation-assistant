# Database Migrations

Alembic revision scripts live in `versions/`; the Alembic environment and connection
configuration are under `database/migrations/env.py` and `backend/alembic.ini`.
Generate revisions and apply them from `backend/` with the commands in
[backend/README.md](../../backend/README.md). Application startup does not create tables.
