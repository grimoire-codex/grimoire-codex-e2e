"""Campaigns: the list (/campaigns) and a campaign's page (/campaigns/:id/overview).

The list groups campaigns into invitations, GM campaigns, joined and personal
ones (plus archived, behind a toggle). New campaigns come from a two-step
editor. A campaign's page holds its overview, the roster with invites and
guests (GM campaigns only), linked resources, and an actions menu (edit,
archive, convert); its notes live on their own route.
"""
from __future__ import annotations

from typing import Optional

from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webelement import WebElement

from .. import locators as L
from .. import waits
from ..i18n import t
from .base import BasePage
from .library import SPINNER


def accept_confirm(driver, contains: Optional[str] = None) -> str:
    """Accept the window.confirm() the app raises before destructive actions."""
    alert = waits.wait_for(driver, lambda d: d.switch_to.alert)
    text = alert.text
    if contains is not None:
        assert contains in text, f"unexpected confirm: {text!r}"
    alert.accept()
    return text


class CampaignEditor:
    """The create/edit dialog. Fields have stable ids."""

    NAME = (By.ID, "campaign-name")
    DESCRIPTION = (By.ID, "campaign-description")
    IS_GM = (By.ID, "campaign-is-gm")

    def __init__(self, driver) -> None:
        self.driver = driver
        waits.visible(driver, self.NAME)

    def set_name(self, name: str) -> None:
        box = self.driver.find_element(*self.NAME)
        box.clear()
        box.send_keys(name)

    def set_description(self, text: str) -> None:
        box = self.driver.find_element(*self.DESCRIPTION)
        box.clear()
        box.send_keys(text)

    def set_gm_campaign(self, on: bool) -> None:
        box = self.driver.find_element(*self.IS_GM)
        if box.is_selected() != on:
            self.driver.find_element(By.CSS_SELECTOR, 'label[for="campaign-is-gm"]').click()

    def press(self, key: str) -> None:
        waits.clickable(self.driver, L.button(key)).click()

    def error_shown(self, key: str) -> bool:
        return bool(self.driver.find_elements(*L.text(key)))


class CampaignsPage(BasePage):
    path = "/campaigns"
    NEW = L.text("campaigns.newCampaign", tag="button")
    SHOW_ARCHIVED = L.title("campaigns.showArchivedHint", tag="button")

    def wait_loaded(self) -> None:
        self.wait_for_app_shell(timeout=self.settings.slow_timeout)
        waits.wait_for(
            self.driver,
            lambda d: self.has_text(t("campaigns.title")) and not d.find_elements(*SPINNER),
            timeout=self.settings.slow_timeout,
            message="campaigns list never loaded",
        )

    def card_ids(self) -> list[str]:
        """Campaign ids on the list, from each card's link (/campaigns/<id>/overview).

        Cards also carry a separate notes link, so only the labelled card
        links count.
        """
        links = self.driver.find_elements(
            By.CSS_SELECTOR, 'main a[href^="/campaigns/"][aria-label]'
        )
        hrefs = [a.get_attribute("href") or "" for a in links]
        return [h.split("/campaigns/", 1)[1].split("/")[0] for h in hrefs]

    def section_text(self, key: str) -> str:
        """Everything under a section heading, up to the next heading."""
        heading = waits.visible(self.driver, L.text(key))
        return waits.safe_text(heading.find_element(By.XPATH, "ancestor::section[1]"))

    def new_campaign(self) -> CampaignEditor:
        label = L.xpath_string(t("campaigns.newCampaign"))
        waits.clickable(self.driver, (By.XPATH, f"//main//button[contains(., {label})]")).click()
        return CampaignEditor(self.driver)

    def open_card(self, campaign_id: str) -> None:
        waits.clickable(
            self.driver,
            (By.CSS_SELECTOR, f'main a[href^="/campaigns/{campaign_id}/"][aria-label]'),
        ).click()
        waits.url_contains(self.driver, f"/campaigns/{campaign_id}")

    def toggle_archived(self) -> None:
        button = waits.clickable(self.driver, self.SHOW_ARCHIVED)
        before = button.get_attribute("aria-pressed")
        button.click()
        waits.wait_for(
            self.driver,
            lambda d: d.find_element(*self.SHOW_ARCHIVED).get_attribute("aria-pressed") != before,
        )

    def respond_to_invite(self, name: str, accept: bool = True) -> None:
        key = "campaigns.accept" if accept else "campaigns.decline"
        row = waits.visible(
            self.driver,
            (
                By.XPATH,
                f"//main//*[normalize-space(text())={L.xpath_string(name)}]"
                "/ancestor::div[.//button][1]",
            ),
        )
        row.find_element(*L.button(key)).click()


class CampaignDetailPage(BasePage):
    ACTIONS = L.aria("campaignDetail.actionsMenu", tag="button")
    MENU_ITEMS = (By.CSS_SELECTOR, '[role="menu"] [role="menuitem"]')

    def open_campaign(self, campaign_id: str) -> "CampaignDetailPage":
        self.driver.get(self.settings.url(f"/campaigns/{campaign_id}"))
        return self

    def wait_loaded(self, name: str) -> None:
        self.wait_for_app_shell(timeout=self.settings.slow_timeout)
        waits.wait_for(
            self.driver,
            lambda d: self.has_text(name) and not d.find_elements(*SPINNER),
            timeout=self.settings.slow_timeout,
            message=f"campaign {name!r} never loaded",
        )

    def main_text(self) -> str:
        return waits.safe_text(self.driver.find_element(By.TAG_NAME, "main"))

    def action(self, key: str) -> None:
        """Pick an item from the ⋮ actions menu."""
        waits.clickable(self.driver, self.ACTIONS).click()
        expected = t(key)
        item = waits.wait_for(
            self.driver,
            lambda d: next(
                (
                    i
                    for i in d.find_elements(*self.MENU_ITEMS)
                    if waits.safe_text(i).strip().startswith(expected)
                ),
                None,
            ),
            message=f"no {expected!r} in the campaign menu",
        )
        item.click()

    def menu_offers(self, key: str) -> bool:
        """Whether the actions menu lists `key` (opens and closes the menu)."""
        waits.clickable(self.driver, self.ACTIONS).click()
        items = waits.wait_for(self.driver, lambda d: d.find_elements(*self.MENU_ITEMS))
        found = any(waits.safe_text(i).strip().startswith(t(key)) for i in items)
        # An open menu lays a click-catching backdrop over the page, so close it
        # by toggling the button directly rather than through the overlay.
        self.driver.execute_script("arguments[0].click()", self.driver.find_element(*self.ACTIONS))
        waits.wait_for(self.driver, lambda d: not d.find_elements(*self.MENU_ITEMS))
        return found

    def roster_button(self, key: str) -> WebElement:
        return waits.clickable(
            self.driver,
            (
                By.XPATH,
                f"//main//button[@aria-haspopup='dialog'][contains(., {L.xpath_string(t(key))})]",
            ),
        )

    def invite(self, username: str) -> None:
        self.roster_button("campaignDetail.overview.invite").click()
        row = waits.visible(
            self.driver,
            (
                By.XPATH,
                f"//span[starts-with(normalize-space(.), {L.xpath_string(username)})]"
                "/following-sibling::button[1]",
            ),
        )
        row.click()

    def resource_links(self, prefix: str) -> list[str]:
        return [
            (a.get_attribute("href") or "").rstrip("/").rsplit("/", 1)[-1]
            for a in self.driver.find_elements(By.CSS_SELECTOR, f'main a[href^="{prefix}"]')
        ]
