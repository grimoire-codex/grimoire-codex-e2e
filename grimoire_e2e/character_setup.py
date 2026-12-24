"""Setting up characters, sheets and content for the tests about them."""
from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator

from .api import ApiClient
from .library_setup import unique

PREFIX = "character"

#: The mock catalogue's content for the `diver` sheet: three callings and two knacks.
PACK_ID = "tidewrack-core"
PACK = "Tidewrack Core"
SHEET = "Tidewrack Diver"


def new_name(what: str = "") -> str:
    return unique(" ".join(part for part in (PREFIX, what) if part))


def installed_schemas(client: ApiClient) -> list[dict]:
    return client.get("/characters/schemas")["schemas"]


def add_character(
    client: ApiClient, schema: str, what: str = "", data: Any = None, **fields: Any
) -> dict:
    """A character owned by whoever `client` is signed in as, with some values filled in."""
    created = client.post(
        "/characters", json={"name": new_name(what), "schema_ref": schema} | fields
    )
    if data:
        client.put(f"/characters/{created['id']}", json={"data": data})
    return created


def values(client: ApiClient, character: dict) -> dict:
    """The values a character has saved."""
    return client.get(f"/characters/{character['id']}")["data"]


def clear_characters(client: ApiClient) -> None:
    """Delete the characters `client` owns."""
    for character in client.get("/characters")["characters"]:
        if character.get("owned", True):
            client.delete(f"/characters/{character['id']}")


def clear_sheets(client: ApiClient, everyone: bool = False) -> None:
    """Uninstall every sheet of the user's own, and with `everyone` the server's too."""
    for schema in installed_schemas(client):
        if not schema.get("server_wide"):
            client.delete(f"/characters/schemas/{schema['schema_id']}")
        elif everyone:
            client.delete(
                f"/characters/schemas/{schema['schema_id']}", params={"server_wide": "true"}
            )


@contextmanager
def content_pack(api: ApiClient, pack_id: str = PACK_ID) -> Iterator[None]:
    """A content pack installed for the server, for the length of a `with` block."""
    api.post(f"/rulesets/packs/install/{pack_id}")
    try:
        yield
    finally:
        api.delete(f"/rulesets/packs/{pack_id}")
