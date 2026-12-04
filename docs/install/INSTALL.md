# Installing ClinicSafeAI

One file to install, no typing. Everything ClinicSafeAI needs is inside that file, and it works
without an internet connection.

| Your computer | The file you receive |
|---|---|
| Windows 10 or 11 | `ClinicSafeAI-Setup-1.3.0.exe` |
| Mac with Apple silicon (M1 or later), macOS 12 or later | `ClinicSafeAI-1.3.0.dmg` |

## Before you start (once)

ClinicSafeAI keeps patient names in an encrypted file on this computer, so it only starts when the
computer's disk encryption is on.

- **Windows:** Settings, then Privacy & security, then Device encryption (or BitLocker drive
  encryption). Turn it on and wait until it says it is finished.
- **Mac:** System Settings, then Privacy & Security, then FileVault. Turn it on and wait until it
  is finished.

You also need about 6 GB of free space.

## Windows

1. Double-click `ClinicSafeAI-Setup-1.3.0.exe`.
2. If a blue window says "Windows protected your PC", click **More info**, then **Run anyway**.
   This appears only the first time.
3. Wait while it installs. ClinicSafeAI starts by itself when it is done.
4. Next time, double-click the **ClinicSafeAI** icon on your desktop.

If you received two files (`...Setup-1.3.0.exe` and `...Setup-1.3.0-1.bin`), keep them in the same
folder and double-click the `.exe`.

## Mac

1. Double-click `ClinicSafeAI-1.3.0.dmg`. If you received it with a second file
   (`ClinicSafeAI-1.3.0.002.dmgpart`), keep both in the same folder first.
2. In the window that opens, drag the **ClinicSafeAI** icon onto the **Applications** folder.
3. Open your Applications folder and double-click **ClinicSafeAI**.
4. If the Mac says it cannot check the app: open **System Settings**, then **Privacy & Security**,
   scroll down, click **Open Anyway**, then **Open**. This appears only the first time.
5. Only if you used an earlier version on this Mac: the first time the new version opens, the Mac
   may show "ClinicSafeAI wants to use your confidential information stored in "ClinicSafeAI" in your
   keychain", up to three times in a row. This is the Mac's own Keychain, where ClinicSafeAI keeps the
   key that locks your saved names. Each time, type the password you use to log in to this Mac (not
   your ClinicSafeAI PIN) and click **Allow**. After that it does not ask again. If the Mac does not
   accept the password, click **Deny**, then **Forgot your PIN, or new computer?** in ClinicSafeAI and
   use your recovery passphrase.

## First start

The first start takes up to a minute. The ClinicSafeAI window opens and says what it is doing, then
shows the app. Nothing is sent over the internet: everything runs on this computer.

1. Choose a PIN (6 or more characters) and how long names are kept.
2. Write down the recovery passphrase it shows and keep it somewhere safe. It is the only way back
   in if you forget the PIN.

## Using it

1. In **New file**, drop a file (text, Word, Excel, PDF or CSV), or choose **Paste text** and paste
   the note.
2. Check each item marked **Needs your check**: **Keep it hidden** replaces it with a code, **Show it
   as written** leaves it as it is. Either way it leaves the list, and you can change your mind by
   clicking the word again.
3. Read the version to share, tick the confirmation and click **Approve**.
4. Click **Download for AI** and choose where to save it. You get the same kind of file you dropped
   (Word gives Word, Excel gives Excel, PDF gives PDF). Upload that file to your AI service.
5. To put the real names back into the AI's answer, paste it into **Restore names** and enter your PIN.

**History** lists the files you checked (no names or text, only what happened), and **Test lab**
checks the app on invented notes. Closing the ClinicSafeAI window stops the app and locks it.

## Updating and removing

- **Update:** run the new installer. Your PIN and saved names stay.
- **Remove on Windows:** Settings, then Apps, then ClinicSafeAI, then Uninstall.
- **Remove on Mac:** drag ClinicSafeAI from Applications to the Trash.

Removing the app does not delete saved names. To delete a patient's saved names, use **Settings**
in ClinicSafeAI before you remove it.

## For clinic IT

- Windows silent install, per user, no administrator rights:
  `ClinicSafeAI-Setup-1.3.0.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART`
- Program folder: `%LOCALAPPDATA%\Programs\ClinicSafeAI` (Windows), `/Applications/ClinicSafeAI.app` (Mac).
- Saved names (encrypted vault): `%LOCALAPPDATA%\ClinicSafeAI` (Windows),
  `~/Library/Application Support/ClinicSafeAI` (Mac). The key is in Windows Credential Manager or
  the login Keychain.
- The app listens on 127.0.0.1 only and makes no network connections.
- The installers are not code-signed yet (decision D-4), which is why Windows and macOS ask once
  before the first start. On a Mac the key is one login-Keychain item (service ClinicSafeAI, account
  vault-store) that the app reads without a confirmation window, as Windows Credential Manager does
  (decision D-42). The key never leaves the Keychain.
- Every release lists the SHA-256 of each file in `SHA256SUMS.txt`. Check a download before
  installing: `Get-FileHash ClinicSafeAI-Setup-1.3.0.exe -Algorithm SHA256` (Windows) or
  `shasum -a 256 ClinicSafeAI-1.3.0.dmg` (Mac), and compare with the list.
- The app window uses Microsoft Edge WebView2 (part of Windows 10 and 11). Without it, ClinicSafeAI
  says so and does not start; it never opens in a web browser instead. Windows Update installs it.
