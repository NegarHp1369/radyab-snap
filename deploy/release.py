"""Deploy exactly the revision requested by the authenticated CD job."""

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

REPO = "NegarHp1369/radyab-snap"
HERE = Path("/opt/radyab")
CURRENT = HERE / "current"
PREVIOUS = HERE / "previous"
# The last retry crosses GitHub's observed 60-second cache lifetime.
CI_RETRY_DELAYS = (5, 10, 20, 30)


def api(path):
    request = Request(
        f"https://api.github.com/repos/{REPO}/{path}",
        headers={
            "Accept": "application/vnd.github+json",
            "Cache-Control": "no-cache",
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
    line = subprocess.check_output(
        [
            "git",
            "ls-remote",
            "--exit-code",
            f"https://github.com/{REPO}.git",
            "refs/heads/main",
        ],
        text=True,
        timeout=25,
    )
    return validate(line.split()[0])


def eligible(run: dict, sha: str) -> bool | None:
    """Only an unfinished run for the exact main push may be retried."""
    if run.get("head_branch") != "main" or run.get("event") != "push" or run.get("head_sha") != sha:
        return False
    if run.get("status") in {"queued", "in_progress", "waiting", "pending", "requested"}:
        return None if run.get("conclusion") is None else False
    return run.get("status") == "completed" and run.get("conclusion") == "success"


def passed(sha: str) -> bool | None:
    """Return None while the successful workflow event is not visible in the API."""
    runs = api(
        "actions/workflows/ci.yml/runs?branch=main&event=push&per_page=1&head_sha=" + validate(sha)
    )["workflow_runs"]
    return None if runs == [] else eligible(runs[0], sha)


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
            # The temp directory stays private. Docker COPY preserves checkout modes,
            # and the unprivileged application must be able to read the public code.
            umask=0o022,
        )
        actual = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=work, text=True)
        if actual.strip() != sha:
            raise RuntimeError("main changed before build")
        subprocess.run(
            [
                "docker",
                "build",
                "--label",
                "com.radyab.application=radyab",
                "-t",
                f"radyab:{sha}",
                ".",
            ],
            cwd=work,
            check=True,
        )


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
    smoke_test()


def smoke_test():
    def get(path):
        with urlopen("http://127.0.0.1:18080" + path, timeout=6) as response:
            return response.read()

    if json.loads(get("/api/v1/ready")).get("status") != "ok":
        raise RuntimeError("Database is not ready")
    if b"SwaggerUIBundle" not in get("/docs") or not json.loads(get("/openapi.json")).get("paths"):
        raise RuntimeError("API documentation is unavailable")
    scripts = re.findall(rb'<script[^>]+src="(/assets/[^"]+\.js)"', get("/"))
    if not scripts or not get(scripts[0].decode()):
        raise RuntimeError("Frontend assets are unavailable")


def require_green_head(sha: str) -> None:
    for delay in (*CI_RETRY_DELAYS, None):
        if main_head() != sha:
            raise RuntimeError("Requested commit is no longer the main head")
        try:
            result = passed(sha)
        except HTTPError as error:
            error.close()
            if error.code not in {408, 500, 502, 503, 504} or (error.headers or {}).get(
                "Retry-After"
            ):
                raise
            reason = f"GitHub HTTP {error.code}"
        except URLError as error:
            if not isinstance(error.reason, (TimeoutError, ConnectionError)):
                raise
            reason = "GitHub connection interrupted"
        except (TimeoutError, ConnectionError):
            reason = "GitHub connection interrupted"
        else:
            if result is True:
                return
            if result is False:
                raise RuntimeError("CI did not succeed for the requested main push")
            reason = "CI run missing or still pending"

        if delay is None:
            raise RuntimeError(f"CI verification exhausted for {sha}: {reason}")
        print(f"{reason} for {sha}. Retrying CI verification in {delay}s", flush=True)
        time.sleep(delay)


def main(sha: str) -> None:
    require_green_head(validate(sha))
    current = validate(CURRENT.read_text().strip()) if CURRENT.exists() else None
    if current == sha:
        smoke_test()
        return
    build(sha)
    require_green_head(sha)
    try:
        activate(sha)
    except (
        subprocess.CalledProcessError,
        RuntimeError,
        OSError,
        ValueError,
        AttributeError,
    ):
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
    if len(sys.argv) != 2:
        sys.exit("Expected one full commit SHA")
    main(sys.argv[1])
