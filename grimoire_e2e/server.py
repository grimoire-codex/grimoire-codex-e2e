"""Throwaway Grimoire servers, run from a checkout of the app.

This is what makes the suite runnable against anyone's own code: point
`GRIMOIRE_REPO` at a checkout and every pytest worker gets a server of its own,
with its own database and a copy of the generated library. Nothing is shared
between workers, so a test may change a server-wide setting without upsetting
a test running beside it.

The library is written and scanned once per run (`prepare_template`); each
worker then copies the finished result. Paths are given to Grimoire relative to
the server's working directory, so the database a copy starts from is still
right in its new home.
"""
from __future__ import annotations

import contextlib
import os
import pathlib
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import time
from typing import Iterator, Optional

import requests

from .api import ApiClient, admin_client
from .config import Settings
from .mockdata import build_library
from .mocks import MockServices

#: Codex token the mock service accepts; its presence turns the feature on.
CODEX_TOKEN = "cdx_e2e_token"

_BOOT_TIMEOUT = 90


class ServerError(RuntimeError):
    """The app under test could not be started."""


def app_repo() -> pathlib.Path:
    """The Grimoire checkout to run: `GRIMOIRE_REPO`, or one beside this repo."""
    here = pathlib.Path(__file__).resolve().parent.parent
    repo = pathlib.Path(os.environ.get("GRIMOIRE_REPO") or here.parent / "grimoire").expanduser()
    if not (repo / "backend" / "main.py").is_file():
        raise ServerError(
            f"no Grimoire checkout at {repo}. Set GRIMOIRE_REPO to one, or test a server that "
            "is already running with --base-url."
        )
    return repo.resolve()


def app_python(repo: pathlib.Path) -> str:
    """The interpreter with the backend's dependencies.

    `GRIMOIRE_PYTHON`, else a virtualenv inside the checkout, else this one.
    """
    explicit = os.environ.get("GRIMOIRE_PYTHON")
    if explicit:
        return explicit
    for venv in (".venv", "venv"):
        for relative in ("bin/python", "Scripts/python.exe"):
            candidate = repo / venv / relative
            if candidate.is_file():
                return str(candidate)
    return sys.executable


def check_frontend(repo: pathlib.Path, build: bool = False) -> Optional[str]:
    """Make sure there is a built frontend to serve; return a warning if it is stale."""
    frontend = repo / "frontend"
    index = frontend / "dist" / "index.html"
    if build:
        npm = shutil.which("npm")
        if npm is None:
            raise ServerError("--build needs npm on PATH")
        if not (frontend / "node_modules").is_dir():
            subprocess.run([npm, "ci"], cwd=frontend, check=True)
        subprocess.run([npm, "run", "build"], cwd=frontend, check=True)
    if not index.is_file():
        raise ServerError(
            f"{index} is missing: the backend serves the built frontend. "
            "Run pytest with --build, or build it with `npm run build` in frontend/."
        )
    built = index.stat().st_mtime
    newer = next(
        (
            p
            for p in (frontend / "src").rglob("*")
            if p.is_file()
            and p.stat().st_mtime > built
            and ".test." not in p.name
            and "node_modules" not in p.parts
        ),
        None,
    )
    if newer is None:
        return None
    return (
        f"{newer.relative_to(repo)} is newer than frontend/dist, so these tests are running "
        "against an old build. Run with --build to rebuild it."
    )


#: Where the copy of the app a run is testing lives, once there is one.
_SNAPSHOT = "GRIMOIRE_E2E_APP"


def snapshot_app(repo: pathlib.Path, target: pathlib.Path) -> None:
    """Copy the runnable part of the checkout, and run servers from the copy.

    A run takes a while, and people keep working: without this, a rebuild or a
    half-finished edit in the checkout fails whichever tests are on just then.
    """
    # Compiled files are kept, or every server start would compile the backend.
    shutil.copytree(
        repo / "backend", target / "backend", ignore=shutil.ignore_patterns("tests", ".*")
    )
    shutil.copytree(repo / "frontend" / "dist", target / "frontend" / "dist")
    for item in repo.iterdir():
        # VERSION, CHANGELOG.md, alembic.ini. Never dotfiles: a .env is private.
        if item.is_file() and not item.name.startswith("."):
            shutil.copy2(item, target / item.name)
    os.environ[_SNAPSHOT] = str(target)


