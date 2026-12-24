"""Page objects — one per screen, exposing locators and interactions."""
from .base import BasePage
from .library import ArmoryPage, LibraryPage
from .reader import BookReaderPage
from .login import LoginPage, SetupPage
from .settings import PeoplePage, SettingsPage, UsersTab
from .system_detail import SystemDetailPage

__all__ = [
    "ArmoryPage",
    "BasePage",
    "BookReaderPage",
    "LibraryPage",
    "LoginPage",
    "PeoplePage",
    "SettingsPage",
    "SetupPage",
    "SystemDetailPage",
    "UsersTab",
]
