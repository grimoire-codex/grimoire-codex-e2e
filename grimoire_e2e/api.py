"""Thin HTTP client for the Grimoire API.

Used for *setup and teardown only* — creating the accounts and fixtures a test
needs, and cleaning them up afterwards. Assertions belong in the browser: if a
test verifies behaviour through this client it is no longer an E2E test.
"""
from __future__ import annotations

import mimetypes
import pathlib
import time
import uuid
from typing import Any, Callable, Iterator, Optional

import requests
from urllib3.exceptions import ProtocolError

from .config import Settings


class ApiError(RuntimeError):
    """A non-2xx response from the API."""

    def __init__(self, method: str, path: str, status: int, body: str) -> None:
        super().__init__(f"{method} {path} -> {status}: {body[:500]}")
        self.status = status
        self.body = body


#: Endpoints a 401 from means "wrong credentials", not "token expired" — and
#: retrying them would recurse through `login`.
_NO_REAUTH = frozenset({"/auth/login", "/auth/setup"})


def _was_dropped(error: requests.ConnectionError) -> bool:
    """Whether the server closed the connection before answering.

    Not a refusal, which is what a server that has gone away gives.
    """
    return bool(error.args) and isinstance(error.args[0], ProtocolError)


class ReadOnlyServer(RuntimeError):
    """A test tried to change a server it was only allowed to read."""


