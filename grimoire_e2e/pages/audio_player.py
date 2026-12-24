"""The audio player docked to the bottom of the app, its queue, and the soundboard.

All of these live outside the page being viewed, so they are there on every
route once something has been queued or put on the board. Saved playlists and
soundboards are opened from the audio gallery.
"""
from __future__ import annotations

from typing import Optional

from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement

from .. import locators as L
from .. import waits
from ..i18n import t


class SaveSetDialog:
    """Naming the queue or the board to keep it."""

    ROOT = (By.CSS_SELECTOR, '[role="dialog"][aria-labelledby="save-audio-set-title"]')
    NAME = (By.ID, "audio-set-name")

    def __init__(self, driver: WebDriver) -> None:
        self.driver = driver
        self.root = waits.visible(driver, self.ROOT)

    def name(self, name: str) -> None:
        box = self.root.find_element(*self.NAME)
        box.clear()
        box.send_keys(name)

    def save(self) -> None:
        self.root.find_element(*L.button("common.save")).click()
        waits.gone(self.driver, self.ROOT)


class AudioPlayerBar:
    ROOT = L.aria("a11y.audio.player", tag="section")
    AUDIO = (By.CSS_SELECTOR, '[data-testid="global-audio-element"]')
    QUEUE = (By.ID, "audio-queue-panel")

    def __init__(self, driver: WebDriver) -> None:
        self.driver = driver

    @property
    def root(self) -> WebElement:
        return waits.visible(self.driver, self.ROOT)

    def is_open(self) -> bool:
        return waits.is_present(self.driver, self.ROOT)

    def _click(self, key: str) -> None:
        self.root.find_element(*L.aria(key, tag="button")).click()

    def current(self) -> str:
        """The name of the track that is loaded."""
        return self.root.find_element(By.CSS_SELECTOR, "div[title]").get_attribute("title") or ""

    def wait_for_track(self, title: str, timeout: Optional[int] = None) -> None:
        waits.wait_for(
            self.driver,
            lambda d: self.current() == title,
            timeout,
            message=f"the player never moved to {title!r}",
        )

    def position(self) -> float:
        """How far into the track playback is, in seconds."""
        return float(
            self.driver.execute_script(
                "return arguments[0].currentTime", self.driver.find_element(*self.AUDIO)
            )
        )

    def wait_playing(self) -> None:
        """Wait until sound is actually coming out, not just until Play was pressed."""
        waits.wait_for(
            self.driver,
            lambda d: d.execute_script(
                "const a = arguments[0]; return !a.paused && a.currentTime > 0;",
                d.find_element(*self.AUDIO),
            ),
            message="playback never started",
        )
        waits.visible(self.driver, self.ROOT).find_element(*L.aria("audio.pause", tag="button"))

    def pause(self) -> None:
        self._click("audio.pause")
        waits.wait_for(
            self.driver,
            lambda d: self.root.find_elements(*L.aria("audio.play", tag="button"))
            and d.execute_script("return arguments[0].paused", d.find_element(*self.AUDIO)),
        )

    def play(self) -> None:
        self._click("audio.play")
        self.wait_playing()

    def next(self) -> None:
        self._click("audio.player.next")

    def previous(self) -> None:
        self._click("audio.player.previous")

    def repeat_on(self) -> None:
        """Keep the loaded track going round.

        The mock tracks last seconds, so a test about anything else turns this
        on first: the queue then only moves when the test moves it.
        """
        self._click("audio.player.repeatOff")
        waits.visible(self.driver, L.aria("audio.player.repeatOn", tag="button"))

    def seek_to_start(self) -> None:
        slider = self.root.find_element(*L.aria("audio.player.seek", tag="input"))
        slider.send_keys(Keys.HOME)

    def close(self) -> None:
        self._click("audio.player.close")
        waits.gone(self.driver, self.ROOT)

    # -- queue ------------------------------------------------------------

    def open_queue(self) -> WebElement:
        """The queue, opened if need be.

        Playing something new folds an open queue away once its tracks have
        arrived, so whether it is open is asked again until it is.
        """

        def shown(driver) -> Optional[WebElement]:
            panels = driver.find_elements(*self.QUEUE)
            if not panels:
                self._click("audio.player.toggleQueue")
            return next((p for p in panels if p.is_displayed()), None)

        return waits.wait_for(self.driver, shown, message="the queue never opened")

    def queued(self) -> list[str]:
        """The tracks in the open queue, in order.

        Read off the grips ("Move <title>"), the one control that names each row.
        """
        prefix = t("a11y.audio.reorderTrack", title="")
        labels = [
            b.get_attribute("aria-label") or ""
            for b in self.open_queue().find_elements(By.CSS_SELECTOR, "li button[aria-label]")
        ]
        return [label[len(prefix) :] for label in labels if label.startswith(prefix)]

    def wait_for_queue(self, *titles: str) -> None:
        waits.wait_for(
            self.driver,
            lambda d: self.queued() == list(titles),
            message=f"the queue never read {titles}",
        )

    def jump_to(self, title: str) -> None:
        rows = self.open_queue().find_elements(By.TAG_NAME, "li")
        rows[self.queued().index(title)].find_element(By.XPATH, "./button[2]").click()

    def move(self, title: str, key: str) -> None:
        """Move a queued track with an arrow key on its grip."""
        self.open_queue().find_element(
            *L.aria("a11y.audio.reorderTrack", tag="button", title=title)
        ).send_keys(key)

    def remove(self, title: str) -> None:
        self.open_queue().find_element(
            *L.aria("a11y.audio.removeFromQueue", tag="button", title=title)
        ).click()

    def save_queue(self) -> SaveSetDialog:
        self.open_queue().find_element(*L.aria("audioSets.savePlaylist", tag="button")).click()
        return SaveSetDialog(self.driver)


