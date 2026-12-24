"""Catching the files the app hands to the browser."""
from __future__ import annotations

import pathlib

from selenium.webdriver.remote.webdriver import WebDriver

from . import waits


def allow_downloads(driver: WebDriver, folder: pathlib.Path) -> None:
    """Save downloads into `folder`, without asking. Chrome only."""
    folder.mkdir(parents=True, exist_ok=True)
    driver.execute_cdp_cmd(
        "Browser.setDownloadBehavior", {"behavior": "allow", "downloadPath": str(folder)}
    )


def downloaded(driver: WebDriver, folder: pathlib.Path, pattern: str) -> pathlib.Path:
    """The finished download matching `pattern` (a glob), once it is there."""
    return waits.wait_for(
        driver,
        lambda d: next(
            (
                f
                for f in folder.glob(pattern)
                # Chrome writes to a .crdownload beside it, then renames.
                if not f.name.endswith(".crdownload") and f.stat().st_size
            ),
            None,
        ),
        message=f"nothing matching {pattern!r} was downloaded",
    )
