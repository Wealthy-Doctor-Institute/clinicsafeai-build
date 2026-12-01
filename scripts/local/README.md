# Working on ClinicSafeAI from any computer

These scripts set up a clone of this repository for development and run the same steps on Windows
and macOS. Everything they write outside the repository's own files goes to `_local_build/`, which
git ignores. Synthetic data only: none of them opens a patient file.

| Script | Windows (`scripts\local\windows\`) | macOS (`scripts/local/mac/`) |
|---|---|---|
| First-time setup: Python 3.12 environment, packages, screen build, the checked models (about 1.7 GB), Tesseract | `SETUP.cmd` | `setup.command` |
| Get the latest `main`, build the screen, open the app window; local edits are saved to `_local_build/` and set aside | `RUN-APP.cmd` | `run-app.command` |
| Build, install and test the Windows installer on this computer (1 to 2 hours) | `BUILD-WINDOWS-INSTALLER.cmd` | use `scripts/build_mac_local.sh` |
| The app window tests itself with an invented note | `RUN-WINDOW-TEST.cmd` | `python -m app.launcher --self-test-window` |
| Try to restore names in a downloaded file and log any error | `RESTORE-TEST.cmd` | `.venv/bin/python scripts/local/windows/restore_diag.py <file>` |

## A new laptop

1. Install the tools once.
   - Windows: `winget install Git.Git OpenJS.NodeJS.LTS Python.Python.3.12`
   - macOS: Homebrew from https://brew.sh; `setup.command` installs the rest.
2. Clone: `git clone https://github.com/Wealthy-Doctor-Institute/clinicsafeai.git`. Git asks you to
   sign in to GitHub the first time (on Windows a browser window opens; on macOS use
   `gh auth login`, or a personal access token as the password). Without access to the WDI
   repository, clone the backup instead (see below).
3. Double-click the setup script for your system in the folder above. It needs the internet for
   about 10 to 30 minutes, so run it before a flight, not during one.
4. Double-click `RUN-APP.cmd` or `run-app.command` to open the app.

The app refuses to start unless the disk is encrypted (BitLocker on Windows, FileVault on macOS,
R1.6). Windows Home has no BitLocker: turn on Settings > Privacy & security > Device encryption,
or use a Pro edition.

What works offline once setup has run: the app with the models, all tests
(`python -m pytest -q`), the screen tests (`cd app/ui && npm test`), and the end-to-end suites. What
needs the internet: setup, `git pull`/`push`, the installer builds on GitHub.

## Editing the code in the private repository

`Zwc-11/clinicsafeai-build` (private) has WDI's real history on `wdi/main` (and `wdi/<branch>` for
the other WDI branches); its `main` is a chain of snapshot copies for the installer builds, so edit
on `wdi/main`, never on `main`.

```bash
git clone -b wdi/main https://github.com/Zwc-11/clinicsafeai-build.git clinicsafeai
cd clinicsafeai
git remote add wdi https://github.com/Wealthy-Doctor-Institute/clinicsafeai.git
# edit, test, commit, then send the same commits to both repositories:
git push origin wdi/main
git push wdi wdi/main:main
# take what others pushed to WDI first:
git pull wdi main
```

`wdi/main` and WDI `main` share their history, so these pushes are plain fast-forwards. Run the app
from your own edits with `python -m app.launcher` (`.venv\Scripts\python -m app.launcher` on
Windows): `RUN-APP.cmd` and `run-app.command` switch the folder to `main` from GitHub and set your
uncommitted edits aside in `_local_build/`.

## Installers without a Windows PC

The installers are built on GitHub, on the personal copy `Zwc-11/clinicsafeai-build` (its Actions
minutes are not blocked by WDI's billing). From any browser: Actions > installers > Run workflow,
choose `macos` or `windows` and `release`. Each finished run leaves a draft release with the
installer, `INSTALL.md` and `SHA256SUMS.txt`. To build from your own edits, choose the branch
`wdi/main` in "Use workflow from". A Mac build takes about 25 minutes and counts as about
250 of the 2,000 free minutes a month (macOS minutes count ten times); a Windows build takes about
70 minutes and counts as about 140 (twice). Before a build, the mirror's `main` is updated to WDI `main` with
a snapshot commit; Claude does this, or see the mirror's history for the command.

## Backups of the code

- `Zwc-11/clinicsafeai-build` holds every WDI branch, with full history, under `wdi/<branch>`.
- An offline bundle (`clinicsafeai-<date>.bundle`) holds the same branches in one file:
  `git clone clinicsafeai-<date>.bundle clinicsafeai`, then
  `git remote set-url origin https://github.com/Wealthy-Doctor-Institute/clinicsafeai.git`.
