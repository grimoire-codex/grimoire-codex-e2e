#!/usr/bin/env python3
"""Mirror the folders listed in a fixture manifest from a source Grimoire server.

The test server should hold a realistic library: real rulebooks hundreds of
pages long, map packs with animated variants and VTT sidecars, token frame
folders, whole soundtracks. That content is commercial, so it never goes in
git. Instead `fixtures/manifest.toml` names library folders on a source server
and this script copies them into a local, gitignored cache with `grimoire-cli`:

    python3 scripts/fetch_fixtures.py              # fetch everything listed
    python3 scripts/fetch_fixtures.py --dry-run    # just report what and how much

`grimoire-cli` talks to whichever server it is configured for (`grimoire-cli
config get`). The source is treated as strictly read-only: every invocation
goes through `_cli`, which refuses anything outside a small allowlist of
listing and download subcommands.

The cache mirrors the library layout (`<cache>/library/books/<System>/...`) and
records each folder's on-disk markers (container kind, NSFW, token frames) in
`<cache>/folders.json`, so `seed_library.py` can recreate the tree faithfully.
Re-runs only download files that are missing or whose size changed.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tomllib
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Any, Optional

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_MANIFEST = REPO_ROOT / "fixtures" / "manifest.toml"
DEFAULT_CACHE = pathlib.Path(os.environ.get("GRIMOIRE_FIXTURE_CACHE", REPO_ROOT / ".fixture-cache"))

#: The only grimoire-cli subcommands this script may run. Everything here lists
#: or downloads; nothing edits, so the source server cannot be modified even by
#: a bug further down.
READ_ONLY_COMMANDS = {
    ("files", "browse"),
    ("books", "file"),
    ("maps", "file"),
    ("tokens", "file"),
    ("audio", "file"),
    ("models", "file"),
}

#: `browse` reports which collection an indexed file belongs to; the matching
#: CLI resource downloads it.
COLLECTIONS = {"books", "maps", "tokens", "audio", "models"}

#: The folder markers `seed_library.py` replays when it recreates a folder.
MARKER_KEYS = ("container_kind", "nsfw", "frames_container")


@dataclass(frozen=True)
class RemoteFile:
    path: str
    size: int
    record_id: str
    collection: str


def _find_cli() -> str:
    explicit = os.environ.get("GRIMOIRE_CLI")
    if explicit:
        return explicit
    found = shutil.which("grimoire-cli")
    if found:
        return found
    fallback = pathlib.Path.home() / ".local" / "bin" / "grimoire-cli"
    if fallback.exists():
        return str(fallback)
    sys.exit("grimoire-cli not found: put it on PATH or set GRIMOIRE_CLI")


CLI = ""


def _cli(*args: str) -> str:
    """Run one read-only grimoire-cli command and return its stdout."""
    if tuple(args[:2]) not in READ_ONLY_COMMANDS:
        raise RuntimeError(f"refusing non-read-only grimoire-cli command: {args[:2]}")
    proc = subprocess.run([CLI, *args], capture_output=True, text=True)
    if proc.returncode != 0:
        # The CLI logs version-skew warnings to stderr on every call; only the
        # last lines carry the actual error.
        tail = "\n".join(proc.stderr.strip().splitlines()[-3:])
        raise RuntimeError(f"grimoire-cli {' '.join(args)} failed: {tail}")
    return proc.stdout


def browse(path: str) -> dict[str, Any]:
    data = json.loads(_cli("files", "browse", "--path", path, "--limit", "2000"))
    if data.get("truncated"):
        # 2000 is the server's cap per listing and browse has no offset, so a
        # bigger folder cannot be mirrored completely. Say so rather than
        # silently seeding a partial copy.
        print(
            f"warning: {path!r} holds {data.get('total')} entries; only the first "
            f"{len(data['entries'])} are mirrored",
            file=sys.stderr,
        )
    return data


def _markers(entry: dict[str, Any]) -> dict[str, Any]:
    return {k: entry.get(k) for k in MARKER_KEYS if entry.get(k)}


def walk(root: str, folders: dict[str, dict], files: list[RemoteFile]) -> None:
    """Collect every file under `root`, plus the markers of every folder seen.

    The root's own markers live in its parent's listing, so each ancestor is
    browsed too — a frame folder or container declared above the manifest
    entry still has to be recreated with its marker.
    """
    parts = root.split("/")
    for depth in range(1, len(parts) + 1):
        parent, name = "/".join(parts[: depth - 1]), parts[depth - 1]
        here = "/".join(parts[:depth])
        if here in folders:
            continue
        entry = next((e for e in browse(parent)["entries"] if e["name"] == name), None)
        if entry is None or not entry["is_dir"]:
            raise RuntimeError(f"manifest folder {root!r} not found on the source server")
        folders[here] = _markers(entry)

    pending = [root]
    while pending:
        current = pending.pop()
        for entry in browse(current)["entries"]:
            if entry["is_dir"]:
                folders[entry["path"]] = _markers(entry)
                pending.append(entry["path"])
            elif entry.get("record_id") and entry.get("collection") in COLLECTIONS:
                files.append(
                    RemoteFile(
                        path=entry["path"],
                        size=int(entry.get("size") or 0),
                        record_id=entry["record_id"],
                        collection=entry["collection"],
                    )
                )
            # Unindexed files have no record to download through, and the API
            # deliberately serves library bytes only by record.


def download(item: RemoteFile, library: pathlib.Path) -> tuple[RemoteFile, str]:
    target = library / item.path
    if target.exists() and target.stat().st_size == item.size:
        return item, "cached"
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    _cli(item.collection, "file", "--id", item.record_id, "--output", str(partial))
    partial.replace(target)
    return item, "fetched"


def _human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f}{unit}"
        n /= 1024
    return f"{n:.1f}TB"


def load_manifest(path: pathlib.Path) -> list[str]:
    with path.open("rb") as fh:
        data = tomllib.load(fh)
    folders = [f.strip("/") for f in data.get("folders", [])]
    if not folders:
        sys.exit(f"{path} lists no folders")
    return folders


def main(argv: Optional[list[str]] = None) -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--manifest", type=pathlib.Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--cache", type=pathlib.Path, default=DEFAULT_CACHE)
    parser.add_argument("--dry-run", action="store_true", help="List sizes; download nothing")
    parser.add_argument("--jobs", type=int, default=4, help="Parallel downloads")
    args = parser.parse_args(argv)

    global CLI
    CLI = _find_cli()

    folders: dict[str, dict] = {}
    files: list[RemoteFile] = []
    for root in load_manifest(args.manifest):
        before = len(files)
        walk(root, folders, files)
        size = sum(f.size for f in files[before:])
        print(f"{root}: {len(files) - before} files, {_human(size)}")

    total = sum(f.size for f in files)
    print(f"total: {len(files)} files, {_human(total)}")
    if args.dry_run:
        return

    library = args.cache / "library"
    library.mkdir(parents=True, exist_ok=True)
    (args.cache / "folders.json").write_text(json.dumps(folders, indent=2, sort_keys=True))

    done = 0
    failures: list[str] = []
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = [pool.submit(download, f, library) for f in files]
        for fut in as_completed(futures):
            try:
                item, how = fut.result()
                done += item.size
                if how == "fetched":
                    print(f"[{_human(done)}/{_human(total)}] {item.path}")
            except Exception as exc:  # noqa: BLE001 - report every failure, then exit non-zero
                failures.append(str(exc))
                print(f"error: {exc}", file=sys.stderr)

    print(f"cache: {library}")
    if failures:
        sys.exit(f"{len(failures)} file(s) failed to download; re-run to retry them")


if __name__ == "__main__":
    main()
