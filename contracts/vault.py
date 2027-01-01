"""Vault states and errors shared by the vault (Dev 1) and the engine service (Dev 3).

Spec R7 and section 9.4. The codes are stable, safe to log, and are the `code` of the API
`Problem` the service returns. An error never carries a PIN, a passphrase, a token or a value.
"""

from __future__ import annotations

from enum import Enum


class VaultState(str, Enum):
    NOT_SET_UP = "not_set_up"    # no vault on this computer yet: setup or recovery comes first
    LOCKED = "locked"            # a vault exists and nobody has signed in since start or lock. The status
    #                              adds `unlock_with` (0.19.0): the password, or the PIN after a lock; and
    #                              `recovery_needed` when this computer holds no way in (0.11.0)
    UNLOCKED = "unlocked"        # tokens can be issued and, with the PIN again, names restored


# code -> HTTP status used by the engine service
VAULT_ERROR_STATUS: dict[str, int] = {
    "vault_not_set_up": 409,     # the action needs a vault and none exists
    "vault_exists": 409,         # setup was called but a vault is already there
    "vault_locked": 423,         # the action needs an unlocked vault
    "wrong_pin": 403,
    "pin_locked": 423,           # with a vault of 1.7.1 or earlier, whose PIN is its first step: as password_locked
    # 0.19.0 (F-08): a password opens the vault; the PIN opens it again after a lock in the same run of the app
    "wrong_password": 403,
    "password_locked": 423,      # five wrong passwords, then each further one: wait `retry_after_seconds` (spec 9.4, F-34)
    "password_needed": 423,      # the PIN is not enough: the app was closed, twelve hours passed, or five wrong PINs
    "invalid_password": 422,     # a new password does not meet the rule
    "no_pin": 409,               # a vault put back from an earlier version's copy has no PIN until one is chosen
    "recovery_failed": 403,      # the recovery passphrase did not open this vault
    "recovery_locked": 423,      # five wrong recovery passphrases: wait `retry_after_seconds` (0.6.0)
    "invalid_pin": 422,          # a new PIN does not meet the format rule
    "invalid_retention": 422,    # the retention period is missing or out of range (no default, D-8)
    "invalid_token": 422,        # per-patient deletion needs a patient token
    # 0.11.0 (D-52): a vault that is here while the way into it is not
    "recovery_needed": 409,      # the vault exists but this computer holds no key or PIN that opens it
    #                              (new computer or profile, key-store entries missing or unreadable):
    #                              the recovery passphrase opens it. Before 0.11.0: vault_not_set_up
    "vault_other_version": 409,  # the vault was written by another version of the app: install the newest
    "vault_damaged": 409,        # the vault file or its recovery record is damaged or cut off; no PIN and no passphrase is
    #                              wrong, and none is counted: a copy put back opens it (F-36)
    "key_store_unavailable": 503,  # the operating system key store did not answer; nothing was changed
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
