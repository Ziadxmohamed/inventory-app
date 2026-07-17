from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.auth import hash_password
from app.supabase_db import one, update


def main() -> None:
    parser = argparse.ArgumentParser(description="Reset an inventory app user's password.")
    parser.add_argument("username", help="The app_users username")
    args = parser.parse_args()

    username = args.username.strip()
    user = one("app_users", username=f"eq.{username}")
    if not user:
        raise SystemExit(f"User {username!r} was not found.")

    password = getpass.getpass("New password: ")
    confirmation = getpass.getpass("Confirm password: ")
    if password != confirmation:
        raise SystemExit("Passwords do not match.")
    if len(password) < 8:
        raise SystemExit("Password must be at least 8 characters.")

    update("app_users", {"id": int(user["id"])}, {"password_hash": hash_password(password)}, returning=False)
    print(f"Password reset for {username}.")


if __name__ == "__main__":
    main()
