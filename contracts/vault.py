"""Vault states and errors shared by the vault (Dev 1) and the engine service (Dev 3).

Spec R7 and section 9.4. The codes are stable, safe to log, and are the `code` of the API
`Problem` the service returns. An error never carries a PIN, a passphrase, a token or a value.
"""

from __future__ import annotations

from enum import Enum


class VaultState(str, Enum):
    NOT_SET_UP = "not_set_up"    # no vault on this computer yet: setup or recovery comes first
    LOCKED = "locked"            # a vault exists; the PIN has not been entered since start or lock
    UNLOCKED = "unlocked"        # tokens can be issued and, with the PIN again, names restored


# code -> HTTP status used by the engine service
VAULT_ERROR_STATUS: dict[str, int] = {
    "vault_not_set_up": 409,     # the action needs a vault and none exists
    "vault_exists": 409,         # setup was called but a vault is already there
    "vault_locked": 423,         # the action needs an unlocked vault
    "wrong_pin": 403,
    "pin_locked": 423,           # five wrong PINs: wait `retry_after_seconds` (spec 9.4)
    "recovery_failed": 403,      # the recovery passphrase did not open this vault
    "recovery_locked": 423,      # five wrong recovery passphrases: wait `retry_after_seconds` (0.6.0)
    "invalid_pin": 422,          # a new PIN does not meet the format rule
    "invalid_retention": 422,    # the retention period is missing or out of range (no default, D-8)
    "invalid_token": 422,        # per-patient deletion needs a patient token
}
VAULT_ERROR_CODES = frozenset(VAULT_ERROR_STATUS)


class VaultError(Exception):
    """A refused vault action. `code` is one of VAULT_ERROR_CODES."""

    def __init__(self, code: str, retry_after_seconds: int | None = None) -> None:
        if code not in VAULT_ERROR_CODES:
            raise ValueError(f"unknown vault error code {code!r}")
        super().__init__(code)
        self.code = code
        self.retry_after_seconds = retry_after_seconds
