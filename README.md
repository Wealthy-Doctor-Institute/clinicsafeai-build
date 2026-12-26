# ClinicSafeAI

ClinicSafeAI hides patient identifiers in clinical files before you use them with an AI assistant, and puts the real
names back in the answer afterwards. It runs on your own Windows PC or Mac and works without an internet connection.

**For testing only. Use invented files, never a real patient's.** The app has not been tested on real clinical notes
yet, and a person has to read every file before sharing it.

## Download

**[Get the newest version](https://github.com/Wealthy-Doctor-Institute/clinicsafeai-build/releases/latest)**

| Your computer | What to download | How to install |
| --- | --- | --- |
| **Windows** 10 or 11, 64-bit | The `Setup` `.exe` and **every** `.bin` file next to it, into one folder | Keep the names as they are, then open the `.exe` |
| **Mac** with Apple silicon, macOS 14 or later | The `.dmg` file | Open it and drag ClinicSafeAI into Applications |

- Allow about 6 GB of free space.
- Disk encryption must be on: BitLocker or Device encryption on Windows, FileVault on a Mac. The app does not start
  without it.
- Windows and macOS ask once before they open the app, because it is not signed by a known publisher yet.
- A newer version updates your saved names the first time it opens them. Do not go back to an older version afterwards.

Step by step, with help for when something goes wrong: [docs/install/INSTALL.md](docs/install/INSTALL.md).

## What it reads

Word, Excel, CSV, PDF, text and JSON files, pasted text, and pictures or scanned pages. A download has the same type as
the file you added.

## This repository

The code the installers are built from. Each installer on the Releases page was built and tested here, on the
[Actions](https://github.com/Wealthy-Doctor-Institute/clinicsafeai-build/actions) page. Development happens elsewhere, so
changes made here are replaced by the next version.

| Folder | Contents |
| --- | --- |
| `deid/` | Finding and replacing identifiers, the check before release, the encrypted store of names |
| `documents/` | Reading and writing each file type |
| `app/` | The local service, the screens, the app window |
| `contracts/` | The types the three parts share |
| `tests/` | The tests; every note and name in them is invented |

Running it from the code: [docs/SETUP.md](docs/SETUP.md). Comments that name a design document, a decision (`D-…`) or
`CLAUDE.md` point to files that are not part of this copy.
