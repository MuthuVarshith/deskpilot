"""W-6: an invented key goes into Credential Manager and out again. Windows only."""

import sys

import pytest

if sys.platform != "win32":
    pytest.skip("NOT TESTED: needs Windows", allow_module_level=True)

from deskpilot.model_gateway import keys
from deskpilot.model_gateway.gateway import ProviderError

KEY = "nvapi-Q7hT2kLm9XwPz4RbN8vYc3JdF6sGaE1u"          # invented


def test_a_key_is_saved_read_and_removed(monkeypatch):
    monkeypatch.setattr(keys, "SERVICE", "DeskPilot-test")          # never a real entry
    with pytest.raises(ProviderError, match="NO_KEY"):
        keys.read("nvidia")
    keys.store().set_password(keys.SERVICE, "nvidia", KEY)
    try:
        assert keys.read("nvidia") == KEY
    finally:
        keys.store().delete_password(keys.SERVICE, "nvidia")
    with pytest.raises(ProviderError, match="NO_KEY"):
        keys.read("nvidia")
