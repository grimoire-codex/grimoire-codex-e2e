"""Books a test may read, change or take apart.

`book_named` finds one of the mock library's own books, for tests that only
read. A test that edits, moves or deletes makes a shelf of its own instead:
real files in a new system folder, gone again when the `with` block ends.
"""
from __future__ import annotations

import contextlib
import dataclasses
import pathlib
from typing import Callable, Iterator, Mapping

from . import waits
from .api import ApiClient
from .library_setup import find_system, remove_folder, scan
from .server import GrimoireServer

#: Writes one file: called with the path to write it at.
Maker = Callable[[pathlib.Path], None]


def book_named(api: ApiClient, title: str) -> dict:
    """A library book by its title. Fails, rather than skips, when it is missing."""
    found = [b for b in api.list_books(limit=500) if b["title"] == title]
    assert found, f"the library has no book called {title!r}"
    return found[0]


def get_book(api: ApiClient, book_id: str) -> dict:
    """Everything the server says about one book, as its editor sees it."""
    return api.get(f"/books/{book_id}")


@dataclasses.dataclass
class Shelf:
    """A game system of the test's own, with real files behind it."""

    api: ApiClient
    server: GrimoireServer
    system: dict
    #: The system's folder, as the library names it ("books/<system>").
    folder: str

    @property
    def path(self) -> pathlib.Path:
        return self.server.library / self.folder

    def books(self) -> dict[str, dict]:
        """Title -> book, for what the shelf holds now."""
        return {
            b["title"]: b
            for b in self.api.list_books(limit=500, system_id=self.system["id"])
            if b["game_system_id"] == self.system["id"]
        }

    def book(self, title: str) -> dict:
        return self.books()[title]


@contextlib.contextmanager
def temporary_shelf(
    api: ApiClient, server: GrimoireServer, name: str, files: Mapping[str, Maker]
) -> Iterator[Shelf]:
    """A system whose books are the files made here, for the length of a `with` block."""
    folder = f"books/{name}"
    for relative, make in files.items():
        path = server.library / folder / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        make(path)
    try:
        scan(api)
        yield Shelf(api, server, find_system(api, name), folder)
    finally:
        remove_folder(api, folder)


def wait_for_book(driver, api: ApiClient, book_id: str, test: Callable[[dict], bool]) -> dict:
    """The book, once the server's copy of it passes `test`."""

    def find(_):
        book = get_book(api, book_id)
        return book if test(book) else None

    return waits.wait_for(driver, find, message=f"book {book_id} never changed as expected")
