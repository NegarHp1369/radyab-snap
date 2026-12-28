"""Validate one Nginx request as an unprivileged user. Only a verified SHA leaves stdout."""

import re
import sys
from http.client import parse_headers
from typing import BinaryIO

ISSUER = "https://token.actions.githubusercontent.com"
AUDIENCE = "radyab-production-1512361674"
EXPECTED = {
    "repository": "NegarHp1369/radyab-snap",
    "repository_id": "1512361674",
    "repository_owner_id": "67575780",
    "event_name": "workflow_run",
    "ref": "refs/heads/main",
    "workflow_ref": "NegarHp1369/radyab-snap/.github/workflows/cd.yml@refs/heads/main",
}


def authorize(claims: dict) -> str:
    if any(claims.get(k) != v for k, v in EXPECTED.items()):
        raise ValueError("Unexpected deployment identity")
    sha = claims.get("sha", "")
    if not re.fullmatch("[0-9a-f]{40}", sha) or claims.get("workflow_sha") != sha:
        raise ValueError("Invalid workflow revision")
    return sha


def read_token(stream: BinaryIO) -> str:
    if stream.readline(128) != b"POST /deploy HTTP/1.1\r\n":
        raise ValueError("Unexpected request")
    headers = parse_headers(stream)
    values = headers.get_all("Authorization", [])
    if len(values) != 1 or not values[0].startswith("Bearer "):
        raise ValueError("Missing identity")
    return values[0].removeprefix("Bearer ")


def verify(token: str) -> str:
    import jwt  # Installed on the verifier host only.

    keys = jwt.PyJWKClient(ISSUER + "/.well-known/jwks", timeout=8)
    key = keys.get_signing_key_from_jwt(token)
    claims = jwt.decode(
        token,
        key.key,
        algorithms=["RS256"],
        issuer=ISSUER,
        audience=AUDIENCE,
        options={"require": ["exp", "nbf", "iat", "sub", "jti"]},
    )
    if claims["iss"] != ISSUER or claims["aud"] != AUDIENCE:
        raise ValueError("Unexpected token issuer or audience")
    return authorize(claims)


if __name__ == "__main__":
    print(verify(read_token(sys.stdin.buffer)))