def _app_dir() -> pathlib.Path:
    """The code to run: this run's snapshot, or the checkout itself."""
    snapshot = os.environ.get(_SNAPSHOT)
    return pathlib.Path(snapshot) if snapshot else app_repo()


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class GrimoireServer:
    """One running backend, with its working directory and log."""

    def __init__(
        self,
        workdir: pathlib.Path,
        mocks: Optional[MockServices] = None,
        env: Optional[dict[str, str]] = None,
    ) -> None:
        self.workdir = workdir
        self.mocks = mocks
        self.port = _free_port()
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.log = workdir / "server.log"
        self._extra_env = env or {}
        self._process: Optional[subprocess.Popen] = None

    @property
    def library(self) -> pathlib.Path:
        return self.workdir / "library"

    def _environment(self) -> dict[str, str]:
        # A clean slate rather than the caller's environment: a DATABASE_URL or
        # OIDC_* exported in someone's shell must not reach the test server.
        env = {
            k: v
            for k, v in os.environ.items()
            if k in ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "SYSTEMROOT", "TEMP", "TMP")
        }
        env.update(
            PYTHONPATH=str(_app_dir()),
            PYTHONDONTWRITEBYTECODE="1",
            DATA_PATH="./data",
            LIBRARY_PATH="./library",
            BASE_URL=self.base_url,
            LOG_LEVEL="info",
            TZ="UTC",
            # The suite signs in far more often than a person would.
            RATE_LIMIT_ENABLED="false",
            DISABLE_VERSION_CHECKING="true",
            OCR_ENABLED="false",
            OPDS_ENABLED="true",
        )
        if self.mocks:
            env.update(
                GRIMOIRE_CODEX_DB_API_TOKEN=CODEX_TOKEN,
                GRIMOIRE_CODEX_DB_URL=self.mocks.url("/codex"),
                # Everything else the server might reach for goes through the
                # mock, which answers for `*.e2e.test` and refuses the rest, so
                # a run never touches the internet.
                HTTP_PROXY=self.mocks.origin,
                HTTPS_PROXY=self.mocks.origin,
                NO_PROXY="127.0.0.1,localhost",
            )
        env.update(self._extra_env)
        return env

    def start(self) -> "GrimoireServer":
        (self.workdir / "data").mkdir(parents=True, exist_ok=True)
        self.library.mkdir(parents=True, exist_ok=True)
        app = _app_dir()
        with self.log.open("ab") as log:
            self._process = subprocess.Popen(
                [
                    app_python(app_repo()), "-m", "uvicorn", "backend.main:app",
                    "--app-dir", str(app), "--host", "127.0.0.1", "--port", str(self.port),
                ],
                cwd=self.workdir,
                env=self._environment(),
                stdout=log,
                stderr=subprocess.STDOUT,
                # Its own group, so Ctrl-C reaches pytest first and the server
                # is still there while failing tests capture their artifacts.
                start_new_session=True,
            )
        deadline = time.monotonic() + _BOOT_TIMEOUT
        while time.monotonic() < deadline:
            # Checked before the port: if our process has died, whatever is
            # answering there is somebody else's server.
            if self._process.poll() is not None:
                raise ServerError(f"the backend exited while starting:\n{self.tail()}")
            with contextlib.suppress(requests.RequestException):
                if requests.get(f"{self.base_url}/api/health", timeout=2).ok:
                    return self
            time.sleep(0.2)
        self.stop()
        raise ServerError(f"the backend never answered:\n{self.tail()}")

    def wait_for_first_scan(self, timeout: float = 300) -> None:
        """Wait for the scan the server does by itself when it starts to have ended.

        It begins a moment after the server first answers, so its status alone can
        say that nothing is running before it has started. The log is sure. Follow
        with `ApiClient.wait_for_scan`, as books are still being indexed.
        """
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if "Scan finished" in self.log.read_text(errors="replace"):
                return
            time.sleep(0.1)
        raise ServerError(f"the first scan never finished:\n{self.tail()}")

    def stop(self) -> None:
        if self._process is None or self._process.poll() is not None:
            return
        self._process.terminate()
        try:
            self._process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError, AttributeError):
                os.killpg(self._process.pid, signal.SIGKILL)
            self._process.wait(timeout=10)

    def tail(self, lines: int = 40) -> str:
        if not self.log.is_file():
            return "(no log)"
        return "\n".join(self.log.read_text(errors="replace").splitlines()[-lines:])

    def put_back(self, table: str, row_id: str, **columns: object) -> None:
        """Write columns straight to the database, to undo what the API cannot.

        Only for cleaning up: the app offers no way to empty some fields again.
        """
        database = next((self.workdir / "data").glob("*.db"))
        changes = ", ".join(f'"{name}" = ?' for name in columns)
        values = [*columns.values(), row_id]
        with contextlib.closing(sqlite3.connect(database, timeout=30)) as db, db:
            db.execute(f'UPDATE "{table}" SET {changes} WHERE id = ?', values)

    def settings(self) -> Settings:
        """Suite settings aimed at this server."""
        return Settings(base_url=self.base_url, managed=True, allow_destructive=True)

    def admin(self) -> ApiClient:
        return admin_client(self.settings())


@contextlib.contextmanager
def running(server: GrimoireServer) -> Iterator[GrimoireServer]:
    server.start()
    try:
        yield server
    finally:
        server.stop()


def prepare_template(target: pathlib.Path) -> None:
    """Write the mock library to `target` and let a server scan it.

    Leaves a `data/` and `library/` ready to be copied, with the suite's admin
    account already created.
    """
    build_library(target / "library")
    with running(GrimoireServer(target)) as server:
        api = server.admin()
        server.wait_for_first_scan()
        api.wait_for_scan(timeout=300)
        # A scan passes over a system it cannot register because something else is
        # writing to the database, as creating the admin account just did. The next
        # scan finds it, which would otherwise be in the middle of somebody's test.
        for _ in range(5):
            api.rescan(timeout=300)
            status = api.wait_for_scan(timeout=300)
            if not any(v for k, v in status.items() if k.startswith("new_")):
                break
        else:
            raise ServerError(f"scans keep finding more:\n{server.tail()}")
        books = api.get("/stats")["books"]
        if not books:
            raise ServerError(f"the mock library scanned to nothing:\n{server.tail()}")


def clone_template(template: pathlib.Path, workdir: pathlib.Path) -> None:
    for name in ("data", "library"):
        shutil.copytree(template / name, workdir / name)
