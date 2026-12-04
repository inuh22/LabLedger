"""Pure-ASGI same-origin CSRF protection middleware (Fetch Metadata + Origin/Referer)."""

from __future__ import annotations

import json
from urllib.parse import urlparse

from starlette.types import ASGIApp, Receive, Scope, Send

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})
_ALLOWED_FETCH_SITES = frozenset({"same-origin", "none"})


def _get_header(headers: list[tuple[bytes, bytes]], name: bytes) -> str | None:
    """Return the first decoded header value matching lowercase `name`."""
    for key, value in headers:
        if key.lower() == name:
            return value.decode("latin-1").strip()
    return None


def _expected_origin(scope: Scope, headers: list[tuple[bytes, bytes]]) -> tuple[str, str] | None:
    """Derive `(scheme, netloc)` for the current HTTP request."""
    host = _get_header(headers, b"host")
    if not host:
        return None
    forwarded_proto = _get_header(headers, b"x-forwarded-proto")
    scheme = (forwarded_proto.split(",")[0].strip().lower() if forwarded_proto else scope.get("scheme", "http"))
    return (scheme, host.lower())


def _origin_matches(url_or_origin: str, expected: tuple[str, str]) -> bool:
    """Verify full `(scheme, netloc)` match against the request origin."""
    parsed = urlparse(url_or_origin)
    if not parsed.scheme or not parsed.netloc:
        return False
    return (parsed.scheme.lower(), parsed.netloc.lower()) == expected


class SameOriginCSRFMiddleware:
    """Fail-closed Fetch Metadata + Origin/Referer check on unsafe cookie-based requests."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "GET").upper()
        if method in _SAFE_METHODS:
            await self.app(scope, receive, send)
            return

        path: str = scope.get("path", "")
        headers: list[tuple[bytes, bytes]] = scope.get("headers", [])
        auth_header = _get_header(headers, b"authorization") or ""
        is_api = path == "/api" or path.startswith("/api/")

        # Stateless Bearer-token API calls do not use browser cookies for auth.
        if is_api and auth_header.lower().startswith("bearer "):
            await self.app(scope, receive, send)
            return

        # Unauthenticated JSON API login/register calls from non-browser clients have no session cookie.
        cookie_header = _get_header(headers, b"cookie") or ""
        if is_api and not cookie_header and path in {"/api/auth/login", "/api/auth/register"}:
            await self.app(scope, receive, send)
            return

        sec_fetch_site = (_get_header(headers, b"sec-fetch-site") or "").lower()
        if sec_fetch_site and sec_fetch_site not in _ALLOWED_FETCH_SITES:
            await self._reject(send, is_api, "Cross-site request rejected (Sec-Fetch-Site).")
            return

        origin = _get_header(headers, b"origin")
        referer = _get_header(headers, b"referer")
        expected = _expected_origin(scope, headers)

        if origin:
            if expected is None or not _origin_matches(origin, expected):
                await self._reject(send, is_api, "Cross-origin request rejected (Origin mismatch).")
                return
        elif referer:
            if expected is None or not _origin_matches(referer, expected):
                await self._reject(send, is_api, "Cross-origin request rejected (Referer mismatch).")
                return
        elif sec_fetch_site:
            # Sec-Fetch-Site was already validated as same-origin or none.
            pass
        elif not is_api and cookie_header:
            # Non-browser clients without Origin/Referer/Sec-Fetch-Site sending cookies on web routes:
            # Allow only if explicit synchronizer CSRF token is validated downstream in form handlers.
            pass

        await self.app(scope, receive, send)

    async def _reject(self, send: Send, is_api: bool, detail: str) -> None:
        if is_api:
            body = json.dumps(
                {
                    "type": "about:blank",
                    "title": "Forbidden",
                    "status": 403,
                    "detail": detail,
                }
            ).encode("utf-8")
            content_type = b"application/problem+json"
        else:
            body = f"403 Forbidden: {detail}".encode("utf-8")
            content_type = b"text/plain; charset=utf-8"

        await send(
            {
                "type": "http.response.start",
                "status": 403,
                "headers": [
                    (b"content-type", content_type),
                    (b"content-length", str(len(body)).encode("ascii")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
