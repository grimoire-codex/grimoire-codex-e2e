#!/usr/bin/env python3
"""Seed a Grimoire instance's library over the API, then index it.

The content-dependent tests (systems, books, the reader, maps, …) skip when the
target has an empty library. This fills it, entirely through the HTTP API, so
it works the same against the standing test server and a throwaway local one:

    python3 scripts/seed_library.py                   # the fixture cache, else a sample
    python3 scripts/seed_library.py --source sample   # just one generated PDF

`--source cache` uploads the tree `fetch_fixtures.py` mirrored into
`.fixture-cache/` — a realistic library of several gigabytes. Folders are
recreated top-down with the markers the source declared (container kinds, the
singleton system-agnostic / one-page shelves, NSFW, token frames), so the
scanner reads the same structure the source server does.

Re-running is cheap: files already on the server at the same size are skipped,
and nothing is ever overwritten. Needs an admin account and a writable library,
and refuses to run with GRIMOIRE_ALLOW_DESTRUCTIVE=0.

The layout matters: Grimoire's scanner expects
``<collection>/<GameSystem>/<Category>/<Book>.pdf``, where the top-level
collection is one of `books`, `maps`, `tokens`, `audio` or `models`. A file
dropped one level up is silently not indexed.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Optional

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from grimoire_e2e import ApiClient, ApiError, admin_client  # noqa: E402
from grimoire_e2e.config import Settings  # noqa: E402

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_CACHE = pathlib.Path(os.environ.get("GRIMOIRE_FIXTURE_CACHE", REPO_ROOT / ".fixture-cache"))

SAMPLE_PATH = "books/Test System/Rulebooks/Sample Rulebook.pdf"


def write_sample_pdf(target: pathlib.Path, pages: int = 3) -> None:
    try:
        import fitz  # PyMuPDF — already a backend dependency
    except ImportError:
        sys.exit("PyMuPDF is required to generate the sample PDF: pip install pymupdf")

    target.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()
    for i in range(pages):
        page = doc.new_page()
        page.insert_text((72, 100), f"Sample Rulebook — page {i + 1}", fontsize=20)
    doc.save(str(target))
    doc.close()


class RemoteTree:
    """The target library's folder listings, fetched once each and cached.

    Every folder the seeder touches is browsed at most once, which is what
    makes a re-run against a fully seeded server cost a few hundred small
    requests rather than gigabytes of uploads.
    """

    def __init__(self, api: ApiClient) -> None:
        self._api = api
        self._listings: dict[str, dict[str, dict]] = {}
        self._lock = threading.Lock()

    def entries(self, path: str) -> dict[str, dict]:
        with self._lock:
            if path not in self._listings:
                data = self._api.get("/files/browse", params={"path": path, "limit": 2000})
                self._listings[path] = {e["name"]: e for e in data["entries"]}
            return self._listings[path]

    def forget(self, path: str) -> None:
        with self._lock:
            self._listings.pop(path, None)


def ensure_folders(
    api: ApiClient, tree: RemoteTree, library: pathlib.Path, markers: dict[str, dict]
) -> int:
    """Create every folder under `library` on the server; return how many were new."""
    folders = sorted(
        (p.relative_to(library).as_posix() for p in library.rglob("*") if p.is_dir()),
        key=lambda p: (p.count("/"), p),
    )
    # The files API cannot write at the library root, so the collection folders
    # themselves (books/, maps/, …) have to exist on the server's disk already.
    missing = [p for p in folders if "/" not in p and p not in tree.entries("")]
    if missing:
        sys.exit(
            "the server's library is missing these top-level collection folders, and the API "
            f"cannot create folders at the library root: {', '.join(missing)}\n"
            "create them in LIBRARY_PATH on the server (e.g. `mkdir books maps tokens audio "
            "models`), then re-run."
        )
    created = 0
    for path in folders:
        parent, _, name = path.rpartition("/")
        want = markers.get(path, {})
        existing = tree.entries(parent).get(name)
        if existing is None:
            api.create_folder(
                parent,
                name,
                container_kind=want.get("container_kind") or "",
                nsfw=bool(want.get("nsfw")),
                frames_container=bool(want.get("frames_container")),
            )
            tree.forget(parent)
            created += 1
            continue
        # The folder may already exist from an earlier run (or from an upload's
        # implicit mkdir) without its markers; bring those in line.
        drift = {
            key: value
            for key, value in want.items()
            if (existing.get(key) or ("" if key == "container_kind" else False)) != value
        }
        if drift:
            api.set_folder_markers(path, **drift)
    return created


def upload_all(
    settings: Settings,
    token: str,
    tree: RemoteTree,
    library: pathlib.Path,
    jobs: int,
) -> tuple[int, int, list[str]]:
    """Upload every file under `library` that the server does not already hold."""
    files = sorted(p for p in library.rglob("*") if p.is_file() and not p.name.startswith("."))
    todo: list[pathlib.Path] = []
    skipped = 0
    for f in files:
        rel = f.relative_to(library).as_posix()
        parent, _, name = rel.rpartition("/")
        remote = tree.entries(parent).get(name)
        if remote is not None and remote.get("size") == f.stat().st_size:
            skipped += 1
        else:
            todo.append(f)

    total = sum(f.stat().st_size for f in todo)
    print(
        f"{len(files)} files in the source; {skipped} already present; "
        f"uploading {len(todo)} ({total / 1e9:.2f} GB)"
    )

    # One client per thread: requests.Session is not safe to share across
    # threads, and the token was minted once by the main client.
    local = threading.local()

    def client() -> ApiClient:
        if not hasattr(local, "api"):
            local.api = ApiClient(
                settings,
                token=token,
                credentials=(settings.admin_username, settings.admin_password),
            )
        return local.api

    def send(f: pathlib.Path) -> pathlib.Path:
        parent = f.parent.relative_to(library).as_posix()
        client().upload_file(parent, f, on_conflict="skip")
        return f

    sent = 0
    failures: list[str] = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = {pool.submit(send, f): f for f in todo}
        for fut in as_completed(futures):
            f = futures[fut]
            rel = f.relative_to(library).as_posix()
            try:
                fut.result()
                sent += f.stat().st_size
                print(f"[{sent / 1e9:.2f}/{total / 1e9:.2f} GB] {rel}")
            except ApiError as exc:
                if exc.status == 409:
                    # Same name, different size: never overwritten, but worth
                    # knowing the server's copy is not the fixture's.
                    print(f"warning: {rel} exists on the server with a different size; left alone")
                    skipped += 1
                else:
                    failures.append(f"{rel}: {exc}")
                    print(f"error: {rel}: {exc}", file=sys.stderr)
            except Exception as exc:  # noqa: BLE001 - keep going; summarise at the end
                failures.append(f"{rel}: {exc}")
                print(f"error: {rel}: {exc}", file=sys.stderr)
    return len(todo) - len(failures), skipped, failures


def resolve_source(
    source: str, cache: pathlib.Path
) -> tuple[pathlib.Path, dict[str, dict], Optional[tempfile.TemporaryDirectory]]:
    """The library tree to upload, its folder markers, and any temp dir to clean up."""
    library = cache / "library"
    has_cache = library.is_dir() and any(library.iterdir())
    if source == "cache" and not has_cache:
        sys.exit(f"no fixture cache at {library}; run scripts/fetch_fixtures.py first")
    if source in ("cache", "auto") and has_cache:
        markers_file = cache / "folders.json"
        markers = json.loads(markers_file.read_text()) if markers_file.exists() else {}
        return library, markers, None

    tmp = tempfile.TemporaryDirectory(prefix="grimoire-seed-")
    root = pathlib.Path(tmp.name)
    write_sample_pdf(root / SAMPLE_PATH)
    print(f"seeding the generated sample ({SAMPLE_PATH})")
    return root, {}, tmp


def main(argv: Optional[list[str]] = None) -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--source",
        choices=("auto", "cache", "sample"),
        default="auto",
        help="cache: the fetched fixtures; sample: one generated PDF; auto: cache if present",
    )
    parser.add_argument("--cache", type=pathlib.Path, default=DEFAULT_CACHE)
    parser.add_argument("--jobs", type=int, default=4, help="Parallel uploads")
    parser.add_argument(
        "--scan-timeout", type=int, default=3600, help="Seconds to wait for indexing"
    )
    parser.add_argument("--no-scan", action="store_true", help="Upload but skip the rescan")
    args = parser.parse_args(argv)

    settings = Settings()
    if not settings.allow_destructive:
        sys.exit("GRIMOIRE_ALLOW_DESTRUCTIVE=0: refusing to write to the library")

    api = admin_client(settings)
    if not api.library_writable():
        sys.exit(f"the library on {settings.base_url} is read-only; nothing can be seeded")

    library, markers, tmp = resolve_source(args.source, args.cache)
    try:
        # The server kicks off its own library scan in a background thread at
        # startup. Writing files while it walks the tree, or triggering a second
        # scan, has both contending for SQLite's single writer, which stalls
        # ordinary API requests long enough for the UI to fail to mount.
        print(f"target: {settings.base_url}; waiting for any running scan to finish...")
        api.wait_for_scan(timeout=args.scan_timeout)

        tree = RemoteTree(api)
        created = ensure_folders(api, tree, library, markers)
        print(f"folders: {created} created")
        uploaded, skipped, failures = upload_all(settings, api.token, tree, library, args.jobs)
    finally:
        if tmp is not None:
            tmp.cleanup()

    print(f"uploaded {uploaded}, skipped {skipped}, failed {len(failures)}")

    if not args.no_scan and uploaded:
        api.rescan()
        print(f"scan started; waiting up to {args.scan_timeout}s...")
        status = api.wait_for_scan(timeout=args.scan_timeout)
        added = ", ".join(
            f"{kind} +{status.get(f'new_{kind}', 0)}"
            for kind in ("books", "maps", "tokens", "audio", "models")
        )
        print(f"scan finished: {added}")

    if failures:
        sys.exit(f"{len(failures)} upload(s) failed; re-run to retry them")


if __name__ == "__main__":
    main()
