"""Zero-dependency synchronous ASGI test client for FastAPI/Starlette applications."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from http.cookies import SimpleCookie
from typing import Any
from urllib.parse import urlencode, urlsplit


@dataclass
class ASGIResponse:
    """HTTP response captured from a direct ASGI invocation."""

    status_code: int
    headers: dict[str, str]
    raw_headers: list[tuple[str, str]]
    body: bytes
    cookies: dict[str, str] = field(default_factory=dict)

    @property
    def text(self) -> str:
        """Decode response body as UTF-8 text."""
        return self.body.decode("utf-8", errors="replace")

    def json(self) -> Any:
        """Parse response body as JSON."""
        return json.loads(self.body.decode("utf-8"))


class ASGITestClient:
    """Lightweight synchronous test client with persistent cookie jar and redirect handling."""

    def __init__(self, app: Any, *, base_host: str = "testserver", scheme: str = "http") -> None:
        self.app = app
        self.base_host = base_host
        self.scheme = scheme
        self.cookies: dict[str, str] = {}

    def clear_cookies(self) -> None:
        """Clear all stored client cookies."""
        self.cookies.clear()

    def request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: Any = None,
        data: dict[str, Any] | list[tuple[str, Any]] | None = None,
        headers: dict[str, str] | None = None,
        follow_redirects: bool = False,
        max_redirects: int = 5,
    ) -> ASGIResponse:
        """Execute an HTTP request against the ASGI app."""
        split = urlsplit(url)
        path = split.path or "/"
        query_str = split.query
        if params:
            extra_q = urlencode([(k, v) for k, v in params.items() if v is not None], doseq=True)
            query_str = f"{query_str}&{extra_q}" if query_str and extra_q else (query_str or extra_q)

        body_bytes = b""
        req_headers: dict[str, str] = {
            "host": self.base_host,
            "user-agent": "LabLedgerTestClient/1.0",
        }
        if json_body is not None:
            body_bytes = json.dumps(json_body).encode("utf-8")
            req_headers["content-type"] = "application/json"
        elif data is not None:
            body_bytes = urlencode(data, doseq=True).encode("utf-8")
            req_headers["content-type"] = "application/x-www-form-urlencoded"

        if headers:
            for k, v in headers.items():
                req_headers[k.lower()] = v

        # Default same-origin Origin header for unsafe requests unless caller overrides or omits explicitly
        if method.upper() not in {"GET", "HEAD", "OPTIONS"} and "origin" not in req_headers and "x-omit-origin" not in req_headers:
            req_headers["origin"] = f"{self.scheme}://{self.base_host}"
        req_headers.pop("x-omit-origin", None)

        if self.cookies and "cookie" not in req_headers:
            req_headers["cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())

        raw_req_headers = [(k.encode("latin-1"), v.encode("latin-1")) for k, v in req_headers.items()]

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method.upper(),
            "scheme": self.scheme,
            "path": path,
            "raw_path": path.encode("utf-8"),
            "query_string": query_str.encode("utf-8"),
            "root_path": "",
            "headers": raw_req_headers,
            "client": ("127.0.0.1", 50000),
            "server": (self.base_host, 80 if self.scheme == "http" else 443),
        }

        resp = asyncio.run(self._call_asgi(scope, body_bytes))

        # Update cookie jar from Set-Cookie headers
        for header_name, header_val in resp.raw_headers:
            if header_name.lower() == "set-cookie":
                jar = SimpleCookie()
                jar.load(header_val)
                for name, morsel in jar.items():
                    max_age = morsel.get("max-age")
                    if morsel.value == "" or max_age == "0":
                        self.cookies.pop(name, None)
                    else:
                        self.cookies[name] = morsel.value
                        resp.cookies[name] = morsel.value

        if follow_redirects and resp.status_code in {301, 302, 303, 307, 308} and max_redirects > 0:
            location = resp.headers.get("location")
            if location:
                next_method = "GET" if resp.status_code in {301, 302, 303} else method
                return self.request(
                    next_method,
                    location,
                    follow_redirects=True,
                    max_redirects=max_redirects - 1,
                )

        return resp

    async def _call_asgi(self, scope: dict[str, Any], body_bytes: bytes) -> ASGIResponse:
        sent_body = False
        status_code = 500
        raw_headers: list[tuple[str, str]] = []
        chunks: list[bytes] = []

        async def receive() -> dict[str, Any]:
            nonlocal sent_body
            if not sent_body:
                sent_body = True
                return {"type": "http.request", "body": body_bytes, "more_body": False}
            return {"type": "http.disconnect"}

        async def send(message: dict[str, Any]) -> None:
            nonlocal status_code, raw_headers
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
                raw_headers = [
                    (k.decode("latin-1"), v.decode("latin-1"))
                    for k, v in message.get("headers", [])
                ]
            elif message["type"] == "http.response.body":
                chunks.append(message.get("body", b""))

        await self.app(scope, receive, send)
        headers_dict = {k.lower(): v for k, v in raw_headers}
        return ASGIResponse(
            status_code=status_code,
            headers=headers_dict,
            raw_headers=raw_headers,
            body=b"".join(chunks),
        )

    def get(self, url: str, **kwargs: Any) -> ASGIResponse:
        """Send an HTTP GET request."""
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> ASGIResponse:
        """Send an HTTP POST request."""
        return self.request("POST", url, **kwargs)

    def patch(self, url: str, **kwargs: Any) -> ASGIResponse:
        """Send an HTTP PATCH request."""
        return self.request("PATCH", url, **kwargs)

    def put(self, url: str, **kwargs: Any) -> ASGIResponse:
        """Send an HTTP PUT request."""
        return self.request("PUT", url, **kwargs)

    def delete(self, url: str, **kwargs: Any) -> ASGIResponse:
        """Send an HTTP DELETE request."""
        return self.request("DELETE", url, **kwargs)
