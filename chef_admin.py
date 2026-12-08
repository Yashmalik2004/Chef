"""Chef administration CLI.

    python -m chef_admin create-admin            # reads ADMIN_EMAIL / ADMIN_INITIAL_PASSWORD, else prompts
    python -m chef_admin generate-encryption-key # prints a new CHEF_ENCRYPTION_KEY value
    python -m chef_admin rotate-credentials      # re-encrypts stored API keys with the active key
    python -m chef_admin reset-password --email you@example.com   # prompts for a new password

``create-admin`` never modifies an existing account: if the email is already
registered it stops without changes. The admin must change the initial
password at first sign-in. Credentials are never printed or logged.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import os
import secrets
import sys

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import func, select


def create_admin(args: argparse.Namespace) -> int:
    from app.audit import audit
    from app.db import session_scope
    from app.models import User
    from app.security import hash_password, password_problems

    email = (args.email or os.getenv("ADMIN_EMAIL") or "").strip()
    if not email and sys.stdin.isatty():
        email = input("Admin email: ").strip()
    try:
        email = validate_email(email, check_deliverability=False).normalized.lower()
    except EmailNotValidError:
        print("error: a valid admin email is required (ADMIN_EMAIL or --email).", file=sys.stderr)
        return 2

    name = (args.name or os.getenv("ADMIN_FULL_NAME") or "Administrator").strip()[:120]
    password = os.getenv("ADMIN_INITIAL_PASSWORD") or ""
    from_env = bool(password)
    if not password:
        if not sys.stdin.isatty():
            print("error: set ADMIN_INITIAL_PASSWORD or run interactively.", file=sys.stderr)
            return 2
        password = getpass.getpass("Initial password: ")
        if password != getpass.getpass("Confirm password: "):
            print("error: passwords don't match.", file=sys.stderr)
            return 2
    problems = password_problems(password, email, name)
    if problems:
        print("error: password rejected: " + " ".join(problems), file=sys.stderr)
        return 2

    with session_scope() as db:
        if db.scalar(select(func.count()).select_from(User).where(User.email == email)):
            print(f"An account for {email} already exists. Nothing was changed.")
            return 0
        user = User(full_name=name, email=email, password_hash=hash_password(password), role="admin",
                    email_verified=True, must_change_password=True)
        db.add(user)
        db.flush()
        audit(db, "admin.created", target_id=user.id, via="cli", initial_password_from_env=from_env)
    print(f"Administrator {email} created. Sign in and change the initial password"
          + (" (then remove ADMIN_INITIAL_PASSWORD from the environment)." if from_env else "."))
    return 0


def reset_password(args: argparse.Namespace) -> int:
    """Set a new password for an existing account (server operators only: needs database access).

    The password is read from a hidden prompt, or from CHEF_RESET_PASSWORD for
    non-interactive use. It is never printed. All of the account's sessions are
    revoked and any sign-in lockout is cleared.
    """
    from datetime import datetime, timezone

    from sqlalchemy import update

    from app.audit import audit
    from app.db import session_scope
    from app.models import User, UserSession
    from app.security import hash_password, password_problems

    email = (args.email or "").strip().lower()
    if not email:
        print("error: --email is required.", file=sys.stderr)
        return 2
    with session_scope() as db:
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            print(f"error: no account with email {email}.", file=sys.stderr)
            return 1
        name = user.full_name

    password = os.getenv("CHEF_RESET_PASSWORD") or ""
    if not password:
        if not sys.stdin.isatty():
            print("error: run interactively or set CHEF_RESET_PASSWORD.", file=sys.stderr)
            return 2
        password = getpass.getpass("New password: ")
        if password != getpass.getpass("Confirm password: "):
            print("error: passwords don't match.", file=sys.stderr)
            return 2
    problems = password_problems(password, email, name)
    if problems:
        print("error: password rejected: " + " ".join(problems), file=sys.stderr)
        return 2

    with session_scope() as db:
        user = db.scalar(select(User).where(User.email == email))
        user.password_hash = hash_password(password)
        user.must_change_password = bool(args.require_change)
        user.failed_login_count, user.locked_until = 0, None
        db.execute(update(UserSession).where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
                   .values(revoked_at=datetime.now(timezone.utc)))
        audit(db, "auth.password_reset", target_id=user.id, severity="warning", via="cli")
    print(f"Password for {email} was reset. Existing sessions were signed out."
          + (" A new password must be chosen at next sign-in." if args.require_change else ""))
    return 0


def generate_key(_: argparse.Namespace) -> int:
    print(base64.b64encode(secrets.token_bytes(32)).decode())
    return 0


def rotate(_: argparse.Namespace) -> int:
    from app.config import get_app_settings
    from app.db import session_scope
    from app.models import UserApiCredential
    from app.security import decrypt_secret, encrypt_secret

    active = get_app_settings().active_key_version
    changed = 0
    with session_scope() as db:
        for row in db.scalars(select(UserApiCredential).where(UserApiCredential.key_version != active)):
            row.encrypted_api_key, row.key_version = encrypt_secret(decrypt_secret(row.encrypted_api_key, row.user_id), row.user_id)
            changed += 1
    print(f"Re-encrypted {changed} credential(s) with key version {active}.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="chef_admin", description="Chef administration")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("create-admin", help="Create the administrator account (never overwrites).")
    p.add_argument("--email")
    p.add_argument("--name")
    p.set_defaults(func=create_admin)
    p = sub.add_parser("reset-password", help="Set a new password for an existing account (prompts; never prints it).")
    p.add_argument("--email", required=True)
    p.add_argument("--require-change", action="store_true", help="Force the user to choose another password at next sign-in.")
    p.set_defaults(func=reset_password)
    sub.add_parser("generate-encryption-key", help="Print a new random CHEF_ENCRYPTION_KEY.").set_defaults(func=generate_key)
    sub.add_parser("rotate-credentials", help="Re-encrypt stored keys with the active key version.").set_defaults(func=rotate)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
