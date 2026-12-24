"""What a test leaves behind on the suite's own server.

The server outlives a test, and the next one may be any other. A setting not put
back, or an account not removed, fails some unrelated test much later, and only
in some orders. So the database and the library are compared before and after
every test, and the one that left something is the one that fails.
"""
from __future__ import annotations

import contextlib
import json
import sqlite3
import time

from .api import ApiClient
from .server import GrimoireServer

#: Working data the app keeps for itself: who is signed in, the search index, and
#: what it has fetched or worked out. None of it can change what a test sees.
_IGNORED_TABLES = ("auth_sessions", "book_pages", "alembic_version")
_IGNORED_PARTS = ("_search", "sqlite_", "_fts")
_IGNORED_SETTINGS = ("addons.index_cache", "library_watch_state", "library.reconciled_at")
#: Settings as the server reports them. One put back to its default has a row in
#: the database where it had none, so new rows there say nothing by themselves.
_SETTINGS = ("/settings", "/backups/settings", "/codex/settings", "/maintenance/sidecars/settings")

Row = tuple[str, str]
Snapshot = dict[Row, dict[str, object]]


def snapshot(server: GrimoireServer, api: ApiClient) -> Snapshot:
    """Every row that matters in a server's database, its settings, and its library."""
    found: Snapshot = {("settings", path): api.get(path) for path in _SETTINGS}
    database = next((server.workdir / "data").glob("*.db"))
    with contextlib.closing(sqlite3.connect(f"file:{database}?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        for table in tables:
            if table in _IGNORED_TABLES or any(part in table for part in _IGNORED_PARTS):
                continue
            for row in db.execute(f'SELECT rowid AS _rowid, * FROM "{table}"'):
                values = dict(row)
                rowid = values.pop("_rowid")
                if table == "app_settings" and values["key"] in _IGNORED_SETTINGS:
                    continue
                if table == "tags":
                    # Cleared out and made again as the library is scanned.
                    values.pop("id")
                key = values.get("internal") or values.get("id") or values.get("key") or rowid
                # Times move on their own; what they are the time of is another column.
                found[table, str(key)] = {
                    k: v for k, v in values.items() if not k.endswith("_at")
                }
    library = server.library
    for path in library.rglob("*"):
        with contextlib.suppress(FileNotFoundError):
            size = path.stat().st_size if path.is_file() else None
            found["library", path.relative_to(library).as_posix()] = {"size": size}
    return found


def differences(before: Snapshot, after: Snapshot) -> list[str]:
    """Each thing added, removed or changed, in words."""
    found = []
    for key in sorted(before.keys() | after.keys()):
        old, new = before.get(key), after.get(key)
        if old == new:
            continue
        name = "/".join(key)
        if old is None and key[0] == "app_settings":  # See _SETTINGS.
            continue
        if key[0] == "tags" and (old is None or new is None):
            # A tag nothing carries is not shown anywhere, and a cleanup clears it
            # out. One that something carries has a row for that too.
            continue
        if old is None or new is None:
            verb = "added" if old is None else "removed"
            found.append(f"{verb} {name}: {json.dumps(new or old, default=str)[:200]}")
            continue
        for column in sorted(old.keys() | new.keys()):
            if old.get(column) != new.get(column):
                was, now = str(old.get(column))[:80], str(new.get(column))[:80]
                found.append(f"changed {name}.{column}: {was!r} -> {now!r}")
    return found


def left_behind(
    server: GrimoireServer, api: ApiClient, before: Snapshot, patience: float = 3.0
) -> list[str]:
    """What is different from `before`, once the server has had time to finish up."""
    deadline = time.monotonic() + patience
    while True:
        left = differences(before, snapshot(server, api))
        if not left or time.monotonic() > deadline:
            return left
        time.sleep(0.2)
