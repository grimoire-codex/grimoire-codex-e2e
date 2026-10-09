"""The token editor: /tokens/editor and /tokens/:id/editor.

Covers starting from a local image, rotating (15° steps) and resetting,
flipping, putting a library frame round the token and taking it off again,
searching the frame list, and opening a library token straight into the
editor. Nothing is saved to the server.
"""
from __future__ import annotations

import pathlib
import struct
import zlib

import pytest
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver

from grimoire_e2e import ApiClient, waits
from grimoire_e2e import locators as L
from grimoire_e2e.config import Settings
from grimoire_e2e.i18n import pattern, t
from grimoire_e2e.pages import BasePage, LoginPage

pytestmark = pytest.mark.token_editor


def _png(path: pathlib.Path, size: int = 300) -> pathlib.Path:
    """A plain red square PNG, written with the standard library."""
    raw = zlib.compress((b"\x00" + b"\xc0\x30\x30" * size) * size)

    def chunk(kind: bytes, data: bytes) -> bytes:
        crc = struct.pack(">I", zlib.crc32(kind + data))
        return struct.pack(">I", len(data)) + kind + data + crc

    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", raw) + chunk(b"IEND", b"")
    )
    return path


class TokenEditorPage(BasePage):
    CANVAS = (By.CSS_SELECTOR, '[data-testid="token-editor-canvas"]')
    ROTATION = (By.ID, "token-editor-rotation")

    def main_text(self) -> str:
        return waits.safe_text(self.driver.find_element(By.TAG_NAME, "main"))

    def rotation(self) -> int:
        return int(float(self.driver.find_element(*self.ROTATION).get_attribute("value") or 0))

    def frame_tiles(self) -> list:
        return [
            b
            for b in self.driver.find_elements(By.CSS_SELECTOR, "button[aria-pressed][aria-label]")
            if b.get_attribute("aria-label") not in (t("tokenEditor.noFrame"),)
            and b.find_elements(By.TAG_NAME, "img")
        ]


@pytest.fixture
def editor(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, tmp_path: pathlib.Path
) -> TokenEditorPage:
    page = TokenEditorPage(driver, settings)
    driver.get(settings.url("/tokens/editor"))
    page.wait_for_app_shell()
    waits.visible(driver, (By.CSS_SELECTOR, '[data-testid="token-source-dropzone"]'))
    driver.find_element(By.CSS_SELECTOR, '[data-testid="token-source-input"]').send_keys(
        str(_png(tmp_path / "e2e-token.png"))
    )
    waits.visible(driver, TokenEditorPage.CANVAS, settings.slow_timeout)
    return page


def test_a_local_image_opens_in_the_editor(editor: TokenEditorPage) -> None:
    assert editor.has((By.CSS_SELECTOR, '[data-testid="token-editor-preview"]'))
    assert editor.has(L.button("tokenEditor.download"))


def test_rotating_and_resetting(editor: TokenEditorPage) -> None:
    assert editor.rotation() == 0
    editor.click(L.aria("tokenEditor.rotateRight", tag="button"))
    waits.wait_for(editor.driver, lambda d: editor.rotation() == 15)
    editor.click(L.aria("tokenEditor.rotateLeft", tag="button"))
    editor.click(L.aria("tokenEditor.rotateLeft", tag="button"))
    # Rotation is kept in 0-360, so -15 reads back as 345.
    waits.wait_for(editor.driver, lambda d: editor.rotation() % 360 == 345)
    editor.click(L.aria("tokenEditor.reset", tag="button"))
    waits.wait_for(editor.driver, lambda d: editor.rotation() == 0)


def test_flipping_toggles_the_buttons_pressed_state(editor: TokenEditorPage) -> None:
    flip = L.aria("tokenEditor.flipHorizontal", tag="button")

    def pressed() -> str:
        return editor.driver.find_element(*flip).get_attribute("aria-pressed")

    assert pressed() == "false"
    editor.click(flip)
    waits.wait_for(editor.driver, lambda d: pressed() == "true")
    editor.click(flip)
    waits.wait_for(editor.driver, lambda d: pressed() == "false")


def test_framing_the_token_and_removing_the_frame(
    editor: TokenEditorPage, api: ApiClient
) -> None:
    if not api.get("/token-folders").get("frame_folders"):
        pytest.skip("no frame folders in the library")
    tiles = waits.wait_for(
        editor.driver,
        lambda d: editor.frame_tiles(),
        timeout=editor.settings.slow_timeout,
        message="no library frames offered",
    )
    name = tiles[0].get_attribute("aria-label")
    tiles[0].click()
    waits.wait_for(
        editor.driver,
        lambda d: d.find_element(*L.aria_text(name, tag="button")).get_attribute("aria-pressed")
        == "true",
    )

    no_frame = L.aria("tokenEditor.noFrame", tag="button")
    editor.click(no_frame)
    waits.wait_for(
        editor.driver, lambda d: d.find_element(*no_frame).get_attribute("aria-pressed") == "true"
    )


def test_searching_frames(editor: TokenEditorPage, api: ApiClient) -> None:
    if not api.get("/token-folders").get("frame_folders"):
        pytest.skip("no frame folders in the library")
    waits.wait_for(
        editor.driver, lambda d: editor.frame_tiles(), timeout=editor.settings.slow_timeout
    )
    box = waits.visible(editor.driver, L.aria("tokenEditor.searchFrames", tag="input"))
    query = "zzqx-no-such-frame"
    box.send_keys(query)
    message = pattern("tokenEditor.noFramesMatch", query=query)
    waits.wait_for(editor.driver, lambda d: message.search(editor.main_text()))


def test_a_library_token_opens_straight_into_the_editor(
    as_admin: LoginPage, driver: WebDriver, settings: Settings, api: ApiClient
) -> None:
    token = api.get("/tokens", params={"limit": 1})["tokens"][0]
    page = TokenEditorPage(driver, settings)
    driver.get(settings.url(f"/tokens/{token['id']}/editor"))
    page.wait_for_app_shell()
    waits.visible(driver, TokenEditorPage.CANVAS, settings.slow_timeout)
    assert not driver.find_elements(By.CSS_SELECTOR, '[data-testid="token-source-dropzone"]')
