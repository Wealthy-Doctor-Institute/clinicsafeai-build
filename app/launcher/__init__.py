"""One-click launcher for ClinicSafeAI (MVP plan; spec R1.1-R1.3, R1.6).

`python -m app.launcher` from a source checkout, ClinicSafeAI.cmd / ClinicSafeAI.command for a
double click in a source checkout, or the built app (scripts/build_launcher.py, PyInstaller).
It imports app.engine only; deid/ and documents/ are wired by app/engine (WORKSTREAMS.md rule 2).
"""
