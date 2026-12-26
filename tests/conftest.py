"""Test session setup.

The tests run on the rules detector, which needs only the spaCy model installed from
requirements-dev.txt. There is no model bundle with a SHA-256 manifest in a test checkout, so the
tests opt in to loading spaCy unverified. Product builds never set this variable (SEC-2).
"""

import os

os.environ.setdefault("DEID_DEV_UNVERIFIED_MODELS", "1")


def pytest_make_parametrize_id(config, val, argname):
    """A long text parameter (80,000 characters in the slow-pattern tests) is named by its start, length
    and a short hash: pytest puts every test's name in an environment variable, which Windows limits to
    32,767 characters (installer build of 2026-12-12)."""
    if isinstance(val, (str, bytes)) and len(val) > 60:
        import hashlib
        raw = val.encode("utf-8", "replace") if isinstance(val, str) else val
        head = val[:20] if isinstance(val, str) else val[:20].decode("latin-1")
        return f"{head!r}...{len(val)}chars-{hashlib.sha256(raw).hexdigest()[:8]}"
    return None
