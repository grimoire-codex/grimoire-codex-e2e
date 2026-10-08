"""Page objects — one per screen, exposing locators and interactions."""
from .base import BasePage
from .library import LibraryPage
from .reader import BookReaderPage
from .login import LoginPage, SetupPage
from .settings import SettingsPage, UsersTab
from .system_detail import SystemDetailPage

__all__ = [
    "BasePage",
    "BookReaderPage",
    "LibraryPage",
    "LoginPage",
    "SettingsPage",
    "SetupPage",
    "SystemDetailPage",
    "UsersTab",
]
