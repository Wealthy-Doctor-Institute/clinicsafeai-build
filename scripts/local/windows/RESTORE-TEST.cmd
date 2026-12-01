@echo off
title ClinicSafeAI - restore test
cd /d "%~dp0..\..\.."
echo Choose the downloaded file that would not restore. This takes up to a minute for a PDF...
".venv\Scripts\python.exe" "scripts\local\windows\restore_diag.py" %*
echo.
echo Done. Tell Claude it finished.
pause
