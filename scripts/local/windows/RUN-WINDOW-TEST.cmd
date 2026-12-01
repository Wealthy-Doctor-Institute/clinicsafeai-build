@echo off
rem git can update this file while it runs, and cmd reads a batch file as it goes: run a copy.
if /i "%~1"=="--copy" goto :start
copy /y "%~f0" "%TEMP%\clinicsafeai-window-test.cmd" >nul
"%TEMP%\clinicsafeai-window-test.cmd" --copy "%~dp0"
:start
title ClinicSafeAI - window test
cd /d "%~2..\..\.."
echo Getting the latest fixes...
git fetch origin "+refs/heads/main:refs/remotes/origin/main"
git checkout -B main origin/main
git log -1 --oneline
echo.
echo A ClinicSafeAI window opens for up to 5 minutes and tests itself with an invented note.
echo Do not click in it. Your own ClinicSafeAI records are not touched.
".venv\Scripts\python.exe" -X faulthandler "scripts\local\windows\window_diag.py"
echo Finished with exit code %errorlevel%. Results: %CD%\_local_build\logs\window-diag-report.txt
pause
