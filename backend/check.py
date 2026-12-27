"""Run migrations and tests against an isolated, local test database only."""

import os
import subprocess
import sys
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parent


def main():
    name = "TEST_DATABASE_URL"
    url = os.getenv(name) or dotenv_values(ROOT / ".env").get(name)
    url = url or "postgresql://radyab:radyab@127.0.0.1:5433/radyab_test"
    db = make_url(url)
    if (
        db.host not in ("127.0.0.1", "localhost", "::1")
        or not (db.database or "").endswith("_test")
        or db.query
    ):
        sys.exit("Refusing to migrate a non-local or non-test database")
    env = dict(os.environ, TEST_DATABASE_URL=url, DATABASE_URL=url, LLM_MODE="mock", LLM_API_KEY="")
    for args in [
        ("alembic", "upgrade", "head"),
        ("alembic", "check"),
        ("pytest", "-q", *sys.argv[1:]),
    ]:
        result = subprocess.run([sys.executable, "-m", *args], env=env, cwd=ROOT)
        if result.returncode:
            sys.exit(result.returncode)


if __name__ == "__main__":
    main()
