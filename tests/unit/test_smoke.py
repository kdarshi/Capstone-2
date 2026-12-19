import importlib

import pytest

MODULES = ["fraudcopilot.settings", "fraudcopilot.errors"]


@pytest.mark.parametrize("mod", MODULES)
def test_imports(mod):
    importlib.import_module(mod)


def test_redaction_scrubs_key_shapes():
    from fraudcopilot.settings import redact
    assert "sk-or-abcdef123456" not in redact("key=sk-or-abcdef123456 here")
    assert "Bearer" not in redact("Authorization: Bearer abcdefgh12345").replace("[REDACTED]", "")
