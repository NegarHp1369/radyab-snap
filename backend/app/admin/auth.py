"""Team accounts and revocable sessions for the single-worker deployment."""

import asyncio
import secrets
from collections import deque
from time import monotonic
from urllib.parse import urlsplit

from argon2 import PasswordHasher, Type, extract_parameters
from argon2.exceptions import InvalidHashError, VerificationError
from sqladmin.authentication import AuthenticationBackend
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import FormData
from starlette.exceptions import HTTPException
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from app.settings import Settings

SESSION_SECONDS = 1800


class AdminBoundary(BaseHTTPMiddleware):
    """Use only the configured origin when generating links behind the TLS gateway."""

    def __init__(self, app, origin: str):
        super().__init__(app)
        self.origin = urlsplit(origin)

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.headers.get("host", "").lower() != self.origin.netloc.lower():
            return Response(status_code=404)
        if self.origin.scheme == "https" and request.scope["scheme"] != "https":
            if request.headers.get("x-forwarded-proto") != "https":
                return Response(status_code=403)
            request.scope["scheme"] = "https"
        # A link from outside may open the login page, never submit a form or log someone out.
        if (
            request.method not in {"GET", "HEAD"}
            or request.url.path.rstrip("/").endswith("/logout")
        ) and request.headers.get("sec-fetch-site") in {"cross-site", "same-site"}:
            return Response(status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = (
            "frame-ancestors 'none'; form-action 'self'; base-uri 'none'"
        )
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
        return response


def csrf_token(request: Request) -> str:
    return request.session.setdefault("csrf", secrets.token_urlsafe(32))


async def checked_form(request: Request) -> FormData:
    form = await request.form(max_files=0, max_fields=64, max_part_size=65536)
    token = form.get("csrf_token")
    if request.method == "DELETE":
        token = request.headers.get("X-CSRF-Token") or token
    expected = request.session.get("csrf")
    if (
        not expected
        or not isinstance(token, str)
        or not secrets.compare_digest(token.encode(), expected.encode())
    ):
        raise HTTPException(403)
    return form


class AdminAuth(AuthenticationBackend):
    def __init__(self, config: Settings):
        origin = urlsplit(config.admin_origin)
        local = origin.scheme == "http" and origin.hostname in {"localhost", "127.0.0.1", "::1"}
        if (
            not origin.hostname
            or origin.username is not None
            or origin.query
            or origin.fragment
            or origin.path not in ("", "/")
            or (origin.scheme != "https" and not local)
        ):
            raise ValueError("ADMIN_ORIGIN must be an HTTPS origin or loopback HTTP")
        self.accounts = {
            name: secret.get_secret_value() for name, secret in config.admin_accounts.items()
        }
        for name, encoded in self.accounts.items():
            if not name.strip() or extract_parameters(encoded).type != Type.ID:
                raise ValueError("Each team account requires a name and an Argon2id hash")
        super().__init__(
            secret_key=secrets.token_urlsafe(48),
            session_cookie="radyab_admin",
            path="/admin",
            same_site="strict",
            https_only=not local,
            max_age=SESSION_SECONDS,
        )
        self.sessions: dict[str, float] = {}
        self.failures: dict[str, deque[float]] = {}
        self.login_lock = asyncio.Lock()

    def _verify(self, username: str, password: str) -> bool:
        # Spend the same password-verification cost for an unknown account.
        encoded = self.accounts.get(username, next(iter(self.accounts.values())))
        try:
            PasswordHasher().verify(encoded, password)
        except (VerificationError, InvalidHashError):
            return False
        return username in self.accounts

    async def login(self, request: Request) -> bool:
        form = await checked_form(request)
        username, password = form.get("username"), form.get("password")
        if not isinstance(username, str) or not isinstance(password, str):
            return False
        if not username or not password or len(username) > 128 or len(password) > 256:
            return False

        # Serialize memory-intensive verification. Unknown names share one bounded bucket.
        async with self.login_lock:
            now = monotonic()
            bucket = username if username in self.accounts else ""
            failures = self.failures.setdefault(bucket, deque())
            while failures and failures[0] <= now - 60:
                failures.popleft()
            if len(failures) >= 6:
                raise HTTPException(429, headers={"Retry-After": "60"})
            if not await run_in_threadpool(self._verify, username, password):
                failures.append(now)
                return False
            failures.clear()
            await self.logout(request)
            self.sessions = {key: end for key, end in self.sessions.items() if end > now}
            sid = secrets.token_urlsafe(32)
            self.sessions[sid] = now + SESSION_SECONDS
            request.session["sid"] = sid
            request.session["user_id"] = username
            request.session["csrf"] = secrets.token_urlsafe(32)
            return True

    async def logout(self, request: Request) -> bool:
        self.sessions.pop(request.session.get("sid"), None)
        request.session.clear()
        return False

    async def authenticate(self, request: Request) -> bool:
        sid = request.session.get("sid")
        if (
            not sid
            or self.sessions.get(sid, 0) <= monotonic()
            or request.session.get("user_id") not in self.accounts
        ):
            return False
        if request.method not in {"GET", "HEAD"}:
            await checked_form(request)
        return True
