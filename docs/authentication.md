# Clinician sign-in

Clinicians sign in with **email and password**. Accounts live in the existing `users`
table; there is **no public registration**: an administrator creates accounts and sets
passwords with a script.

## How it works

```
Login page ──POST /api/auth/login {email, password}──► FastAPI
                                                         1. Argon2id check of users.password_hash
                                                         2. users.role must be "clinician", users.is_active true
                                                         3. new row in user_sessions (only a SHA-256 of the token)
         ◄── Set-Cookie: clinical_session=<token>; HttpOnly; SameSite=Lax (+ Secure in production)
         ◄── { user, csrf_token }   (CSRF token kept in memory only)

Every later request: cookie sent automatically
                     + X-CSRF-Token header on POST/PUT/PATCH/DELETE
FastAPI (get_current_clinician): valid, unexpired session → role re-read from users → clinician
```

| Rule | How |
|---|---|
| No plain-text passwords | Argon2id hashes only (`argon2-cffi`); passwords are typed at a hidden prompt |
| No tokens in localStorage | Session token is in an **HttpOnly** cookie that JavaScript cannot read |
| CSRF protection | Per-session CSRF token, required in `X-CSRF-Token` on every state-changing request |
| Session expiry | 30 minutes idle, 8 hours maximum (`SESSION_IDLE_MINUTES`, `SESSION_MAX_HOURS`); log out ends the session |
| Roles are never trusted from the browser | `users.role` is read from the database on every request |
| Guessing passwords | 5 failed attempts per email → 15-minute wait; one generic error message |
| No registration | No register endpoint; accounts are created with `app.scripts.set_password` |
| Development identity | Used only for requests with no session cookie, and never when `APP_ENV=production` |
| Logs | Sign-in logs record only the user ID: no email, password or patient data |

| Part | File |
|---|---|
| Password hashing, sessions, CSRF, role check | `backend/app/core/auth.py` |
| `/api/auth/login`, `/api/auth/me`, `/api/auth/logout` | `backend/app/api/auth_routes.py` |
| Create accounts / set passwords | `backend/app/scripts/set_password.py` |
| Login page | `frontend/src/pages/LoginPage.jsx` |
| Cookie and CSRF handling | `frontend/src/services/api.js` |
| Database changes | `database/migrations/versions/e5a8c3d2f1b4_add_clinician_login_and_sessions.py` |

## Set up the demo accounts

From `backend/`:

```powershell
uv run alembic upgrade head

# The seeded clinician (owns the synthetic patients): give it a password and a name.
uv run python -m app.scripts.set_password --email example.clinician@example.invalid --name "Dr Example Clinician"

# Optional: an account without clinician access, to show that it is refused.
uv run python -m app.scripts.set_password --email scheduler@example.invalid --create --name "Demo Scheduler" --role scheduler
```

Each command asks for the password twice at a hidden prompt (at least 12 characters).
Setting a new password signs that user out everywhere. Share the demo credentials with
reviewers privately (for example in your CV or a message), never in the repository.

Then in `backend/.env` set `DEV_CLINICIAN_IDENTITY_ENABLED=false`, so the API accepts
only signed-in requests, and restart the backend.

## Running live

- Set `APP_ENV=production` (Secure cookies, no development identity, no development MCP
  endpoints) and serve over HTTPS.
- Serve the frontend and backend from the same site (for example the frontend at `/`
  and the API at `/api` behind one domain), or the browser may block the cookie.
- Set `CORS_ORIGINS` to the frontend's exact address.
- Locally, open the frontend at `http://localhost:5173` (not `127.0.0.1`), matching
  `VITE_API_BASE_URL=http://localhost:8000`, so the cookie is sent.

## Not covered (demo scope)

- The backend → MCP connection is not authenticated yet, so MCP audit rows still record
  `auth_mode: development`.
- Failed-attempt counting is kept in memory: it resets when the backend restarts and is
  per process.
- No password reset by email or multi-factor authentication.
