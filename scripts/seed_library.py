#!/usr/bin/env python3
"""Put the mock library on a server that is already running, over the API.

Only needed for `--base-url` runs: servers the suite starts itself come with
the library in place.

    python3 scripts/seed_library.py --base-url http://localhost:9481

Files the server already has at the same size are skipped and nothing is ever
overwritten, so it is safe to run again. It needs an admin account and a
writable library, and because it writes to that library it will not start
without GRIMOIRE_ALLOW_DESTRUCTIVE=1.
"""
from __future__ import annotations

import argparse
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
from grimoire_e2e.mockdata import FOLDER_MARKERS, build_library  # noqa: E402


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

    sent = uploaded = 0
    failures: list[str] = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = {pool.submit(send, f): f for f in todo}
        for fut in as_completed(futures):
            f = futures[fut]
            rel = f.relative_to(library).as_posix()
            try:
                fut.result()
                sent += f.stat().st_size
                uploaded += 1
                print(f"[{sent / 1e9:.2f}/{total / 1e9:.2f} GB] {rel}")
            except ApiError as exc:
                if exc.status == 409:
                    # Same name, different size: never overwritten, but worth
                    # knowing the server's copy is not the fixture's.
                    print(f"warning: {rel} exists on the server with a different size; left alone")
                    skipped += 1
                elif exc.status == 400 and "is not a file type" in str(exc):
                    # Sidecars (tags.json, .opf, folder covers) are read by the
                    # scanner but only ever put there by hand.
                    print(f"note: {rel} cannot be uploaded; copy it there yourself if you want it")
                    skipped += 1
                else:
                    failures.append(f"{rel}: {exc}")
                    print(f"error: {rel}: {exc}", file=sys.stderr)
            except Exception as exc:  # noqa: BLE001 - keep going; summarise at the end
                failures.append(f"{rel}: {exc}")
                print(f"error: {rel}: {exc}", file=sys.stderr)
    return uploaded, skipped, failures


def main(argv: Optional[list[str]] = None) -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--base-url", help="The server (default: GRIMOIRE_BASE_URL)")
    parser.add_argument("--jobs", type=int, default=4, help="Parallel uploads")
    parser.add_argument(
        "--scan-timeout", type=int, default=900, help="Seconds to wait for indexing"
    )
    args = parser.parse_args(argv)
    if args.base_url:
        os.environ["GRIMOIRE_BASE_URL"] = args.base_url

    settings = Settings()
    if not settings.base_url:
        sys.exit("which server? Pass --base-url or set GRIMOIRE_BASE_URL")
    if not settings.allow_destructive:
        sys.exit("this writes to the server's library; GRIMOIRE_ALLOW_DESTRUCTIVE=1 allows it")

    api = admin_client(settings)
    if not api.library_writable():
        sys.exit(f"the library on {settings.base_url} is read-only; nothing can be seeded")

    with tempfile.TemporaryDirectory(prefix="grimoire-seed-") as tmp:
        library = pathlib.Path(tmp)
        build_library(library)
        # The server scans its library when it starts. Writing files while it
        # walks the tree has both contending for SQLite's single writer.
        print(f"target: {settings.base_url}; waiting for any running scan to finish...")
        api.wait_for_scan(timeout=args.scan_timeout)

        tree = RemoteTree(api)
        created = ensure_folders(api, tree, library, FOLDER_MARKERS)
        print(f"folders: {created} created")
        uploaded, skipped, failures = upload_all(settings, api.token, tree, library, args.jobs)

    print(f"uploaded {uploaded}, skipped {skipped}, failed {len(failures)}")

    if uploaded:
        print("scanning...")
        api.rescan(timeout=args.scan_timeout)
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
