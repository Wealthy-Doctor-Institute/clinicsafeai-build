# ClinicSafeAI one-click launcher

The launcher starts ClinicSafeAI on this computer and opens it in the browser. A small window
shows what it is doing ("Checking this computer", "Checking the models", "Loading the models"),
then offers **Open ClinicSafeAI** and **Quit**. Closing the window stops ClinicSafeAI and locks the
vault. Nothing is reachable from other computers: the engine listens on 127.0.0.1 only, with a new
token for every start (CLAUDE.md invariant 10).

## Before the first start

| Check | Windows | macOS | If it fails |
|---|---|---|---|
| Disk encryption (R1.6) | BitLocker or Device encryption on the drive that holds the vault | FileVault on, finished | The app does not start and says how to turn it on |
| Key store | Windows Credential Manager (your user account) | Login Keychain | The app does not start |
| Models | A `models` folder with `MANIFEST.json` next to `ClinicSafeAI.exe` | A `models` folder next to `ClinicSafeAI.app` | The app does not start; every model file is SHA-256 checked |
| Text recognition (pictures and scanned pages, D-32, D-40) | Bundled in the `tesseract` folder next to `ClinicSafeAI.exe` | Bundled inside the app (`Contents/Frameworks/tesseract`) when built with `--tesseract build/tesseract-macos`; otherwise Tesseract from Homebrew on that Mac | The app starts; pictures and scanned pages are not read, a page with no text blocks the file, and PDF or picture downloads are not offered |

The builds are not signed yet (decision D-4). The first time: on Windows, SmartScreen shows
"Windows protected your PC": choose **More info**, then **Run anyway**. On macOS, right-click
`ClinicSafeAI.app`, choose **Open**, then **Open** again.

The first start takes up to a minute while the models load; later files are checked in seconds.

## Ways to start it

| Setup | How |
|---|---|
| Built app (no Python needed) | Double-click `ClinicSafeAI.exe` (Windows) or `ClinicSafeAI.app` (macOS) |
| Source checkout with `.venv` and `models/` at the repository root | Double-click `app/launcher/ClinicSafeAI.cmd` (Windows) or `app/launcher/ClinicSafeAI.command` (macOS) |
| Terminal | `python -m app.launcher` (window), `python -m app.launcher --headless` (no window; prints the address) |

The model folder is found in this order: `DEID_MODELS_DIR`, a `models` folder next to the app (or at
the repository root from source), then `models` in the vault folder
(`%LOCALAPPDATA%\ClinicSafeAI` or `~/Library/Application Support/ClinicSafeAI`).

## Building the app

Build on the system the app is for (PyInstaller does not cross-build):

```bash
pip install -r requirements-dev.txt -r requirements-build.txt
cd app/ui && npm ci && npm run build && cd ../..
python scripts/fetch_models.py --out models          # once, needs the network
python scripts/build_launcher.py --models models --zip
# Windows: bundle text recognition from a Tesseract 5 installation (UB Mannheim installer or choco install tesseract)
python scripts/build_launcher.py --models models --tesseract "C:/Program Files/Tesseract-OCR" --zip
# macOS: the same from pinned packages built for macOS 11; the build stops when a file in the app needs a newer macOS (D-57)
python scripts/mac_tesseract.py build/tesseract-macos
python scripts/build_launcher.py --models models --tesseract build/tesseract-macos --zip
```

`--tesseract` copies `tesseract.exe`, its DLLs, the English language data and the output settings
into `dist/ClinicSafeAI/tesseract/` (training tools, other languages and the uninstaller are left
out) with a NOTICE for its Apache-2.0 licence; sign them with the rest (docs/SIGNING.md). The built
app runs only that copy or an installed Tesseract, never one found through the PATH.

Output: `dist/ClinicSafeAI/` with `ClinicSafeAI.exe` and `models/` (Windows), or
`dist/ClinicSafeAI.app` with `dist/models/` (macOS), and `dist/ClinicSafeAI-<system>-<machine>.zip`.
The build copies the models and checks them against `MANIFEST.json`; it never downloads them.

The desktop workflow (`.github/workflows/desktop.yml`) builds the app on Windows and macOS, starts it
with `--self-test-vault` (rules only, then with the verified models found next to the app), opens and
closes the window,
and uploads the app with its models folder for seven days.

## Installers for clinics (D-34)

Physicians get one file and no terminal: `ClinicSafeAI-Setup-<version>.exe` (Windows) or
`ClinicSafeAI-<version>.dmg` (macOS). Build them on the matching system after the app:

```bash
python scripts/build_launcher.py --models models
python scripts/build_installer.py          # Windows needs Inno Setup 6: choco install innosetup
```

Or run the **installers** workflow from the Actions tab (a tag `v*` also makes a draft release).
It installs each file on a clean runner and runs the installed app's self-test before upload. The
guide to send with the file is `docs/install/INSTALL.md`.

## Self-test

```bash
ClinicSafeAI --self-test        # starts, checks health, the review screen and the vault status, stops
```

It prints one line per check and no address, token or document content. Text recognition is
reported; `--require-text-recognition` makes it a failed check (the build workflow uses it). `--self-test-vault` also
sets up a vault and de-identifies a synthetic note; it runs only in the build workflow (`CI=true`),
because it would replace the vault key in this computer's key store.

## Development switches

For development and the test workflows only, never on a physician's computer (like
`DEID_DEV_UNVERIFIED_MODELS`): `DEID_DEV_ALLOW_UNENCRYPTED_DISK=1` (start without disk encryption,
with a warning), `DEID_DEV_MEMORY_KEYSTORE=1` (vault key in memory, lost at quit), and `--rules-only`
together with `DEID_DEV_UNVERIFIED_MODELS=1` (no models).
