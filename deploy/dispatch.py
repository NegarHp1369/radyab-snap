"""One systemd socket connection. The root process never parses HTTP or a token."""

import re
import subprocess
import sys


def respond(status: str, message: bytes) -> None:
    header = (
        f"HTTP/1.1 {status}\r\nConnection: close\r\nContent-Type: text/plain\r\n"
        f"Content-Length: {len(message)}\r\n\r\n"
    )
    sys.stdout.buffer.write(header.encode("ascii") + message)


def main() -> None:
    try:
        # Keep the bearer token and any parsing errors out of deployment logs.
        result = subprocess.run(
            ["/usr/bin/python3", "-I", "/usr/local/lib/radyab/verify.py"],
            user="nobody",
            group="nogroup",
            extra_groups=[],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=20,
            check=False,
        )
    except subprocess.TimeoutExpired:
        respond("503 Service Unavailable", b"Verifier timeout")
        return
    if result.returncode or not re.fullmatch(rb"[0-9a-f]{40}\n", result.stdout):
        respond("403 Forbidden", b"Invalid deployment identity")
        return

    sha = result.stdout.decode("ascii").strip()
    deployed = subprocess.run(
        ["/usr/bin/systemctl", "start", f"radyab-release@{sha}.service"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        check=False,
    )
    if deployed.returncode:
        respond("502 Bad Gateway", b"Release failed. Check the service journal.")
        return
    respond("200 OK", sha.encode("ascii"))


if __name__ == "__main__":
    main()
