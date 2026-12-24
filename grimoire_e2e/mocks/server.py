"""The HTTP server behind `MockServices`, and the routing between its sections."""
from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Optional
from urllib.parse import parse_qs, urlsplit

from .catalogue import AddonCatalogue
from .codex import CodexDB
from .oidc import OidcProvider
from .vtt import VirtualTabletop


@dataclass
class Recorded:
    """One request a mock service received."""

    method: str
    path: str
    query: dict[str, list[str]]
    headers: dict[str, str]
    body: bytes = b""

    def json(self) -> Any:
        return json.loads(self.body)

    def form(self) -> dict[str, str]:
        return {k: v[0] for k, v in parse_qs(self.body.decode()).items()}


@dataclass
class Reply:
    status: int = 200
    body: bytes = b""
    content_type: str = "application/json"
    headers: dict[str, str] = field(default_factory=dict)


def as_reply(value: Any) -> Reply:
    """What a section returned, as a reply: JSON data, text, bytes, or a Reply."""
    if isinstance(value, Reply):
        return value
    if value is None:
        return Reply(404, b'{"error": "Not found"}')
    if isinstance(value, bytes):
        return Reply(body=value, content_type="application/octet-stream")
    if isinstance(value, str):
        return Reply(body=value.encode(), content_type="text/html; charset=utf-8")
    if isinstance(value, tuple):
        status, data = value
        return Reply(status, json.dumps(data).encode())
    return Reply(body=json.dumps(value).encode())


class MockServices:
    def __init__(self) -> None:
        self.requests: list[Recorded] = []
        #: Real hosts the server under test tried to reach.
        self.refused: list[str] = []
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self._server.daemon_threads = True
        self.origin = f"http://127.0.0.1:{self._server.server_address[1]}"

        self.addons = AddonCatalogue()
        self.codex = CodexDB(self.url("/codex"))
        self.oidc = OidcProvider(self.url("/oidc"))
        self.vtt = VirtualTabletop()
        self._sections = {
            "addons": self.addons,
            "codex": self.codex,
            "oidc": self.oidc,
            "vtt": self.vtt,
        }
        #: Made-up hosts reached through the proxy, and the section answering.
        self._hosts = {"catalogue.e2e.test": self.addons.source}

    def url(self, path: str = "") -> str:
        return f"{self.origin}{path}"

    def start(self) -> "MockServices":
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def received(self, prefix: str, method: Optional[str] = None) -> list[Recorded]:
        """Recorded requests whose path starts with `prefix`, oldest first."""
        return [
            r
            for r in list(self.requests)
            if r.path.startswith(prefix) and method in (None, r.method)
        ]

    def _answer(self, raw_url: str, request: Recorded) -> Reply:
        host = urlsplit(raw_url).hostname
        if host and not raw_url.startswith(self.origin):
            handler = self._hosts.get(host)
            if handler is None:
                self.refused.append(host)
                return Reply(502, b'{"error": "The e2e proxy does not reach the internet"}')
            return as_reply(handler(request))
        self.requests.append(request)
        section, _, rest = request.path.lstrip("/").partition("/")
        service = self._sections.get(section)
        if service is None:
            return as_reply(None)
        return as_reply(service.handle(request, "/" + rest))

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        services = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def _respond(self) -> None:
                parts = urlsplit(self.path)
                length = int(self.headers.get("Content-Length") or 0)
                request = Recorded(
                    method=self.command,
                    path=parts.path,
                    query=parse_qs(parts.query),
                    headers={k.lower(): v for k, v in self.headers.items()},
                    body=self.rfile.read(length),
                )
                reply = services._answer(self.path, request)
                self.send_response(reply.status)
                self.send_header("Content-Type", reply.content_type)
                self.send_header("Content-Length", str(len(reply.body)))
                for name, value in reply.headers.items():
                    self.send_header(name, value)
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(reply.body)

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = _respond

            def do_CONNECT(self) -> None:
                """An https:// request through the proxy, which never succeeds."""
                services.refused.append(self.path.rsplit(":", 1)[0])
                self.send_error(502, "The e2e proxy does not reach the internet")

            def log_message(self, *args: Any) -> None:
                pass

        return Handler
