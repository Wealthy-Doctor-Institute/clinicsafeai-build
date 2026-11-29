"""Test session setup.

The tests run on the rules detector, which needs only the spaCy model installed from
requirements-dev.txt. There is no model bundle with a SHA-256 manifest in a test checkout, so the
tests opt in to loading spaCy unverified. Product builds never set this variable (SEC-2).
"""

import os

os.environ.setdefault("DEID_DEV_UNVERIFIED_MODELS", "1")
