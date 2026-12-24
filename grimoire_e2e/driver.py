"""WebDriver construction.

Selenium 4 ships Selenium Manager, which downloads and caches a matching driver
binary automatically, so there is no chromedriver to install or keep in step
with the browser.
"""
from __future__ import annotations

from selenium import webdriver
from selenium.common.exceptions import SessionNotCreatedException
from selenium.webdriver.remote.webdriver import WebDriver

from .config import Settings
from .i18n import LANGUAGE


def _chrome_options(settings: Settings) -> webdriver.ChromeOptions:
    opts = webdriver.ChromeOptions()
    if settings.headless:
        opts.add_argument("--headless=new")
    opts.add_argument(f"--window-size={settings.window_width},{settings.window_height}")
    # Containers and CI runners get a small /dev/shm; without this Chrome dies
    # part-way through a page render with an opaque crash.
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--no-sandbox")
    # Keep runs deterministic: no first-run bubbles, no password manager prompts
    # stealing focus from a form the test is typing into.
    opts.add_argument("--disable-search-engine-choice-screen")
    # The app picks its language from navigator.languages when nothing is
    # stored; selectors resolve i18n keys against en-US (see i18n.py).
    opts.add_argument(f"--lang={LANGUAGE}")
    # Headless Chrome intermittently refuses play() under its autoplay policy
    # even after a click, which makes audio/video tests flaky for reasons that
    # have nothing to do with the app.
    opts.add_argument("--autoplay-policy=no-user-gesture-required")
    opts.add_experimental_option(
        "prefs",
        {
            "credentials_enable_service": False,
            "profile.password_manager_enabled": False,
            "intl.accept_languages": LANGUAGE,
        },
    )
    if settings.managed:
        # The page asks for web fonts; a run should neither need nor wait for
        # the internet.
        opts.add_argument(
            "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost"
        )
    # Surfaced by BrowserLogs so a failing test can show console errors.
    opts.set_capability("goog:loggingPrefs", {"browser": "ALL"})
    return opts


def _firefox_options(settings: Settings) -> webdriver.FirefoxOptions:
    opts = webdriver.FirefoxOptions()
    opts.set_preference("intl.accept_languages", LANGUAGE)
    if settings.headless:
        opts.add_argument("-headless")
    opts.add_argument("--width")
    opts.add_argument(str(settings.window_width))
    opts.add_argument("--height")
    opts.add_argument(str(settings.window_height))
    return opts


def build_options(settings: Settings):
    if settings.browser == "chrome":
        return _chrome_options(settings)
    if settings.browser == "firefox":
        return _firefox_options(settings)
    raise ValueError(
        f"Unsupported GRIMOIRE_BROWSER={settings.browser!r}; expected 'chrome' or 'firefox'"
    )


def _start(settings: Settings) -> WebDriver:
    options = build_options(settings)
    if settings.remote_url:
        return webdriver.Remote(command_executor=settings.remote_url, options=options)
    if settings.browser == "chrome":
        return webdriver.Chrome(options=options)
    return webdriver.Firefox(options=options)


def create_driver(settings: Settings) -> WebDriver:
    """Start a browser session for one test."""
    try:
        driver = _start(settings)
    except SessionNotCreatedException:
        # On a busy machine the browser now and then fails to open at all. The app
        # has no part in that, so it is fair to try once more.
        driver = _start(settings)

    driver.set_window_size(settings.window_width, settings.window_height)
    # No implicit wait on purpose: it silently slows every explicit wait and
    # makes "element is absent" assertions take the full timeout. All waiting
    # goes through the explicit helpers in waits.py.
    driver.implicitly_wait(0)
    driver.set_page_load_timeout(settings.slow_timeout)
    return driver
