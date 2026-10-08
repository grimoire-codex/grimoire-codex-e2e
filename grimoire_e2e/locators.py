"""Locator builders keyed on the app's i18n keys.

Page objects use these rather than spelling out English text, so a control is
named the way the app names it — `aria("sortFilter.filters")` — and quoting is
handled in one place. Labels and library data both contain apostrophes and
quotes ("Adventurers' Guildhall", "Technomancer's Lair"), which break a
naively interpolated selector.
"""
from __future__ import annotations

from typing import Any

from selenium.webdriver.common.by import By

from .i18n import t
from .waits import Locator


def css_string(value: str) -> str:
    """`value` as a quoted CSS string literal."""
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def xpath_string(value: str) -> str:
    """`value` as an XPath 1.0 string literal, whatever quotes it contains."""
    if '"' not in value:
        return f'"{value}"'
    if "'" not in value:
        return f"'{value}'"
    parts = value.split('"')
    return "concat(" + ", '\"', ".join(f'"{p}"' for p in parts) + ")"


def aria(key: str, tag: str = "*", **values: Any) -> Locator:
    """An element whose `aria-label` is the string for `key`."""
    return (By.CSS_SELECTOR, f"{tag}[aria-label={css_string(t(key, **values))}]")


def aria_text(label: str, tag: str = "*") -> Locator:
    """An element by a literal `aria-label` — for labels built from data (names)."""
    return (By.CSS_SELECTOR, f"{tag}[aria-label={css_string(label)}]")


def title(key: str, tag: str = "*", **values: Any) -> Locator:
    """An element whose `title` tooltip is the string for `key`."""
    return (By.CSS_SELECTOR, f"{tag}[title={css_string(t(key, **values))}]")


def button(key: str, **values: Any) -> Locator:
    """A `<button>` whose visible text is the string for `key`.

    For text-only buttons with no aria-label. Icons are SVGs and contribute no
    text, so the normalised text is exactly the label.
    """
    return (By.XPATH, f".//button[normalize-space(.)={xpath_string(t(key, **values))}]")


def text(key: str, tag: str = "*", **values: Any) -> Locator:
    """Any element whose own normalised text is the string for `key`."""
    return (By.XPATH, f".//{tag}[normalize-space(.)={xpath_string(t(key, **values))}]")


def literal_text(value: str, tag: str = "*") -> Locator:
    """Any element whose normalised text is `value` — for data, not UI copy."""
    return (By.XPATH, f".//{tag}[normalize-space(.)={xpath_string(value)}]")


def dialog(key: str) -> Locator:
    """A modal dialog labelled with the string for `key`."""
    return (By.CSS_SELECTOR, f'[role="dialog"][aria-label={css_string(t(key))}]')
