"""Set a user's sign-in password (and create the user if asked). Admin use only.

There is no public registration: this script is how demo accounts get a password.

    uv run python -m app.scripts.set_password --email example.clinician@example.invalid
    uv run python -m app.scripts.set_password --email new.doctor@example.invalid \\
        --create --name "Dr Fictional Example"

The password is typed at a hidden prompt (twice). It is never printed, logged, passed
on the command line, or stored anywhere except as an Argon2id hash in users.password_hash.
"""

import argparse
import getpass
import sys

from sqlalchemy import func, select

from app.core.auth import hash_password
from app.database.connection import get_session_factory
from app.models import User, UserSession

MIN_LENGTH = 12


def read_password() -> str:
    password = getpass.getpass(f"New password (at least {MIN_LENGTH} characters): ")
    if len(password) < MIN_LENGTH:
        sys.exit(f"Password too short: use at least {MIN_LENGTH} characters.")
    if getpass.getpass("Repeat the password: ") != password:
        sys.exit("The passwords do not match. Nothing was changed.")
    return password


def set_password(email: str, password: str, *, create: bool = False, name: str | None = None,
                 role: str = "clinician") -> str:
    """Store the Argon2id hash; returns "created" or "updated". Signs out old sessions."""
    email = email.strip().lower()
    with get_session_factory().begin() as db:
        user = db.scalar(select(User).where(func.lower(User.email) == email))
        if user is None:
            if not create:
                raise LookupError(f"No user with email {email}. Use --create to add one.")
            user = User(email=email, display_name=name or email, role=role, is_active=True)
            db.add(user)
            outcome = "created"
        else:
            outcome = "updated"
            user.role, user.is_active = role, True
            if name:
                user.display_name = name
        user.password_hash = hash_password(password)
        db.flush()
        # A new password ends every existing session for this user.
        db.query(UserSession).filter(UserSession.user_id == user.id).delete()
    return outcome


def main() -> None:
    parser = argparse.ArgumentParser(description="Set a user's sign-in password.")
    parser.add_argument("--email", required=True)
    parser.add_argument("--create", action="store_true", help="create the user if missing")
    parser.add_argument("--name", help="display name, e.g. 'Dr Fictional Example'")
    parser.add_argument("--role", default="clinician", choices=["clinician", "scheduler", "admin"])
    args = parser.parse_args()
    try:
        outcome = set_password(args.email, read_password(), create=args.create, name=args.name,
                               role=args.role)
    except LookupError as exc:
        sys.exit(str(exc))
    print(f"Password {outcome} for {args.email.strip().lower()} (role: {args.role}).")


if __name__ == "__main__":
    main()