class Soundboard:
    PANEL = (By.CSS_SELECTOR, '[data-testid="soundboard-panel"]')
    OPEN = L.aria("soundboard.open", tag="button")

    def __init__(self, driver: WebDriver) -> None:
        self.driver = driver

    @property
    def panel(self) -> WebElement:
        return waits.visible(self.driver, self.PANEL)

    def _click(self, key: str) -> None:
        self.panel.find_element(*L.aria(key, tag="button")).click()

    def reopen(self) -> None:
        waits.clickable(self.driver, self.OPEN).click()
        waits.visible(self.driver, self.PANEL)

    def close(self) -> None:
        self._click("soundboard.close")
        waits.gone(self.driver, self.PANEL)

    def pads(self) -> list[str]:
        return [
            pad.get_attribute("aria-label") or ""
            for pad in self.panel.find_elements(By.CSS_SELECTOR, "li > button:first-of-type")
        ]

    def pad(self, title: str) -> WebElement:
        return self.panel.find_element(*L.aria_text(title, tag="button[aria-pressed]"))

    def is_playing(self, title: str) -> bool:
        return self.pad(title).get_attribute("aria-pressed") == "true"

    def wait_playing(self, title: str, playing: bool = True) -> None:
        waits.wait_for(
            self.driver,
            lambda d: self.is_playing(title) == playing,
            message=f"{title!r} never {'started' if playing else 'stopped'}",
        )

    def loop(self, title: str) -> None:
        self.panel.find_element(*L.aria("soundboard.loopOff", tag="button", name=title)).click()
        waits.visible(self.driver, L.aria("soundboard.loopOn", tag="button", name=title))

    def stop_all(self) -> None:
        self._click("soundboard.stopAll")

    def configure(self) -> None:
        self._click("soundboard.edit")

    def finish_configuring(self) -> None:
        self._click("soundboard.doneEditing")

    def remove(self, title: str) -> None:
        self.panel.find_element(*L.aria("soundboard.remove", tag="button", name=title)).click()

    def save(self) -> SaveSetDialog:
        self._click("audioSets.saveBoard")
        return SaveSetDialog(self.driver)


class SavedSetsDialog:
    """The shelf of saved playlists and soundboards, opened from the audio gallery."""

    ROOT = (By.CSS_SELECTOR, '[role="dialog"][aria-labelledby="audio-sets-title"]')

    def __init__(self, driver: WebDriver) -> None:
        self.driver = driver
        waits.visible(driver, self.ROOT)
        # A row's buttons and the "nothing saved" line both wait for the list.
        waits.wait_for(
            driver,
            lambda d: self.root.find_elements(By.TAG_NAME, "li")
            or t("audioSets.empty") in waits.safe_text(self.root),
            message="the saved sets never loaded",
        )

    @property
    def root(self) -> WebElement:
        return waits.visible(self.driver, self.ROOT)

    def names(self) -> list[str]:
        prefix, suffix = t("audioSets.load", name="\0").split("\0")
        labels = [
            b.get_attribute("aria-label") or ""
            for b in self.root.find_elements(By.CSS_SELECTOR, "li button[aria-label]")
        ]
        return [x[len(prefix) : len(x) - len(suffix)] for x in labels if x.startswith(prefix)]

    def row_text(self, name: str) -> str:
        button = self.root.find_element(*L.aria("audioSets.load", tag="button", name=name))
        return waits.safe_text(button.find_element(By.XPATH, "ancestor::li"))

    def _click(self, key: str, name: str) -> None:
        self.root.find_element(*L.aria(key, tag="button", name=name)).click()

    def load(self, name: str) -> None:
        self._click("audioSets.load", name)

    def confirm_replace(self) -> None:
        self.root.find_element(*L.button("audioSets.replace")).click()

    def append(self, name: str) -> None:
        self._click("audioSets.append", name)

    def rename(self, name: str, new_name: str) -> None:
        self._click("audioSets.rename", name)
        box = waits.visible(self.driver, L.aria("audioSets.renameLabel", tag="input", name=name))
        box.send_keys(Keys.END, *[Keys.BACKSPACE] * len(name), new_name, Keys.ENTER)
        waits.wait_for(self.driver, lambda d: new_name in self.names())

    def delete(self, name: str) -> None:
        self._click("audioSets.delete", name)
        waits.wait_for(self.driver, lambda d: name not in self.names())

    def wait_closed(self) -> None:
        waits.gone(self.driver, self.ROOT)
