"""Media a test adds to the running library, and takes away again.

Files go in through the upload API rather than onto the disk, so these work
against any server that lets the suite write to it.
"""
from __future__ import annotations

import contextlib
import pathlib
import tempfile
import time
from typing import Callable, Iterator, Mapping, Sequence

from .api import ApiClient
from .library_setup import remove_folder, scan, unique

#: Draws the file it is given the path of, as the mockdata functions do.
Draw = Callable[[pathlib.Path], object]


def media_named(api: ApiClient, kind: str, filename: str) -> dict:
    """One map, token, track or model of the library, by its file name."""
    items = api.get(f"/{kind}", params={"limit": 500})[kind]
    return next(item for item in items if item["filename"] == filename)


def upload(api: ApiClient, folder: str, files: Mapping[str, Draw]) -> None:
    """Put drawn files into a library folder, making the folders they need."""
    with tempfile.TemporaryDirectory(prefix="e2e-media-") as tmp:
        for relative, draw in files.items():
            path = pathlib.Path(tmp) / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            draw(path)
            inside = pathlib.PurePosixPath(relative).parent
            api.upload_file(folder, path, relative_dir="" if str(inside) == "." else str(inside))


@contextlib.contextmanager
def temporary_media(
    api: ApiClient, kind: str, what: str, files: Mapping[str, Draw]
) -> Iterator[tuple[str, dict[str, dict]]]:
    """A folder of maps, tokens, tracks or models for the length of a `with` block.

    Yields the folder's name and its items by file name.
    """
    name = unique(what)
    api.create_folder(kind, name)
    try:
        upload(api, f"{kind}/{name}", files)
        scan(api)
        items = api.get(f"/{kind}", params={"limit": 500})[kind]
        yield name, {
            i["filename"]: i for i in items if i["relative_path"].startswith(f"{kind}/{name}/")
        }
    finally:
        remove_folder(api, f"{kind}/{name}")


def scan_for_duplicates(
    api: ApiClient, kinds: Sequence[str], accuracy: str = "exact", timeout: float = 120
) -> None:
    """Look for duplicates in some collections ("token", "map"). Forgets the last scan's."""
    before = api.get("/duplicates/scan-status").get("scan_id")
    api.post("/duplicates/scan", json={"resource_types": list(kinds), "accuracy": accuracy})
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = api.get("/duplicates/scan-status")
        if not status["running"] and status.get("scan_id") != before:
            assert not status["error"], status["error"]
            return
        time.sleep(0.1)
    raise TimeoutError("the duplicate scan never finished")
