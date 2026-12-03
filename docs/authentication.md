# 🔑 Clinician sign-in

[← Back to README](../README.md) · [All docs](README.md)

> [!NOTE]
> **At a glance:** clinicians sign in with **email and password**. There's **no public
> sign-up**: an administrator creates accounts with a script. The session lives in a cookie
> that JavaScript can't read, and every change request needs a CSRF token.

---

## How it works

```mermaid
sequenceDiagram
    participant B as Browser (Login page)
    participant API as FastAPI
    participant DB as PostgreSQL
    B->>API: POST /api/auth/login {email, password}
    API->>DB: check Argon2id hash · role = clinician · is_active
    API->>DB: new user_sessions row (only a SHA-256 of the token)
    API-->>B: Set-Cookie clinical_session (HttpOnly, SameSite=Lax, Secure in production)
    API-->>B: {user, csrf_token} (CSRF token kept in memory only)
    Note over B,API: Every later request
    B->>API: cookie (automatic) + X-CSRF-Token on POST/PUT/PATCH/DELETE
    API->>DB: session valid and not expired? role re-read from users
```

## Security rules

| Rule | How it's done |
|---|---|
| 🔒 **No plain-text passwords** | Argon2id hashes only (`argon2-cffi`). Passwords are typed at a hidden prompt. |
| 🍪 **No tokens in localStorage** | The session token is in an **HttpOnly** cookie that JavaScript can't read. |
| 🛡️ **CSRF protection** | A per-session token, required in `X-CSRF-Token` on every change request. |
| ⏱️ **Sessions expire** | After 30 minutes idle or 8 hours in total (`SESSION_IDLE_MINUTES`, `SESSION_MAX_HOURS`). Logging out ends the session. |
| 👤 **Roles come from the database** | `users.role` is re-read on every request, never trusted from the browser. |
| 🚦 **Password guessing is slowed** | 5 failed attempts per email → a 15-minute wait. Always one generic error message. |
| 🚪 **No sign-up** | No register endpoint. Accounts are created with `app.scripts.set_password`. |
| 🧪 **Development identity** | Used only for requests with no session cookie, and never when `APP_ENV=production`. |
| 📝 **Logs** | Sign-in logs record only the user ID: no email, password or patient data. |

## Where the code is

| Part | File |
|---|---|
| Password hashing, sessions, CSRF, role check | `backend/app/core/auth.py` |
| `/api/auth/login`, `/api/auth/me`, `/api/auth/logout` | `backend/app/api/auth_routes.py` |
| Create accounts / set passwords | `backend/app/scripts/set_password.py` |
| Login page | `frontend/src/pages/LoginPage.jsx` |
| Cookie and CSRF handling | `frontend/src/services/api.js` |
| Database changes | `database/migrations/versions/e5a8c3d2f1b4_add_clinician_login_and_sessions.py` |

---

## Set up the demo accounts

From `backend/`:

```powershell
uv run alembic upgrade head

# The seeded clinician (owns the synthetic patients): give it a password and a name
uv run python -m app.scripts.set_password --email example.clinician@example.invalid --name "Dr Example Clinician"

# Optional: an account WITHOUT clinician access, to show that it is refused
uv run python -m app.scripts.set_password --email scheduler@example.invalid --create --name "Demo Scheduler" --role scheduler
```

- Each command asks for the password twice at a hidden prompt (**at least 12 characters**).
- Setting a new password signs that user out everywhere.
- Share demo credentials with reviewers privately (for example in your CV or a message),
  **never in the repository**.

Then, in `backend/.env`, set `DEV_CLINICIAN_IDENTITY_ENABLED=false` so the API accepts only
signed-in requests, and restart the backend.

## Running it live

- [ ] Set `APP_ENV=production`. This turns on Secure cookies and turns off the development
      identity and the development MCP endpoints. Serve over **HTTPS**.
- [ ] Serve the frontend and backend from the **same site** (for example the frontend at `/`
      and the API at `/api` on one domain), or the browser may block the cookie.
- [ ] Set `CORS_ORIGINS` to the frontend's exact address.

> [!TIP]
> Locally, open the app at `http://localhost:5173` (not `127.0.0.1`), to match
> `VITE_API_BASE_URL=http://localhost:8000`. Otherwise the cookie isn't sent.

## Not covered (demo scope)

- The backend → MCP connection isn't authenticated yet, so MCP audit rows still record
  `auth_mode: development`.
- Failed-attempt counting is kept in memory: it resets when the backend restarts and is
  per process.
- No password reset by email and no multi-factor sign-in.
