# ClinicSafeAI downloads

ClinicSafeAI replaces patient identifiers in clinical documents with codes, on your own computer,
before you use an AI assistant. Later it puts the real names back into the assistant's answer.
Nothing is sent anywhere until you copy or download a checked file.

This page holds the installers only. The source code is not published here.

## Download

Open **[Releases](../../releases/latest)** and download the file for your computer:

| Computer | Download |
|---|---|
| Windows 10 or 11 (64-bit) | `ClinicSafeAI-Setup-__VERSION__.exe` |
| Mac with Apple silicon (M1 or later), macOS 14 or later | `ClinicSafeAI-__VERSION__.dmg`. If a `.dmgpart` file is listed beside it, download that too, into the same folder, then open the `.dmg` |

Each installer is about 2 GB, because the checking models are included and the app works offline.

## Install

Step-by-step instructions: [INSTALL.md](INSTALL.md).

- The apps are not yet signed with a paid certificate. On Windows, if a blue window says
  "Windows protected your PC", click **More info**, then **Run anyway**. On a Mac, the first time,
  open System Settings > Privacy & Security, click **Open Anyway**, then **Open**.
- The app starts only on an encrypted disk: BitLocker or Device encryption on Windows, FileVault on a Mac.

## Check a download

`SHA256SUMS.txt` in each release lists the SHA-256 checksum of every file.
Windows: `certutil -hashfile ClinicSafeAI-Setup-__VERSION__.exe SHA256`. Mac: `shasum -a 256 ClinicSafeAI-__VERSION__.dmg`.
