"""Minimal synchronous ASGI test client (no httpx dependency) with a cookie jar."""
from __future__ import annotations

import asyncio
import json as _json
import urllib.parse
from http.cookies import SimpleCookie
from typing import Any, Dict, List, Optional, Tuple


class TestResponse:
    def __init__(self, status: int, headers: List[Tuple[bytes, bytes]], body: bytes):
        self.status_code = status
        self.raw_headers = headers
        self.headers = {k.decode().lower(): v.decode() for k, v in headers}
        self.content = body

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", "replace")

    def json(self) -> Any:
        return _json.loads(self.content or b"null")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<TestResponse {self.status_code} {self.text[:200]}>"


class ASGITestClient:
    def __init__(self, app):
        self.app = app
        self.cookies: Dict[str, str] = {}
        self.token: Optional[str] = None

    def request(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        data: Optional[bytes] = None,
        headers: Optional[Dict[str, str]] = None,
        params: Optional[Dict[str, Any]] = None,
        files: Optional[Dict[str, Tuple[str, bytes, str]]] = None,
        form: Optional[Dict[str, str]] = None,
    ) -> TestResponse:
        hdrs: Dict[str, str] = {"host": "testserver", "user-agent": "careerbunker-tests"}
        body = b""
        if json is not None:
            body = _json.dumps(json).encode()
            hdrs["content-type"] = "application/json"
        elif files or form:
            boundary = "----cbtestboundary7MA4YWxkTrZu0gW"
            parts: List[bytes] = []
            for name, value in (form or {}).items():
                parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
            for name, (filename, content, ctype) in (files or {}).items():
                parts.append(
                    f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\nContent-Type: {ctype}\r\n\r\n'.encode()
                    + content
                    + b"\r\n"
                )
            parts.append(f"--{boundary}--\r\n".encode())
            body = b"".join(parts)
            hdrs["content-type"] = f"multipart/form-data; boundary={boundary}"
        elif data is not None:
            body = data
        if self.token:
            hdrs["authorization"] = f"Bearer {self.token}"
        if self.cookies:
            hdrs["cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        if headers:
            hdrs.update({k.lower(): v for k, v in headers.items()})
        hdrs["content-length"] = str(len(body))
        query = urllib.parse.urlencode(params or {}, doseq=True)
        if "?" in path:
            path, q2 = path.split("?", 1)
            query = f"{q2}&{query}" if query else q2
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method.upper(),
            "scheme": "http",
            "path": urllib.parse.unquote(path),
            "raw_path": path.encode(),
            "query_string": query.encode(),
            "root_path": "",
            "headers": [(k.encode(), v.encode()) for k, v in hdrs.items()],
            "client": ("127.0.0.1", 50000),
            "server": ("testserver", 80),
        }
        result: Dict[str, Any] = {"status": 500, "headers": [], "body": b""}
        sent = {"done": False}

        async def receive():
            if not sent["done"]:
                sent["done"] = True
                return {"type": "http.request", "body": body, "more_body": False}
            await asyncio.sleep(0.01)
            return {"type": "http.disconnect"}

        async def send(message):
            if message["type"] == "http.response.start":
                result["status"] = message["status"]
                result["headers"] = message.get("headers", [])
            elif message["type"] == "http.response.body":
                result["body"] += message.get("body", b"")

        asyncio.run(self.app(scope, receive, send))
        resp = TestResponse(result["status"], result["headers"], result["body"])
        for k, v in resp.raw_headers:
            if k.decode().lower() == "set-cookie":
                c = SimpleCookie()
                c.load(v.decode())
                for name, morsel in c.items():
                    if morsel["max-age"] == "0" or (morsel.value in ("", '""')):
                        self.cookies.pop(name, None)
                    else:
                        self.cookies[name] = morsel.value
        return resp

    def get(self, path: str, **kw) -> TestResponse:
        return self.request("GET", path, **kw)

    def post(self, path: str, **kw) -> TestResponse:
        return self.request("POST", path, **kw)

    def put(self, path: str, **kw) -> TestResponse:
        return self.request("PUT", path, **kw)

    def patch(self, path: str, **kw) -> TestResponse:
        return self.request("PATCH", path, **kw)

    def delete(self, path: str, **kw) -> TestResponse:
        return self.request("DELETE", path, **kw)
