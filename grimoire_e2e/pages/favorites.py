"""The favorites page (/favorites): a section per favorited type, plus tag chips."""
from __future__ import annotations

from selenium.webdriver.common.by import By

from .. import waits
from ..i18n import t
from .base import BasePage


class FavoritesPage(BasePage):
    path = "/favorites"

    def wait_loaded(self) -> None:
        self.wait_for_app_shell(timeout=self.settings.slow_timeout)
        waits.wait_for(
            self.driver,
            lambda d: self.has_text(t("favorites.title")) or self.has_text(t("favorites.empty")),
            timeout=self.settings.slow_timeout,
        )
        self.wait_for_fade_in()

    def section(self, title_key: str, count: int):
        """A section's header button, matched on its rendered (uppercased) title."""
        expected = t(title_key, count=count).casefold()
        return waits.wait_for(
            self.driver,
            lambda d: next(
                (
                    b
                    for b in d.find_elements(
                        By.CSS_SELECTOR, "main section h2 > button[aria-expanded]"
                    )
                    if waits.safe_text(b).strip().casefold() == expected
                ),
                None,
            ),
            message=f"no section titled {expected!r}",
        )

    def open_section(self, title_key: str, count: int) -> None:
        """Unfold a section if it is folded (long ones start that way)."""
        if self.section(title_key, count).get_attribute("aria-expanded") != "true":
            self.section(title_key, count).click()
        waits.wait_for(
            self.driver,
            lambda d: self.section(title_key, count).get_attribute("aria-expanded") == "true",
        )

    def link(self, href: str):
        return self.driver.find_elements(By.CSS_SELECTOR, f'main a[href="{href}"]')
