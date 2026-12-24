"""Systems a test adds to the running library, and what the library should show.

A test that needs a system of its own writes a folder of small text files into
the server's library, scans just that folder, and takes both away afterwards.
"""
from __future__ import annotations

import contextlib
import uuid
from typing import Iterator, Mapping, Optional

from .api import ApiClient, ApiError
from .server import GrimoireServer


def unique(prefix: str) -> str:
    """A name no other test uses, starting "e2e" so a leftover is recognisable."""
    return f"e2e {prefix} {uuid.uuid4().hex[:6]}"


def write_books(server: GrimoireServer, folder: str, files: Mapping[str, str]) -> None:
    """Write text files under a library folder, making the folders they need."""
    for relative, text in files.items():
        path = server.library / folder / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def scan(api: ApiClient, folder: Optional[str] = None, metadata_mode: str = "new") -> None:
    """Rescan one folder (or everything) and wait for it to finish."""
    api.wait_for_scan()
    body = {"metadata_mode": metadata_mode}
    if folder:
        body["scope"] = folder
    api.rescan(**body)
    api.wait_for_scan()


@contextlib.contextmanager
def temporary_system(
    api: ApiClient,
    server: GrimoireServer,
    name: str,
    files: Optional[Mapping[str, str]] = None,
    collection: str = "books",
) -> Iterator[dict]:
    """A game system that exists for the length of a `with` block."""
    folder = f"{collection}/{name}"
    write_books(server, folder, files or {"Core/Primer.txt": f"{name} primer."})
    try:
        scan(api)
        yield find_system(api, name)
    finally:
        remove_folder(api, folder)


def find_system(api: ApiClient, name: str) -> dict:
    return next(s for s in api.list_systems(include_children=True) if s["name"] == name)


def remove_folder(api: ApiClient, folder: str) -> None:
    """Delete a library folder and the systems that were made from it."""
    api.wait_for_scan()
    name = folder.rsplit("/", 1)[-1]
    gone = {s["id"] for s in api.list_systems(include_children=True) if s["name"] == name}
    try:
        api.post(
            "/files/delete", json={"path": folder, "delete_files": True, "confirm_name": name}
        )
    except ApiError as exc:
        if exc.status != 404:
            raise
    # Usually the systems go with their folder. One whose folder was already
    # gone, and which somebody had described, is still there.
    for system_id in gone & {s["id"] for s in api.list_systems(include_children=True)}:
        api.delete(f"/systems/{system_id}")


# --------------------------------------------------------------------------
# What a grid should contain, mirrored from the app's libraryGrid.ts
# --------------------------------------------------------------------------


def is_visible(system: dict) -> bool:
    return system["book_count"] > 0 or bool(
        system.get("container_kind") and system.get("child_count")
    )


def is_special(system: dict) -> bool:
    """Shown as a chip above the grid rather than as a card in it."""
    return bool(system.get("is_system_agnostic") or system.get("is_one_page"))


def expected_grid(systems: list[dict], grouped: bool = True) -> set[str]:
    """Ids of the cards a grid shows, grouped into collections or flattened."""

    def shown(system: dict) -> bool:
        if not is_visible(system) or is_special(system) or system.get("parent_is_one_page"):
            return False
        if grouped:
            return not system.get("parent_id")
        # A collection with a shelf of its own keeps its card: those books are
        # on none of its systems.
        return not system.get("container_kind") or system["book_count"] > 0

    return {s["id"] for s in systems if shown(s)}
