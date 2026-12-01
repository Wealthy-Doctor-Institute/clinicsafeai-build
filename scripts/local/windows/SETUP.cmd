@echo off
rem git can update this file while it runs, and cmd reads a batch file as it goes: run a copy.
if /i "%~1"=="--copy" goto :start
copy /y "%~f0" "%TEMP%\clinicsafeai-setup.cmd" >nul
"%TEMP%\clinicsafeai-setup.cmd" --copy "%~dp0"
:start
title ClinicSafeAI - set up this computer for development
cd /d "%~2..\..\.."
echo Setting up ClinicSafeAI in %CD%
echo This takes 10 to 30 minutes, most of it downloads. It needs the internet.
echo.
where git >nul 2>nul || (echo Git is missing. Install it with:  winget install Git.Git   then run this again. & pause & exit /b 1)
where node >nul 2>nul || (echo Node.js is missing. Install it with:  winget install OpenJS.NodeJS.LTS   then run this again. & pause & exit /b 1)
py -3.12 --version >nul 2>nul || (echo Python 3.12 is missing. Install it with:  winget install Python.Python.3.12   then run this again. & pause & exit /b 1)
echo [1/4] Python environment and packages
if not exist ".venv\Scripts\python.exe" py -3.12 -m venv .venv || goto :fail
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements-dev.txt -r requirements-build.txt || goto :fail
echo [2/4] The screen
pushd app\ui
call npm ci || (popd & goto :fail)
call npm run build || (popd & goto :fail)
popd
echo [3/4] The checked models, about 1.7 GB
if exist "models\MANIFEST.json" (echo Already here.) else (".venv\Scripts\python.exe" scripts\fetch_models.py --out models || goto :fail)
echo [4/4] Text recognition for pictures and scanned pages
if exist "%ProgramFiles%\Tesseract-OCR\tesseract.exe" (echo Tesseract is installed.) else (winget install --id UB-Mannheim.TesseractOCR -e --accept-source-agreements --accept-package-agreements || echo Tesseract did not install. Only pictures and scanned pages need it.)
echo.
echo Done. Open the app with RUN-APP.cmd in this folder.
pause
exit /b 0
:fail
echo A step failed. Send Claude a screenshot of this window.
pause
exit /b 1
