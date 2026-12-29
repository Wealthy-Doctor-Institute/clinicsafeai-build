"""What a doctor on a Mac is told (R1.3, SEC-9, D-65)."""

import importlib.util
import sys

import pytest

from app.engine import problems


@pytest.mark.parametrize("system, told", [("darwin", True), ("win32", False)])
def test_d65_a_mac_that_does_not_reach_the_server_says_where_macos_allows_it(monkeypatch, system, told):
    """macOS 15 and later: after Don't Allow, or a new version that has not been allowed yet, every connection fails at once,
    just as when the server is off."""
    monkeypatch.setattr(sys, "platform", system)
    spec = importlib.util.spec_from_file_location("problems_there", problems.__file__)
    there = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(there)
    message = there.Problem("clinic_unreachable").message
    assert ("Local Network" in message) is told and message.startswith("The clinic's server does not answer.")
