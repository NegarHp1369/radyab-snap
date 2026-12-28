"""Manage team login hashes without putting passwords on the command line."""

import argparse
import getpass
import json
import re
import sys
from pathlib import Path

from argon2 import PasswordHasher
from dotenv import dotenv_values, set_key


def save_account(path: Path, username: str, password: str | None) -> None:
    if not re.fullmatch(r"[a-zA-Z0-9._-]{1,64}", username):
        raise ValueError("Use 1-64 letters, digits, dots, underscores or hyphens.")
    raw = dotenv_values(path, interpolate=False).get("ADMIN_ACCOUNTS")
    accounts = json.loads(raw or "{}")
    if not isinstance(accounts, dict):
        raise ValueError("ADMIN_ACCOUNTS must be a JSON object.")
    if password is None:
        if username not in accounts:
            raise ValueError("No such team account.")
        del accounts[username]
    else:
        if not 14 <= len(password) <= 256 or not password.strip():
            raise ValueError("Choose a passphrase between 14 and 256 characters.")
        accounts[username] = PasswordHasher().hash(password)
    set_key(path, "ADMIN_ACCOUNTS", json.dumps(accounts), quote_mode="always")
    path.chmod(0o600)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("username")
    parser.add_argument("--remove", action="store_true")
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    args = parser.parse_args()
    password = None
    if not args.remove:
        if not sys.stdin.isatty():
            parser.error("Use an interactive terminal.")
        password = getpass.getpass("Team account password: ")
        if password != getpass.getpass("Confirm password: "):
            parser.error("Passwords do not match.")
    try:
        save_account(args.env_file, args.username, password)
    except ValueError as exc:
        parser.error(str(exc))
    print("Team accounts updated. Restart the API to apply the change.")


if __name__ == "__main__":
    main()
