import { Eye, EyeOff, LoaderCircle, LogIn, ShieldCheck, Stethoscope } from "lucide-react";
import { useState } from "react";

import { ApiError, login } from "../services/api.js";

// The clinician sign-in page. The password is sent once to the backend and never kept;
// the backend answers with an HttpOnly session cookie.
export default function LoginPage({ onSignedIn, notice }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  async function submit(event) {
    event.preventDefault();
    if (!email.trim() || !password) {
      setError("Enter your email and password.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const user = await login(email.trim(), password);
      setPassword("");
      onSignedIn(user);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Sign-in failed. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="login">
      <section className="login__card" aria-labelledby="login-title">
        <div className="login__brand">
          <span className="login__logo" aria-hidden="true">
            <Stethoscope size={24} />
          </span>
          <div>
            <p className="login__app-name">AI Clinical Documentation Assistant</p>
            <span className="badge badge--warning badge--outline">Demo environment</span>
          </div>
        </div>

        <h1 id="login-title" className="login__title">
          Welcome back
        </h1>
        <p className="text-muted">Sign in with your clinician account.</p>

        {notice && !error && (
          <p className="login__notice" role="status">
            {notice}
          </p>
        )}

        <form className="login__form" onSubmit={submit} noValidate>
          <label className="field">
            Email
            <input
              type="email"
              autoComplete="username"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              disabled={busy}
              required
            />
          </label>

          <label className="field">
            Password
            <span className="password">
              <input
                type={showPassword ? "text" : "password"}
                autoComplete="current-password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                disabled={busy}
                required
              />
              <button
                type="button"
                className="password__toggle"
                onClick={() => setShowPassword((shown) => !shown)}
                aria-label={showPassword ? "Hide password" : "Show password"}
                aria-pressed={showPassword}
              >
                {showPassword ? <EyeOff size={16} aria-hidden="true" /> : <Eye size={16} aria-hidden="true" />}
              </button>
            </span>
          </label>

          {error && (
            <p className="field__error" role="alert">
              {error}
            </p>
          )}

          <button type="submit" className="button button--primary login__submit" disabled={busy}>
            {busy ? (
              <LoaderCircle className="spin" size={16} aria-hidden="true" />
            ) : (
              <LogIn size={16} aria-hidden="true" />
            )}
            {busy ? "Signing in..." : "Sign in"}
          </button>
        </form>

        <p className="login__note">
          <ShieldCheck size={15} aria-hidden="true" />
          This demo uses synthetic (fictional) patient data only. Never enter real patient information.
        </p>
      </section>
    </main>
  );
}
