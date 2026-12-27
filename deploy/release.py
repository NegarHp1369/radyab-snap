"""Pull the tested main revision. Install separately from the code being deployed."""

import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.request import Request, urlopen

REPO = "NegarHp1369/radyab-snap"
HERE = Path(__file__).resolve().parent
CURRENT = HERE / "current"
PREVIOUS = HERE / "previous"


def api(path):
    request = Request(
        f"https://api.github.com/repos/{REPO}/{path}",
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "radyab-release",
        },
    )
    with urlopen(request, timeout=20) as response:
        return json.load(response)


def validate(sha):
    if not re.fullmatch("[a-f0-9]{40}", sha):
        raise ValueError("Invalid commit ID")
    return sha


def main_head():
    return validate(api("git/ref/heads/main")["object"]["sha"])


def eligible(run, sha):
    return (
        run.get("head_branch") == "main"
        and run.get("event") == "push"
        and run.get("head_sha") == sha
        and run.get("status") == "completed"
        and run.get("conclusion") == "success"
    )


def passed(sha):
    runs = api(
        "actions/workflows/ci.yml/runs?branch=main&event=push&per_page=1&head_sha=" + validate(sha)
    )["workflow_runs"]
    return bool(runs) and eligible(runs[0], sha)


def build(sha):
    with tempfile.TemporaryDirectory() as work:
        subprocess.run(
            [
                "git",
                "clone",
                "--depth=1",
                "--single-branch",
                "--branch=main",
                f"https://github.com/{REPO}.git",
                work,
            ],
            check=True,
        )
        actual = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=work, text=True)
        if actual.strip() != sha:
            raise RuntimeError("main changed before build")
        subprocess.run(["docker", "build", "-t", f"radyab:{sha}", "."], cwd=work, check=True)


def activate(sha):
    subprocess.run(
        [
            "docker",
            "compose",
            "-f",
            "compose.yaml",
            "up",
            "-d",
            "--wait",
            "--wait-timeout",
            "120",
        ],
        cwd=HERE,
        env={**os.environ, "RELEASE": validate(sha)},
        check=True,
    )


def main():
    current = validate(CURRENT.read_text().strip()) if CURRENT.exists() else None
    sha = main_head()
    if current == sha or not passed(sha):
        return
    build(sha)
    if main_head() != sha or not passed(sha):
        return
    try:
        activate(sha)
    except subprocess.CalledProcessError:
        if current:
            activate(current)
        raise
    if current:
        PREVIOUS.write_text(current + "\n")
    temporary = HERE / "current.new"
    temporary.write_text(sha + "\n")
    temporary.replace(CURRENT)
    print("Activated", sha)


if __name__ == "__main__":
    main()
