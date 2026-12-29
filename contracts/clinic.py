"""Clinic-server mode: roles and the fixed shapes of its identifiers (contract 0.16.0; R1.3, SEC-8, D-62).

One encrypted vault serves everyone who signs in. What a person may do is a set of roles, not a PIN.
"""

from __future__ import annotations

import re

# check:   add files, review, approve, download, the clinic's word lists
# restore: put real names back, search the shared files by a patient's name
# manage:  accounts, how long records are kept, deleting a patient, the activity log; no file content
ROLES: tuple[str, ...] = ("check", "restore", "manage")

LOGIN = re.compile(r"[a-z0-9][a-z0-9._-]{2,39}")     # the name typed at sign-in; compared in lower case
ACCOUNT_ID = re.compile(r"u[0-9a-f]{12}")             # random; stands for a person in the audit log
SHARED_ID = re.compile(r"f[0-9a-f]{12}")              # random; stands for a shared file in the audit log
