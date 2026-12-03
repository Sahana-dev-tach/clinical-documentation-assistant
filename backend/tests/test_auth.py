"""Clinician sign-in: Argon2id passwords, HttpOnly session cookie, CSRF, roles, expiry.

Runs against the separate test database (skipped without TEST_DATABASE_URL); every
change is rolled back. All accounts are fictional; the password is a test constant.
"""

from collections.abc import Generator
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

import app.database.connection as connection_module
from app.api import auth_routes, consultation_routes
from app.config.settings import Settings
from app.core.auth import CSRF_HEADER, SESSION_COOKIE, hash_password
from app.core.dev_identity import build_dev_clinician
from app.main import app
from app.models import User, UserSession
from app.scripts import set_password as set_password_script

PASSWORD = "synthetic-test-password-1"


@pytest.fixture
def db(database_engine: Engine, monkeypatch: pytest.MonkeyPatch):
    """One rolled-back transaction shared by the test and the app's database sessions."""
    connection = database_engine.connect()
    transaction = connection.begin()
    factory = sessionmaker(bind=connection, join_transaction_mode="create_savepoint",
                           expire_on_commit=False)
    for module in (connection_module, auth_routes, set_password_script):
        monkeypatch.setattr(module, "get_session_factory", lambda: factory)
    auth_routes._failures.clear()
    try:
        yield factory
    finally:
        transaction.rollback()
        connection.close()


def add_user(factory, *, role="clinician", active=True, password=PASSWORD) -> User:
    with factory() as session:
        user = User(email=f"clinician-{uuid4().hex}@example.invalid", display_name="Dr Fictional Test",
                    role=role, is_active=active, password_hash=hash_password(password))
        session.add(user)
        session.commit()
        return user


@pytest.fixture
def client(db, monkeypatch: pytest.MonkeyPatch) -> Generator[TestClient, None, None]:
    seen: list[UUID] = []
    monkeypatch.setattr(consultation_routes, "load_consultations",
                        lambda user_id: seen.append(user_id) or [])
    with TestClient(app) as test_client:
        app.state.clinician_identity = None  # no development identity: sign-in only
        test_client.seen = seen
        yield test_client


def login(client: TestClient, user: User, password: str = PASSWORD):
    return client.post("/api/auth/login", json={"email": user.email, "password": password})


def test_login_sets_an_httponly_cookie_and_returns_the_user_and_csrf_token(client, db) -> None:
    user = add_user(db)

    response = login(client, user)

    assert response.status_code == 200
    body = response.json()
    assert body["user"] == {"id": str(user.id), "name": "Dr Fictional Test", "email": user.email,
                            "role": "clinician"}
    assert len(body["csrf_token"]) >= 32
    cookie = response.headers["set-cookie"]
    assert cookie.startswith(f"{SESSION_COOKIE}=") and "HttpOnly" in cookie and "samesite=lax" in cookie.lower()
    # Only a hash of the session token is stored.
    with db() as session:
        stored = session.scalars(select(UserSession.token_hash)).all()
    assert client.cookies[SESSION_COOKIE] not in stored


def test_passwords_are_stored_as_argon2id_hashes(db) -> None:
    user = add_user(db)

    assert user.password_hash.startswith("$argon2id$")
    assert PASSWORD not in user.password_hash


@pytest.mark.parametrize("case", ["wrong_password", "unknown_email", "inactive", "no_password"])
def test_failed_logins_give_one_generic_message(client, db, case) -> None:
    user = add_user(db, active=case != "inactive")
    if case == "no_password":
        with db() as session:
            session.get(User, user.id).password_hash = None
            session.commit()
    email = f"nobody-{uuid4().hex}@example.invalid" if case == "unknown_email" else user.email
    password = "not-the-password" if case == "wrong_password" else PASSWORD

    response = client.post("/api/auth/login", json={"email": email, "password": password})

    assert response.status_code == 401
    assert response.json()["detail"] == "Email or password is incorrect."
    assert SESSION_COOKIE not in client.cookies


def test_non_clinician_cannot_sign_in(client, db) -> None:
    response = login(client, add_user(db, role="scheduler"))

    assert response.status_code == 403
    assert response.json()["detail"] == "This account does not have clinician access."


def test_repeated_failures_are_rate_limited(client, db) -> None:
    user = add_user(db)
    for _ in range(auth_routes.MAX_FAILURES):
        assert login(client, user, "wrong-password").status_code == 401

    assert login(client, user).status_code == 429  # even the right password waits


def test_patient_apis_need_a_session_and_act_as_that_clinician(client, db) -> None:
    assert client.get("/api/consultations").status_code == 401
    user = add_user(db)
    login(client, user)

    assert client.get("/api/consultations").status_code == 200
    assert client.seen == [user.id]


def test_role_is_read_from_the_database_on_every_request(client, db) -> None:
    user = add_user(db)
    login(client, user)
    with db() as session:
        session.get(User, user.id).role = "scheduler"
        session.commit()

    response = client.get("/api/consultations")

    assert response.status_code == 403
    assert client.seen == []


def test_me_returns_the_user_and_csrf_token_after_a_reload(client, db) -> None:
    user = add_user(db)
    csrf = login(client, user).json()["csrf_token"]

    me = client.get("/api/auth/me")

    assert me.status_code == 200
    assert me.json()["user"]["id"] == str(user.id)
    assert me.json()["csrf_token"] == csrf


def test_changes_need_the_csrf_token(client, db) -> None:
    user = add_user(db)
    csrf = login(client, user).json()["csrf_token"]

    refused = client.post("/api/auth/logout")
    wrong = client.post("/api/auth/logout", headers={CSRF_HEADER: "forged"})
    accepted = client.post("/api/auth/logout", headers={CSRF_HEADER: csrf})

    assert refused.status_code == 403 and wrong.status_code == 403
    assert accepted.status_code == 204
    assert client.get("/api/auth/me").status_code == 401  # signed out


def test_idle_session_expires(client, db) -> None:
    user = add_user(db)
    login(client, user)
    with db() as session:
        row = session.scalars(select(UserSession).where(UserSession.user_id == user.id)).one()
        row.last_seen_at -= timedelta(minutes=Settings().session_idle_minutes + 1)
        session.commit()

    response = client.get("/api/consultations")

    assert response.status_code == 401
    assert response.json()["detail"] == "Your session has expired. Please sign in again."


def test_development_identity_is_refused_in_production() -> None:
    dev = dict(_env_file=None, dev_clinician_identity_enabled=True, dev_clinician_user_id=uuid4())

    assert build_dev_clinician(Settings(**dev)) is not None
    assert build_dev_clinician(Settings(**dev, app_env="production")) is None


def test_there_is_no_registration_endpoint(client) -> None:
    for path in ("/api/auth/register", "/api/auth/signup"):
        assert client.post(path, json={}).status_code in (404, 405)


def test_set_password_script_stores_only_a_hash_and_ends_old_sessions(client, db) -> None:
    user = add_user(db)
    login(client, user)

    outcome = set_password_script.set_password(user.email, "a-brand-new-password-2")

    assert outcome == "updated"
    with db() as session:
        stored = session.get(User, user.id).password_hash
        sessions = session.scalars(select(UserSession).where(UserSession.user_id == user.id)).all()
    assert stored.startswith("$argon2id$") and "a-brand-new-password-2" not in stored
    assert sessions == []
    assert client.get("/api/consultations").status_code == 401
