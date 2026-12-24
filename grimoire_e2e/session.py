"""Signing a browser in without the login form.

Tests that are *about* logging in drive the real form (tests/test_auth.py).
Everything else signs in over the API and hands the browser the result.

A session is two cookies: a short-lived access token, and a refresh token the
app exchanges for a new one on every page load. The refresh token is single
use, and presenting an old one ends the session, so two browsers can never
share a sign-in. Each `authenticate` therefore signs in afresh.
"""
from __future__ import annotations

import requests
from selenium.webdriver.remote.webdriver import WebDriver

from .config import Settings
from .i18n import LANGUAGE

#: Where the app persists the UI language (frontend/src/i18n.ts). Pinned so
#: selectors keyed on en-US strings match whatever the browser's locale is.
LANGUAGE_KEY = "grimoire:language"


def authenticate(
    driver: WebDriver, settings: Settings, credentials: tuple[str, str], landing: str = "/"
) -> None:
    """Sign the browser in as `credentials` (username, password) and open `landing`."""
    from .api import ApiClient

    client = ApiClient(settings)
    client.login(*credentials)
    adopt_session(driver, settings, client.cookies, landing)


def adopt_session(
    driver: WebDriver,
    settings: Settings,
    cookies: requests.cookies.RequestsCookieJar,
    landing: str = "/",
) -> None:
    """Give the browser the cookies of a sign-in made over HTTP."""
    # Cookies and localStorage belong to an origin, so the browser has to be on
    # it first. A static asset is: it is not an HTML document, so the app does
    # not boot and cannot clear anything before it is written.
    driver.get(f"{settings.base_url}/favicon-32x32.png")
    driver.delete_all_cookies()
    driver.execute_script(
        "window.localStorage.setItem(arguments[0], arguments[1])", LANGUAGE_KEY, LANGUAGE
    )
    for cookie in cookies:
        driver.add_cookie(
            {
                "name": cookie.name,
                "value": cookie.value,
                "path": cookie.path,
                "secure": bool(cookie.secure),
                "httpOnly": True,
                "sameSite": "Lax",
            }
        )
    driver.get(settings.url(landing))


def clear_session(driver: WebDriver, settings: Settings) -> None:
    """Drop any stored credentials, returning the browser to signed out."""
    # A browser only deletes the cookies the current page would send, and the
    # refresh cookie goes to the auth endpoints alone.
    driver.get(f"{settings.base_url}/api/auth/status")
    driver.delete_all_cookies()
    driver.get(f"{settings.base_url}/favicon-32x32.png")
    driver.delete_all_cookies()
    driver.execute_script(
        "window.localStorage.clear(); window.sessionStorage.clear();"
        "window.localStorage.setItem(arguments[0], arguments[1])",
        LANGUAGE_KEY,
        LANGUAGE,
    )
