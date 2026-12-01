@echo off
rem git can update this file while it runs, and cmd reads a batch file as it goes: run a copy.
if /i "%~1"=="--copy" goto :start
copy /y "%~f0" "%TEMP%\clinicsafeai-build-installer.cmd" >nul
"%TEMP%\clinicsafeai-build-installer.cmd" --copy "%~dp0"
:start
title ClinicSafeAI - build and test the Windows installer
cd /d "%~2..\..\.."
echo Building and testing the ClinicSafeAI Windows installer. This takes about 1 to 2 hours.
echo Leave this window open.
echo  - If Windows asks for permission to install Tesseract or Inno Setup, click Yes.
echo  - Near the end a ClinicSafeAI window opens and closes by itself for a test: do not click in it.
echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~2build_windows.ps1"
echo.
echo Finished. Installer files: %CD%\_local_build\release
echo The file to send people is ClinicSafeAI-1.3.0-Windows.zip in that folder.
explorer "%CD%\_local_build\release"
echo Step results: %CD%\_local_build\logs\status.txt
pause
