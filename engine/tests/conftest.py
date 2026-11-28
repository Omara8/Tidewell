"""Shared test set-up.

The recorded replays (tests/replays) were made before 0.6.0's realism check, so they hold no Fixer replies for what
it hears: tests run with it off unless a test turns it on. tests/test_060_players.py tests the check itself."""

import pytest

from tidewell import settings as settings_module


@pytest.fixture(autouse=True)
def realism_check_off_for_replays(monkeypatch):
    monkeypatch.setitem(settings_module.DEFAULT_SETTINGS, "realism_rounds", 0)
