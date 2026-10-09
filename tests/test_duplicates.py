"""Duplicate detection (/settings/duplicates and its compare view).

The seeded library has no planted duplicates, so the fixture makes one: the
same image uploaded into two scratch token folders, indexed with a scoped
rescan. The test then runs an exact-match scan on tokens from the page, finds
the pair, and opens it side by side. The scratch folders (and their index
rows) are deleted afterwards.
"""
from __future__ import annotations

import base64
import pathlib
import uuid
from typing import Iterator

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import Select

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import t
from grimoire_e2e.pages import BasePage, LoginPage

pytestmark = pytest.mark.duplicates

#: A small, valid PNG (8x8, opaque) — big enough to thumbnail, tiny to upload.
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAgAAAAICAIAAABLbSncAAAAEklEQVR4nGP4z8CAFWEXHbQSACj/P8Fu7N9hAAAAAElFTkSuQmCC"
)


@pytest.fixture
def duplicate_tokens(
    api: ApiClient, destructive: None, tmp_path: pathlib.Path
) -> Iterator[list[str]]:
    if not api.library_writable():
        pytest.skip("the library is read-only")
    api.wait_for_scan(timeout=600)
    scratch = f"e2e-dupes-{uuid.uuid4().hex[:6]}"
    image = tmp_path / f"{scratch}.png"
    image.write_bytes(PNG)
    api.create_folder("tokens", scratch)
    for copy in ("one", "two"):
        api.create_folder(f"tokens/{scratch}", copy)
        api.upload_file(f"tokens/{scratch}/{copy}", image)
    api.rescan(scope=f"tokens/{scratch}")
    api.wait_for_scan(timeout=600)
    ids = [
        t_["id"]
        for t_ in api.get("/tokens", params={"limit": 2000})["tokens"]
        if t_["relative_path"].startswith(f"tokens/{scratch}/")
    ]
    if len(ids) != 2:
        pytest.skip(f"the scoped rescan indexed {len(ids)} of the 2 planted tokens")
    yield ids
    api.delete("/files/folder", json={"path": f"tokens/{scratch}", "confirm_name": scratch})


def test_an_exact_scan_finds_a_planted_duplicate_and_compares_it(
    duplicate_tokens: list[str],
    as_admin: LoginPage,
    driver: WebDriver,
    settings: Settings,
    api: ApiClient,
) -> None:
    page = BasePage(driver, settings)
    driver.get(settings.url("/settings/duplicates"))
    page.wait_for_app_shell()

    Select(waits.visible(driver, (By.ID, "dupes-accuracy"))).select_by_value("exact")
    group = driver.find_element(
        By.CSS_SELECTOR, '[role="group"][aria-labelledby="dupes-collections"]'
    )
    for label in group.find_elements(By.TAG_NAME, "label"):
        box = label.find_element(By.TAG_NAME, "input")
        wanted = waits.safe_text(label) == t("maintenance.dupes.collection.token")
        if box.is_selected() != wanted:
            label.click()
    before = api.get("/duplicates/scan-status").get("scan_id")
    page.click(L.button("maintenance.dupes.scan"))

    # The page keeps showing the previous scan's pairs until the new one is
    # done; the API's scan status is only used to know when that is.
    def finished(_d) -> bool:
        status = api.get("/duplicates/scan-status")
        return status.get("scan_id") not in (None, before) and not status.get("running")

    waits.wait_for(
        driver, finished, timeout=settings.slow_timeout * 5, message="scan never finished"
    )
    driver.refresh()
    compare = L.button("maintenance.dupes.compare")
    waits.wait_for(
        driver,
        lambda d: d.find_elements(*compare),
        timeout=settings.slow_timeout,
        message="the scan never reported a duplicate pair",
    )

    # Our planted pair is the one whose compare link names both tokens.
    # Re-found by index each time: returning to the list re-renders it.
    for index in range(len(driver.find_elements(*compare))):
        buttons = waits.wait_for(driver, lambda d: d.find_elements(*compare))
        buttons[index].click()
        waits.url_contains(driver, "/settings/duplicates/compare/token")
        if all(i in driver.current_url for i in duplicate_tokens):
            break
        driver.back()
    else:
        pytest.fail("the planted pair was not among the results")

    waits.wait_for(driver, lambda d: page.has_text(t("maintenance.dupes.compareTitle")))
    assert page.has(L.button("maintenance.dupes.dismiss"))
    page.click(L.button("maintenance.dupes.backToList"))
    waits.url_contains(driver, "/settings/duplicates")
