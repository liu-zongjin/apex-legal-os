"""Recognize on-disk Chromium profile roots used by the court service."""

from pathlib import Path, PureWindowsPath
import re


COURT_SERVICE = Path('data/court_online_service')
CHROMIUM_PROFILE = COURT_SERVICE / 'browser-profile'
CHROMIUM_ACCOUNT_PROFILES = COURT_SERVICE / 'browser-profiles'
CHROMIUM_LINKS = frozenset(('RunningChromeVersion', 'SingletonSocket', 'SingletonCookie', 'SingletonLock'))
ACCOUNT_ID = re.compile(r'legacy|acct_[0-9a-f]{16}')


def is_court_browser_profile(relative):
    name = relative.name.lower() if isinstance(relative, PureWindowsPath) else relative.name
    return (relative == CHROMIUM_PROFILE
            or (relative.parent == CHROMIUM_ACCOUNT_PROFILES and ACCOUNT_ID.fullmatch(name) is not None))


def is_chromium_bookkeeping_link(relative):
    return relative.name in CHROMIUM_LINKS and is_court_browser_profile(relative.parent)
