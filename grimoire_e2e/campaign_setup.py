"""Setting up campaigns for the tests about them.

A campaign needs a crowd before there is much to see: a GM, players who have
accepted, sometimes a second GM, a page or a book from the library. This makes
those over the API, as whoever would really do it, and takes them away again.
"""
from __future__ import annotations

import uuid
from contextlib import contextmanager
from typing import Any, Iterator, Optional

from selenium.webdriver.remote.webdriver import WebDriver

from .api import ApiClient, ApiError
from .config import Settings
from .driver import create_driver
from .session import authenticate

PREFIX = "e2e campaign"


@contextmanager
def temporary_campaign(
    api: ApiClient, what: str = "", gm: bool = True, **fields: Any
) -> Iterator[dict]:
    """A campaign run by whoever `api` is signed in as, deleted afterwards."""
    name = " ".join(part for part in (PREFIX, what, uuid.uuid4().hex[:6]) if part)
    created = api.post(
        "/campaigns", json={"name": name, "description": "", "is_gm_campaign": gm, **fields}
    )
    try:
        yield created
    finally:
        try:
            api.delete(f"/campaigns/{created['id']}")
        except ApiError as exc:
            # Handed to a throwaway account, it went when the account did.
            if exc.status != 404:
                raise


def client_for(settings: Settings, user: dict) -> ApiClient:
    """An API client signed in as one of the throwaway accounts."""
    client = ApiClient(settings)
    client.login(user["username"], user["password"])
    return client


def join(
    api: ApiClient, settings: Settings, campaign: dict, user: dict, role: str = "player"
) -> ApiClient:
    """Invite `user` and accept as them. Returns their client."""
    api.post(f"/campaigns/{campaign['id']}/invite", json={"user_id": user["id"], "role": role})
    client = client_for(settings, user)
    client.patch(f"/campaigns/{campaign['id']}/members/{user['id']}", json={"status": "accepted"})
    return client


def add_page(
    client: ApiClient,
    campaign: dict,
    title: str,
    body: str = "",
    visibility: str = "group",
    **fields: Any,
) -> dict:
    """A notes page, written by whoever `client` is signed in as."""
    return client.post(
        f"/campaigns/{campaign['id']}/wiki",
        json={"title": title, "body": body, "visibility": visibility, **fields},
    )


def book_named(api: ApiClient, title: str) -> dict:
    """One book of the mock library."""
    return next(b for b in api.list_books(limit=500) if b["title"] == title)


def media_named(api: ApiClient, kind: str, filename: str) -> dict:
    """One map, token or audio file of the mock library, by its file name."""
    items = api.get(f"/{kind}")[kind]
    return next(item for item in items if item["filename"] == filename)


def link(
    api: ApiClient, campaign: dict, kind: str, item_id: str, visibility: str = "public",
    **fields: Any,
) -> dict:
    """Add a library item to the campaign's resources."""
    return api.post(
        f"/campaigns/{campaign['id']}/resources",
        json={
            "resource_type": kind, "resource_id": item_id, "visibility": visibility, **fields,
        },
    )


@contextmanager
def installed_sheet(api: ApiClient, sheet_id: str = "diver") -> Iterator[str]:
    """A character sheet from the mock catalogue. Yields what characters call it."""
    before = {s["schema_id"] for s in api.get("/characters/schemas")["schemas"]}
    entry = next(
        s for s in api.get("/characters/schemas/browse")["sheets"] if s["raw_id"] == sheet_id
    )
    api.post(f"/characters/schemas/install/{entry['id']}")
    after = [s["schema_id"] for s in api.get("/characters/schemas")["schemas"]]
    schema = next(s for s in after if sheet_id in s)
    try:
        yield schema
    finally:
        if schema not in before:
            api.delete(f"/characters/schemas/{schema}")


@contextmanager
def second_browser(
    settings: Settings, user: Optional[dict] = None, landing: str = "/campaigns"
) -> Iterator[WebDriver]:
    """Another person's browser, for a test about two people at once."""
    driver = create_driver(settings)
    try:
        if user is not None:
            authenticate(driver, settings, (user["username"], user["password"]), landing=landing)
        yield driver
    finally:
        driver.quit()