class ApiClient:
    """Authenticated (or anonymous) access to `/api`."""

    def __init__(
        self,
        settings: Settings,
        token: Optional[str] = None,
        credentials: Optional[tuple[str, str]] = None,
    ) -> None:
        self._settings = settings
        self._session = requests.Session()
        self.token = token
        #: Username/password to mint a fresh token with when this one expires.
        #: Access tokens live 30 minutes by default, which a full seed-and-index
        #: run or a long suite outlasts.
        self._credentials = credentials

    @property
    def cookies(self) -> requests.cookies.RequestsCookieJar:
        """The session cookies this client's sign-in was given."""
        return self._session.cookies

    # -- plumbing ---------------------------------------------------------

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        # The last line of defence for a real server: tests that write are skipped
        # there, and one that forgot to say it writes is stopped here.
        if method != "GET" and path not in _NO_REAUTH and not self._settings.allow_destructive:
            raise ReadOnlyServer(
                f"{method} {path} would change {self._settings.base_url}, which may only be read. "
                "The test needs the `destructive` fixture."
            )
        url = f"{self._settings.api_url}{path}"
        headers = dict(kwargs.pop("headers", {}))
        # Ordinary calls get the short default; an upload of a large rulebook
        # passes its own budget.
        timeout = kwargs.pop("timeout", self._settings.timeout)

        def send() -> requests.Response:
            if self.token:
                headers["Authorization"] = f"Bearer {self.token}"
            return self._session.request(method, url, headers=headers, timeout=timeout, **kwargs)

        try:
            resp = send()
        except requests.ConnectionError as error:
            # A server closes a connection left idle, and a request sent down it
            # at that moment is lost. Asked again once, on a new connection, and
            # only for a read: a write may have been carried out already.
            if method != "GET" or not _was_dropped(error):
                raise
            resp = send()
        if resp.status_code == 429 and path in _NO_REAUTH:
            resp = self._wait_out_rate_limit(resp, send)
        if resp.status_code == 401 and self._credentials and path not in _NO_REAUTH:
            # Expired token: log in again and retry once. A streamed upload body
            # re-reads its file on each iteration, so the retry resends it whole.
            self.login(*self._credentials)
            resp = send()
        if not resp.ok:
            raise ApiError(method, path, resp.status_code, resp.text)
        if resp.status_code == 204 or not resp.content:
            return None
        try:
            return resp.json()
        except ValueError:
            # The server's catch-all serves index.html for unknown paths, so a
            # typo'd or removed endpoint arrives here as a 200 of HTML rather
            # than a 404. Say that plainly instead of surfacing a JSON decode
            # error from deep in requests.
            raise ApiError(
                method,
                path,
                resp.status_code,
                "expected JSON but got "
                f"{resp.headers.get('content-type', 'unknown')} — "
                "does this endpoint exist?",
            ) from None

    #: How long to keep retrying a rate-limited login before giving up — a
    #: little over the server's one-minute window.
    RATE_LIMIT_BUDGET = 75

    def _wait_out_rate_limit(
        self, resp: requests.Response, send: "Callable[[], requests.Response]"
    ) -> requests.Response:
        """Retry an auth request the server rate-limited, until the window opens.

        The auth endpoints allow 10 requests a minute by default. Tests that
        sign in as a fresh throwaway player each burn one, so a long run hits
        the limit; that is a property of the server, not a failure of the test.
        This is the one deliberate sleep in the suite: it waits on a server
        quota, not on the UI. Raising AUTH_RATE_LIMIT on the target avoids it.
        """
        deadline = time.monotonic() + self.RATE_LIMIT_BUDGET
        while resp.status_code == 429 and time.monotonic() < deadline:
            retry_after = resp.headers.get("Retry-After", "")
            pause = float(retry_after) if retry_after.isdigit() else 5.0
            time.sleep(min(pause, max(0.0, deadline - time.monotonic())))
            resp = send()
        return resp

    def get(self, path: str, **kwargs: Any) -> Any:
        return self._request("GET", path, **kwargs)

    def post(self, path: str, **kwargs: Any) -> Any:
        return self._request("POST", path, **kwargs)

    def patch(self, path: str, **kwargs: Any) -> Any:
        return self._request("PATCH", path, **kwargs)

    def put(self, path: str, **kwargs: Any) -> Any:
        return self._request("PUT", path, **kwargs)

    def delete(self, path: str, **kwargs: Any) -> Any:
        return self._request("DELETE", path, **kwargs)

    # -- auth -------------------------------------------------------------

    def is_initialized(self) -> bool:
        """Whether the instance already has at least one user."""
        status = self.get("/auth/status")
        return bool(status.get("initialized"))

    def setup_admin(self, username: str, password: str) -> dict:
        """First-run admin creation. Only valid when no users exist yet."""
        return self.post("/auth/setup", json={"username": username, "password": password})

    def login(self, username: str, password: str) -> dict:
        data = self.post("/auth/login", json={"username": username, "password": password})
        self.token = data["token"]
        self._credentials = (username, password)
        return data

    def me(self) -> dict:
        return self.get("/auth/me")

    # -- users ------------------------------------------------------------

    def list_users(self) -> list[dict]:
        return self.get("/users")

    def create_user(self, username: str, password: str, role: str = "player", **extra: Any) -> dict:
        payload = {"username": username, "password": password, "role": role, **extra}
        return self.post("/users", json=payload)

    def delete_user(self, user_id: str) -> None:
        self.delete(f"/users/{user_id}")

    def find_user(self, username: str) -> Optional[dict]:
        return next((u for u in self.list_users() if u.get("username") == username), None)

    def ensure_user(self, username: str, password: str, role: str = "player") -> dict:
        """Create the user, or reset it to a known state if it already exists.

        Re-runs of the suite must not fail on leftovers from a previous run, and
        a stale password would break login, so an existing account is deleted
        and recreated rather than reused as-is.
        """
        existing = self.find_user(username)
        if existing:
            self.delete_user(existing["id"])
        return self.create_user(username, password, role=role)

    # -- library ----------------------------------------------------------

    def list_systems(self, include_children: bool = False) -> list[dict]:
        """Top-level systems; with `include_children`, containers' children too."""
        params = {"include_children": "true"} if include_children else None
        return self.get("/systems", params=params)

    def get_system(self, system_id: str) -> dict:
        return self.get(f"/systems/{system_id}")

    def update_system(self, system_id: str, **fields: Any) -> dict:
        return self.patch(f"/systems/{system_id}", json=fields)

    # -- favorites --------------------------------------------------------

    def add_favorite(self, item_type: str, item_id: str) -> Any:
        return self.post("/favorites", json={"item_type": item_type, "item_id": item_id})

    def remove_favorite(self, item_type: str, item_id: str) -> None:
        try:
            self.delete(f"/favorites/{item_type}/{item_id}")
        except ApiError as exc:
            if exc.status != 404:
                raise

    # -- tags -------------------------------------------------------------

    def list_tags(self) -> list[dict]:
        return self.get("/tags")["tags"]

    def delete_tag(self, internal: str) -> None:
        """Remove a tag from the vocabulary (and from everything carrying it)."""
        try:
            self.delete(f"/tags/{internal}")
        except ApiError as exc:
            if exc.status != 404:
                raise

    # -- saved filters ----------------------------------------------------

    def list_saved_filters(self, scope: str) -> list[dict]:
        """A scope's presets — the endpoint wraps them as `{filters: [...]}`."""
        return self.get("/saved-filters", params={"scope": scope})["filters"]

    def delete_saved_filter(self, filter_id: str) -> None:
        self.delete(f"/saved-filters/{filter_id}")

    def list_books(self, **params: Any) -> list[dict]:
        """The books themselves — `/books` wraps them as `{total, books}`."""
        data = self.get("/books", params=params or None)
        return data["books"] if isinstance(data, dict) else data

    # -- library files ----------------------------------------------------

    def browse(self, path: str = "") -> dict:
        """List one library folder. Also reports whether the tree is writable."""
        return self.get("/files/browse", params={"path": path})

    def library_writable(self) -> bool:
        """Whether the library accepts writes.

        A real deployment may mount its library read-only, in which case
        seeding has to be skipped rather than attempted.
        """
        return bool(self.browse("").get("writable"))

    def create_folder(
        self,
        parent: str,
        name: str,
        container_kind: str = "",
        nsfw: bool = False,
        frames_container: bool = False,
    ) -> Any:
        """Create one library folder, writing its marker files.

        `container_kind` is only valid on a folder standing where a game system
        belongs under `books/`, and `frames_container` only under `tokens/` —
        the server rejects either anywhere else. An existing folder is a 409.
        """
        return self.post(
            "/files/folder",
            json={
                "parent": parent,
                "name": name,
                "container_kind": container_kind,
                "nsfw": nsfw,
                "frames_container": frames_container,
            },
        )

    def set_folder_markers(self, path: str, **markers: Any) -> Any:
        """Set or clear an existing folder's container / NSFW / frame markers."""
        return self._request("PUT", "/files/folder/markers", json={"path": path, **markers})

    def upload_file(
        self,
        destination: str,
        source: pathlib.Path,
        relative_dir: str = "",
        on_conflict: str = "skip",
        timeout: int = 3600,
    ) -> Any:
        """Upload one file from disk into a library folder, streaming it.

        Admin-only, and deliberately one file per request on the server side.
        The body is streamed rather than built in memory: library files run to
        hundreds of megabytes. `skip` (a 409 when the name is taken) is the
        default here because seeding has to be safe to re-run; the server's own
        default, `rename`, would pile up `name (2).pdf` copies instead.
        """
        body = _MultipartFile(
            fields={
                "destination": destination,
                "relative_dir": relative_dir,
                "on_conflict": on_conflict,
            },
            name="file",
            source=source,
        )
        return self._request(
            "POST",
            "/files/upload",
            data=body,
            headers={"Content-Type": body.content_type},
            timeout=timeout,
        )

    # -- add-ons ----------------------------------------------------------

    def use_addon_catalogue(self, index_url: str) -> None:
        """Browse add-ons, themes, sheets, packs and screens from this index."""
        self.patch("/addons/settings", json={"index_urls": [index_url]})
        self.post("/addons/refresh")

    # -- scanning ---------------------------------------------------------

    def rescan(self, timeout: int = 180, **body: Any) -> None:
        """Scan the library, and return once that scan has read it.

        The server only promises to try. It does nothing if a scan is running,
        which may be the folder watcher's and past the file that matters here, and
        it may not have started when its status is next looked at. What it logs is
        the only sure sign, so read that. Follow with `wait_for_scan`, as books are
        still being indexed.
        """
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            seen = self.get("/logs", params={"limit": 1})["max_seq"]
            started = self.post("/rescan", json=body or None)["status"] == "scan_started"
            asked = time.monotonic()
            while started and time.monotonic() < deadline:
                lines = self.get("/logs", params={"after_seq": seen, "limit": 1000})["entries"]
                said = " ".join(line["message"] for line in lines)
                if "ignoring this request" in said:
                    break
                # Its beginning too: another scan's end may come just after `seen`.
                if "Scan finished" in said.partition("Scanning your library for new")[2]:
                    return
                if time.monotonic() - asked > 10 and not self.scan_status().get("running"):
                    # A server with several workers logs in each of them.
                    return
                time.sleep(0.1)
            self.wait_for_scan()
            time.sleep(0.1)
        raise TimeoutError(f"no library scan of its own within {timeout}s")

    def scan_status(self) -> dict:
        return self.get("/scan-status")

    def wait_for_scan(self, timeout: int = 180) -> dict:
        """Block until no scan is running, or `timeout` seconds elapse."""
        deadline = time.monotonic() + timeout
        status: dict = {}
        while time.monotonic() < deadline:
            status = self.scan_status()
            if not status.get("running"):
                return status
            time.sleep(1)
        raise TimeoutError(f"library scan still running after {timeout}s: {status}")

    def health(self) -> Any:
        return self.get("/health")


