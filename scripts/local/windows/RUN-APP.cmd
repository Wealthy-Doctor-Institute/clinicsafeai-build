@echo off
rem git can update this file while it runs, and cmd reads a batch file as it goes: run a copy.
if /i "%~1"=="--copy" goto :start
copy /y "%~f0" "%TEMP%\clinicsafeai-run-app.cmd" >nul
"%TEMP%\clinicsafeai-run-app.cmd" --copy "%~dp0"
:start
title ClinicSafeAI - open the app with the latest fixes
cd /d "%~2..\..\.."
if not exist ".venv\Scripts\python.exe" (echo This computer is not set up yet. Run SETUP.cmd in this folder first. & pause & exit /b 1)
if not exist _local_build mkdir _local_build
echo Getting the latest fixes...
git fetch origin "+refs/heads/main:refs/remotes/origin/main"
git diff --quiet
if errorlevel 1 (
  echo Local edits found. Saving a copy in _local_build and setting them aside...
  git diff > "_local_build\local-edits-set-aside-%RANDOM%.patch"
  git stash push -m "set aside by RUN-APP.cmd"
)
git checkout -B main origin/main || (echo Could not update this folder. Send Claude a screenshot of this window. & pause & exit /b 1)
git log -1 --oneline
echo Building the screen...
pushd app\ui
if not exist node_modules call npm ci
call npm run build || (echo The screen did not build. Send Claude a screenshot of this window. & popd & pause & exit /b 1)
popd
echo Opening ClinicSafeAI. The first start takes about a minute while the checks load.
".venv\Scripts\python.exe" -m app.launcher
echo ClinicSafeAI closed with code %errorlevel%.
pause
