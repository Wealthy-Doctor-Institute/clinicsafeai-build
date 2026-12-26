"""Loggers that can quote a file's content write nothing (CLAUDE.md invariant 3, SEC-3).

Pillow prints a picture's tags (an Artist name) at DEBUG, pdfminer quotes values it could not parse. The
privacy engine silences the other libraries (deid/audit.py); this package does not import deid.
"""

import logging

for _name in ("PIL", "pdfminer", "pypdfium2", "openpyxl"):
    logging.getLogger(_name).setLevel(logging.CRITICAL + 1)
    logging.getLogger(_name).propagate = False