def admin_client(settings: Settings) -> ApiClient:
    """An API client authenticated as the suite's admin account.

    Bootstraps the account on a fresh instance via first-run setup; otherwise
    logs in with the configured credentials.
    """
    client = ApiClient(settings, credentials=(settings.admin_username, settings.admin_password))
    if not client.is_initialized():
        data = client.setup_admin(settings.admin_username, settings.admin_password)
        client.token = data["token"]
        return client
    client.login(settings.admin_username, settings.admin_password)
    return client


class _MultipartFile:
    """A `multipart/form-data` body that streams one file from disk.

    `requests` builds `files=` uploads entirely in memory, which for a library
    of 800 MB rulebooks means 800 MB of RAM per in-flight upload. Handing it an
    iterable with a `__len__` instead makes it send a Content-Length and stream
    the chunks as they are read.
    """

    CHUNK = 1024 * 1024

    def __init__(self, fields: dict[str, str], name: str, source: pathlib.Path) -> None:
        self._source = source
        boundary = uuid.uuid4().hex
        self.content_type = f"multipart/form-data; boundary={boundary}"
        mime = mimetypes.guess_type(source.name)[0] or "application/octet-stream"
        # The filename is sent RFC 7578-style: quoted, with quotes and
        # backslashes escaped. Starlette decodes the header as UTF-8, so
        # non-ASCII names arrive intact.
        quoted = source.name.replace("\\", "\\\\").replace('"', '\\"')
        head = "".join(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'
            for key, value in fields.items()
        )
        head += (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{name}"; filename="{quoted}"\r\n'
            f"Content-Type: {mime}\r\n\r\n"
        )
        self._head = head.encode("utf-8")
        self._tail = f"\r\n--{boundary}--\r\n".encode("ascii")

    def __len__(self) -> int:
        return len(self._head) + self._source.stat().st_size + len(self._tail)

    def __iter__(self) -> Iterator[bytes]:
        yield self._head
        with self._source.open("rb") as fh:
            while chunk := fh.read(self.CHUNK):
                yield chunk
        yield self._tail
