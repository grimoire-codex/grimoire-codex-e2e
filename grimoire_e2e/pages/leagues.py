"""Leagues (/leagues): the list, and one league with its table, games, people and books."""
from __future__ import annotations

from selenium.webdriver.common.by import By

from .. import locators as L
from .. import waits
from ..i18n import t
from .armies import WargamePage

#: The standings' columns after the rank and the player, in order.
COLUMNS = ("played", "won", "drawn", "lost", "score_for", "score_against", "points")


def _section(key: str) -> str:
    """Where one part of a league's page is, by its heading."""
    return f"//main//section[.//h2[normalize-space(.)={L.xpath_string(t(key))}]]"


class LeaguesPage(WargamePage):
    path = "/leagues"

    NEW = L.button("leagues.new")

    def open_list(self) -> "LeaguesPage":
        self.driver.get(self.settings.url(self.path))
        self.wait_settled()
        return self

    def card(self, league: dict) -> str:
        """The words on a league's card."""
        return self.text_of((By.CSS_SELECTOR, f'main a[href="/leagues/{league["id"]}"]'))

    def card_names(self) -> list[str]:
        cards = self.driver.find_elements(By.CSS_SELECTOR, 'main a[href^="/leagues/"] strong')
        return [waits.safe_text(c) for c in cards]


class LeaguePage(WargamePage):
    LOG = L.button("leagues.game.log")
    EDIT_GAME = L.aria("leagues.game.edit", tag="button")
    DELETE_GAME = L.aria("leagues.game.delete", tag="button")
    MY_ARMY = L.aria("leagues.yourArmy", tag="select")
    CHOOSE_PLAYER = L.aria("leagues.choosePlayer", tag="select")
    ADD_PLAYER = L.button("leagues.addMember")
    LEAVE = L.aria("leagues.leave", tag="button")
    BOOK_SEARCH = L.aria("leagues.books.searchPlaceholder", tag="input")
    GUESTS = (By.CSS_SELECTOR, 'section[aria-labelledby="league-guests-title"]')
    BOOKS = (By.CSS_SELECTOR, 'section[aria-labelledby="league-books-title"]')
    NICKNAME = L.aria("guests.nicknamePlaceholder", tag="input")
    SHARE_MESSAGE = L.aria("guests.shareTitle", tag="textarea")
    MEMBERS = _section("leagues.members")
    GAMES = _section("leagues.games")
    SETTINGS = _section("leagues.settings.title")

    def open_league(self, league: dict) -> "LeaguePage":
        self.driver.get(self.settings.url(f"/leagues/{league['id']}"))
        self.wait_loaded(league["name"])
        return self

    def wait_loaded(self, name: str) -> None:
        # The heading also carries the "finished" mark.
        waits.wait_for(
            self.driver,
            lambda d: self.heading().startswith(name),
            timeout=self.settings.slow_timeout,
            message=f"the league {name!r} never opened",
        )
        self.wait_settled()

    def heading(self) -> str:
        headings = self.driver.find_elements(By.CSS_SELECTOR, "main h1")
        return waits.safe_text(headings[0]).strip() if headings else ""

    def league_id(self) -> str:
        return self.current_path.rsplit("/", 1)[-1]

    # -- the table --------------------------------------------------------

    def standings(self) -> list[tuple[str, dict[str, int]]]:
        """Each player with their figures, best first."""

        def read(driver) -> list[tuple[str, dict[str, int]]]:
            rows = driver.find_elements(By.CSS_SELECTOR, "main table tbody tr")
            cells = [[c.text for c in r.find_elements(By.TAG_NAME, "td")] for r in rows]
            return [(c[1], dict(zip(COLUMNS, map(int, c[2:])))) for c in cells]

        return waits.retrying(lambda: read(self.driver))

    def wait_points(self, expected: list[tuple[str, int]]) -> None:
        """Wait for the table to say who has how many league points, in this order."""
        waits.wait_for(
            self.driver,
            lambda d: [(name, row["points"]) for name, row in self.standings()] == expected,
            message=f"the standings never became {expected}",
        )

    # -- games ------------------------------------------------------------

    def log_game(self, **fields: str) -> None:
        """Fill in the game form (already open) and send it. Names are the form's own."""
        for key, value in fields.items():
            label = f"leagues.game.{key}"
            if key in ("playerA", "playerB", "result"):
                self.choose(label, value)
            else:
                self.fill(label, value)

    def games(self) -> list[str]:
        """Each game's words: the score line, then when, where and who won."""
        rows = self.driver.find_elements(By.XPATH, f"{self.GAMES}//li")
        return [waits.safe_text(r) for r in rows]

    def wait_games(self, count: int) -> list[str]:
        waits.wait_for(
            self.driver,
            lambda d: len(self.games()) == count and all(self.games()),
            message=f"never {count} game(s) listed",
        )
        return self.games()

    # -- members ----------------------------------------------------------

    def member(self, name: str) -> waits.Locator:
        return (
            By.XPATH,
            f"{self.MEMBERS}//li[strong[starts-with(normalize-space(.), {L.xpath_string(name)})]]",
        )

    def remove_member(self, name: str) -> waits.Locator:
        return L.aria("leagues.remove", tag="button", name=name)

    def players_on_offer(self) -> list[str]:
        options = self.find(self.CHOOSE_PLAYER).find_elements(By.TAG_NAME, "option")
        return [o.text for o in options[1:]]

    # -- books ------------------------------------------------------------

    def book_control(self, action: str, title: str, tag: str = "button") -> waits.Locator:
        return L.aria(f"leagues.books.{action}", tag=tag, title=title)

    def book_titles(self) -> list[str]:
        links = self.driver.find_elements(
            By.CSS_SELECTOR, f'{self.BOOKS[1]} a[href^="/library/book/"]'
        )
        return [waits.safe_text(link) for link in links]

    # -- guests -----------------------------------------------------------

    def guest_button(self, action: str, name: str) -> waits.Locator:
        return L.aria(f"a11y.campaign.{action}", tag="button", name=name)

    def guest_code(self, but_not: str = "") -> str:
        """The one guest's code, once it shows (and is no longer `but_not`)."""

        def read(driver) -> str:
            codes = driver.find_elements(By.CSS_SELECTOR, f"{self.GUESTS[1]} code")
            code = waits.safe_text(codes[0]).strip() if codes else ""
            return code if code != but_not else ""

        return waits.wait_for(self.driver, read, message="no guest's code ever showed")
