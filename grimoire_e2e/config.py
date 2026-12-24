"""Runtime configuration for the E2E suite, read from the environment.

With no `GRIMOIRE_BASE_URL` the suite starts its own servers from a Grimoire
checkout (see server.py). With one, it tests whatever is running there.
"""
from __future__ import annotations

import os
import pathlib
from dataclasses import dataclass, field

#: Optional `KEY=value` file at the repo root (gitignored), for settings you
#: would otherwise export every time.
ENV_FILE = pathlib.Path(__file__).resolve().parent.parent / ".env"

#: Not read from that file: which server to aim at, and leave to change its data,
#: are decided for each run. A line forgotten in `.env` once sent a full run to
#: somebody's real server.
PER_RUN = ("GRIMOIRE_BASE_URL", "GRIMOIRE_ALLOW_DESTRUCTIVE")

#: Which of those the file sets, so the run can say they were ignored.
ignored_in_env_file: list[str] = []


def _load_env_file(path: pathlib.Path = ENV_FILE) -> None:
    """Fill unset environment variables from `.env`.

    The real environment always wins, so a one-off `GRIMOIRE_BROWSER=... pytest`
    still overrides whatever the file says.
    """
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        if key.strip() in PER_RUN:
            ignored_in_env_file.append(key.strip())
            continue
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


_load_env_file()


def _flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return int(raw)


@dataclass(frozen=True)
class Settings:
    """Resolved settings for one test run."""

    #: Base URL of the Grimoire instance under test, no trailing slash. Empty
    #: until a managed server has started.
    base_url: str = field(
        default_factory=lambda: os.environ.get("GRIMOIRE_BASE_URL", "").strip().rstrip("/")
    )
    #: Whether the suite started this server itself, so its contents are known
    #: and it may be changed freely.
    managed: bool = False

    #: Which browser to drive. Selenium Manager resolves the driver binary.
    browser: str = field(
        default_factory=lambda: os.environ.get("GRIMOIRE_BROWSER", "chrome").strip().lower()
    )
    headless: bool = field(default_factory=lambda: _flag("GRIMOIRE_HEADLESS", True))
    window_width: int = field(default_factory=lambda: _int("GRIMOIRE_WINDOW_WIDTH", 1440))
    window_height: int = field(default_factory=lambda: _int("GRIMOIRE_WINDOW_HEIGHT", 900))

    #: Optional Selenium Grid / remote WebDriver endpoint. Empty means local.
    remote_url: str = field(
        default_factory=lambda: os.environ.get("GRIMOIRE_REMOTE_URL", "").strip()
    )

    #: Seconds an explicit wait polls before failing.
    timeout: int = field(default_factory=lambda: _int("GRIMOIRE_TIMEOUT", 15))
    #: Longer budget for genuinely slow operations (first PDF page render, scans).
    slow_timeout: int = field(default_factory=lambda: _int("GRIMOIRE_SLOW_TIMEOUT", 60))

    #: Admin credentials. On a fresh instance the suite creates this account via
    #: the first-run setup endpoint; against an existing instance it logs in.
    admin_username: str = field(
        default_factory=lambda: os.environ.get("GRIMOIRE_ADMIN_USER", "e2e_admin")
    )
    admin_password: str = field(
        default_factory=lambda: os.environ.get("GRIMOIRE_ADMIN_PASSWORD", "e2e-password-123")
    )

    #: Where failure screenshots and page source dumps land.
    artifact_dir: str = field(
        default_factory=lambda: os.environ.get("GRIMOIRE_ARTIFACT_DIR", "artifacts")
    )

    #: Tests that create, change or delete data. On for the suite's own servers;
    #: off for a server given by URL unless explicitly allowed, so aiming the
    #: suite at a real library only reads from it.
    allow_destructive: bool = field(
        default_factory=lambda: _flag("GRIMOIRE_ALLOW_DESTRUCTIVE", False)
    )

    @property
    def api_url(self) -> str:
        return f"{self.base_url}/api"

    def url(self, path: str = "/") -> str:
        """Absolute app URL for a client-side route."""
        if not path.startswith("/"):
            path = "/" + path
        return f"{self.base_url}{path}"


settings = Settings()
