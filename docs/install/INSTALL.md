# Installing ClinicSafeAI

Download all the installer files for your computer into the same folder. Leave their names
unchanged. After installation ClinicSafeAI works without an internet connection.

| Your computer | The file you receive |
|---|---|
| Windows 10 or 11 | `ClinicSafeAI-Setup-1.8.1.exe` and every accompanying `.bin` file |
| Mac with Apple silicon (M1 or later), macOS 14 (Sonoma) or later | `ClinicSafeAI-1.8.1.dmg` and any accompanying `.dmgpart` files |

A Mac with an Intel processor, or with macOS 13 or earlier, cannot run ClinicSafeAI: the app does not
open there. To see what a Mac has, open the Apple menu and choose **About This Mac** (Chip: Apple M1 or
later; macOS: 14 or later).

One computer can also be the server for the whole clinic, so that everyone shares the same names and finds each
other's files: see `SERVER.md`.

## Before you start (once)

ClinicSafeAI keeps patient names in an encrypted file on this computer, so it only starts when the
computer's disk encryption is on.

- **Windows:** Settings, then Privacy & security, then Device encryption (or BitLocker drive
  encryption). Turn it on and wait until it says it is finished.
- **Mac:** System Settings, then Privacy & Security, then FileVault. Turn it on and wait until it
  is finished.

You also need about 6 GB of free space.

On Windows Home, BitLocker is not offered and **Device encryption** is there only on computers
that support it. If Settings shows neither, this computer cannot be encrypted with Windows Home,
and ClinicSafeAI will not start on it: see "If ClinicSafeAI does not start" below.

## Windows

1. Double-click `ClinicSafeAI-Setup-1.8.1.exe`.
2. If a blue window says "Windows protected your PC", click **More info**, then **Run anyway**.
   This appears only the first time.
3. Wait while it installs. ClinicSafeAI starts by itself when it is done.
4. Next time, double-click the **ClinicSafeAI** icon on your desktop.

Setup reads the numbered `.bin` files automatically. Only open the `.exe`.

## Mac

1. Double-click `ClinicSafeAI-1.8.1.dmg`. If you received it with a second file
   (`ClinicSafeAI-1.8.1.002.dmgpart`), keep both in the same folder first.
2. In the window that opens, drag the **ClinicSafeAI** icon onto the **Applications** folder.
3. Open your Applications folder and double-click **ClinicSafeAI**.
4. The Mac says that Apple could not check ClinicSafeAI, because the app is not registered with Apple yet. Click **Done**,
   not **Move to Trash**. Within an hour, open **System Settings**, then **Privacy & Security**, scroll down to the
   line about ClinicSafeAI, click **Open Anyway**, then **Open Anyway** (or **Open**) once more, and type the password you
   use to log in to this Mac. If it asks for an administrator, your IT support has that password. This appears once for
   each version.
5. Only if you used an earlier version on this Mac: the first time the new version opens, the Mac
   may show "ClinicSafeAI wants to use your confidential information stored in "ClinicSafeAI" in your
   keychain", up to three times in a row. This is the Mac's own Keychain, where ClinicSafeAI keeps the
   key that locks your saved names. Each time, type the password you use to log in to this Mac (not
   your ClinicSafeAI PIN) and click **Allow**. After that it does not ask again. If you closed the
   window, or the Mac did not accept the password, ClinicSafeAI shows **Use your recovery
   passphrase**. To let the Mac ask again, click **Back**, enter your ClinicSafeAI PIN and click
   **Unlock**. Your recovery passphrase is the other way in. See "If you cannot unlock ClinicSafeAI".

## If ClinicSafeAI does not start

**"ClinicSafeAI can't start: this computer's drive is not encrypted" (Windows) or "FileVault is off
or still working on this Mac".** The disk encryption from "Before you start" is off, or has not
finished yet. Turn it on, wait until it says it is finished (on a Mac this can take hours on a full
disk), then open ClinicSafeAI again. ClinicSafeAI has no setting to skip this check.

- Windows: open Settings and search for "encryption". If you find neither **Device encryption** nor
  **BitLocker**, the computer runs Windows Home on hardware that Windows does not encrypt. To see
  why, open the Start menu, type "System Information", right-click it, choose **Run as
  administrator** and read the line **Device Encryption Support**. The ways forward are an upgrade
  to Windows Pro, which has BitLocker, or another computer. Ask your IT support.

**Windows: "Windows protected your PC" (blue window).** Click **More info**, then **Run anyway**.

**Windows 11: a window says the app was blocked and there is no "Run anyway".** This is Smart App
Control, which stops apps that are not signed by their publisher, and ClinicSafeAI's installer is
not signed yet. It has no exception for one app. Ask your IT support whether Smart App Control can
be turned off on this computer (Windows Security, then App & browser control, then Smart App
Control settings), or use a computer where it is off.

**Mac: ClinicSafeAI does not open at all, or the Mac says the app needs a newer macOS or is not
supported on this type of Mac.** Check the table at the top: an Intel Mac, or macOS 13 or earlier,
cannot run ClinicSafeAI. If you received two files, both must be in the same folder before you open
the `.dmg`.

**Mac: a window says the Mac cannot check the app.** Click **Done**, not **Move to Trash**, and go on as in step 4
under "Mac". If there is no line about ClinicSafeAI under **Privacy & Security**, it has been more than an hour:
double-click ClinicSafeAI once more, click **Done**, then look again. If ClinicSafeAI is in the Trash now, drag it from the
disk image to **Applications** again.

**"ClinicSafeAI is already open, or is still starting or closing."** The app opens once at a time, and
the first start can take a minute. Look for its window among your open windows. If you just closed it,
wait a moment and open it again.

**"ClinicSafeAI has stopped."** Close the window and open ClinicSafeAI again. Files that were open need
to be added again; your saved names are kept.

**The window opens and stays on "Starting..." for more than three minutes.** Close it and open
ClinicSafeAI again. If it happens again, tell your contact which system you have (Windows 10 or 11,
Home or Pro; or the Mac's chip and macOS version) and the exact words on the screen.

## If you cannot unlock ClinicSafeAI

**ClinicSafeAI asks for a password and you only know a PIN.** The password opens ClinicSafeAI when it starts. The PIN opens it
again after a lock, until ClinicSafeAI is closed, twelve hours have passed or a wrong PIN was typed five times.

**"That password was not accepted."** The password is the one you chose for ClinicSafeAI on this computer. It is not the
password of the computer, and not your sign-in at the clinic's server. After five wrong passwords ClinicSafeAI waits five
minutes, and after each further wrong one longer: 15 minutes, then an hour each time. If you no longer know it, click
**Forgot the password, or new computer?** and use your recovery passphrase.

**You no longer know the PIN.** Sign in with the password, open **Settings** and choose a new PIN there.

**After an update from version 1.7.1 or earlier** ClinicSafeAI asks for your PIN once more and then for a new password. Nothing
that was saved is changed. On a Mac that once ran version 1.3.0 or earlier, the Mac may ask for its own password after that: an
entry of the old version is removed. Click **Allow**. With **Deny**, ClinicSafeAI works all the same and tries again at a later start.

**ClinicSafeAI shows "Use your recovery passphrase" and says that this computer does not have the key
to your saved names.** Your saved names are on this computer, but the key that opens them is kept by
the computer itself, and it is not there: this is a new computer, your computer account was changed,
or the computer did not pass the key on. Neither password nor PIN can open the saved names until the key is back.

- On a Mac that ran an earlier version of ClinicSafeAI: click **Back**, enter your PIN and click
  **Unlock**. When the Mac shows "ClinicSafeAI wants to use your confidential information", type
  the password you use to log in to this Mac and click **Allow**, each time it asks (up to three
  times). ClinicSafeAI then asks you to choose a password.
- Otherwise: enter your recovery passphrase, and choose a new password and PIN.

**"That recovery passphrase did not work."** The recovery passphrase is the code of eight groups of
four characters that ClinicSafeAI showed once, when it was set up. It is not your password or PIN, and not the
password of the computer. If ClinicSafeAI was set up more than once on this computer, only the
passphrase from the last time works. After five wrong passphrases ClinicSafeAI waits five minutes.
If you copied the saved names here from another computer or a backup, the file `vault.db.recovery` has to
be beside `vault.db`: without it no passphrase works.

**"The names saved on this computer were written by another version of ClinicSafeAI."** An older
version cannot open what a newer one saved. Install the newest version, then try again.

**"The file with the saved names is damaged."** A power cut, a full or failing disk or a broken copy did
this. Your password and your recovery passphrase still work. Close ClinicSafeAI, move every file whose name starts
with `vault.db` to another folder and keep them, then put back `vault.db` and `vault.db.recovery` from your
copy (*A copy of your saved names*, below; on a Mac, Time Machine has one). Names saved after the copy was made
are not in it. Is there a file `vault.db.before-update` among them? ClinicSafeAI makes that copy itself before an
update changes the saved names: without a copy of your own, rename it to `vault.db` and put it back with
`vault.db.recovery`.

**"ClinicSafeAI could not get the key to your saved names from this computer."** The computer did not
answer. Nothing was changed. Close ClinicSafeAI and open it again. On a Mac, if a window asks for a
password, type the one you use to log in to this Mac.

### Starting again

If you have neither the password nor the recovery passphrase, the names saved on this computer cannot be
opened again, by anyone. ClinicSafeAI can be set up again from the start. Files you shared before
keep their codes, and **Restore names** can no longer put names back into answers to those files.

1. Close ClinicSafeAI.
2. Open the folder where ClinicSafeAI keeps its saved names:
   - Windows: press the Windows key and R together, type `%LOCALAPPDATA%\ClinicSafeAI` and press Enter.
   - Mac: in Finder, open the **Go** menu, choose **Go to Folder**, type
     `~/Library/Application Support/ClinicSafeAI` and press Return.
3. Delete every file whose name starts with `vault.db` (there are usually two: `vault.db` and
   `vault.db.recovery`). Leave the other files.
4. Open ClinicSafeAI. It shows the set-up screen: choose a password and a PIN, and write down the new recovery
   passphrase. On a Mac that ran an earlier version, the Mac may ask for its password once more;
   either answer is fine.

## A copy of your saved names, and a new computer

ClinicSafeAI keeps the saved names on this computer only and makes no copy of them. If the computer breaks or is lost, they
are gone, and **Restore names** can no longer put names back into the files you shared. (Is your clinic's server in use? Then
the clinic's names are there: see *Copies of the saved names* in `SERVER.md`.)

To make a copy, for example once a week:

1. Close ClinicSafeAI.
2. Open its folder, as in step 2 of *Starting again* above.
3. Copy **both** `vault.db` and `vault.db.recovery` to a drive that is kept in another place. Without `vault.db.recovery`,
   nothing opens the copy on another computer.

The copy is encrypted. On another computer it opens only with your recovery passphrase, so keep that somewhere else than the
copy. Names saved after the copy was made are not in it, and a patient you delete later is still in it: replace old copies.

Time Machine on a Mac copies this folder with everything else. File History in Windows does not, unless you add the folder.

To use the names on a new computer: install ClinicSafeAI there and open it once, close it **before you set it up**, put both
files into its folder, and open it again. It says that this computer does not have the key: enter your recovery passphrase, and
choose a password and a PIN. If ClinicSafeAI was already set up on the new computer, its own names would be lost: copy its two files somewhere
else first. From then on work on one of the two computers only: names saved on one do not reach the other.

## First start

The first start takes up to a minute. The ClinicSafeAI window opens and says what it is doing, then
shows the app. Nothing is sent over the internet: everything runs on this computer.

1. Choose a password (10 or more characters; a few words are fine). It opens ClinicSafeAI each time it starts.
2. Choose a PIN (6 or more characters), which opens it again after a lock, and how long names are kept.
3. Write down the recovery passphrase it shows and keep it somewhere safe. It is the only way back
   in if you forget the password.

## Using it

1. In **New file**, drop one or more files (text, Word, Excel, CSV, JSON, PDF, or a PNG, JPEG or TIFF
   picture; up to 50 at a time), or paste the note into the box below. Older Word and Excel files (`.doc`, `.xls`) must
   first be saved as `.docx` or `.xlsx`. A long record can take several minutes; the screen shows how
   far it is, and you can check another file meanwhile.
2. If the file says **Needs your check**, the panel on the right lists what to decide, with the first one
   open: **Keep it hidden** replaces it with a code, **Show it as written** leaves it as it is. Either way
   it leaves the list, and you can change your mind by clicking the word again. Click anything the check
   missed in the **Original** to replace it.
3. Read what is **To share**, tick the confirmation and click **Approve**. If you notice something
   afterwards, click **Change this file**: your decisions stay, and you approve it again.
4. Click **Download for AI** and choose where to save it. You get the same kind of file you dropped
   (Word gives Word, Excel gives Excel, PDF gives PDF). Upload that file to your AI service.
5. To put the real names back into the AI's answer, paste it into **Restore names** and enter your PIN.

**Dashboard** shows how many files you checked, what was hidden in them, what you decided, and whether
everything that protects the names is in place. It is counted on this computer, from dates and numbers
only.

A PDF comes back with the same pages and layout, as text you can select, and **Restore names** puts every
name back into it. A download of a picture (PNG, JPEG, TIFF) is a picture: where a code such as
[PATIENT-7K3Q9F] does not fit in the place of a short name at a size that can be read, only its type is
shown, for example [PATIENT], and the screen tells you how many. For those items the name cannot be put
back later. When you give a picture or a scanned PDF to **Restore names**, the codes are read from the
picture; now and then one is not read, and the screen then lists it. For a file that must come back
complete, use the text, Word or PDF download.

When the same word or name appears in many places, the list has it once with the number of places, and
one choice covers every place (untick **All ... places** to decide one place; the arrows beside it show
each one). **Hide it in later files too** hides that name in every file you add afterwards without a
question. For an ordinary word (such as "May" the month), **Do the same in later files** also remembers
that you show it, wherever the check asks about it. Names, numbers, addresses and contact details are
never remembered as shown. **Undo** also forgets what the choice taught. What was remembered is listed in
**Settings**, under **Word lists**, where each entry can be removed. A person written two ways in two files ("Dr. Sarah Lee" and
"Lee, Sarah MD") keeps one code.

**History** lists the files you checked (no names or text, only what happened), and **Test lab**
checks the app on invented notes. Closing the ClinicSafeAI window stops the app and locks it. After 15
minutes without use ClinicSafeAI locks itself: open files are closed, a check that is running stops, and
decisions on a file you have not downloaded are made again.

## Updating and removing

- **Update:** close ClinicSafeAI, then run the new installer. On a Mac: open the new disk image, drag ClinicSafeAI onto
  **Applications**, choose **Replace**, and allow the new version as in step 4 under "Mac". A Mac that uses the clinic's
  server may also ask again whether ClinicSafeAI may find devices on the local network: click **Allow**. Your PIN and saved names stay. After
  version 1.5.1 or later has opened your saved names once, version 1.3.1 or 1.3.0 can no longer open
  them, so do not go back to it.
- **Remove on Windows:** Settings, then Apps, then ClinicSafeAI, then Uninstall. If the computer is the clinic's
  server, stop the server first: the last lines of `SERVER.md`.
- **Remove on Mac:** drag ClinicSafeAI from Applications to the Trash.

Removing the app does not delete saved names. To delete a patient's saved names, use **Settings**
in ClinicSafeAI before you remove it.

## For clinic IT

- Windows silent install, per user, no administrator rights:
  `ClinicSafeAI-Setup-1.8.1.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART`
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
  installing: `Get-FileHash ClinicSafeAI-Setup-1.8.1.exe -Algorithm SHA256` (Windows) or
  `shasum -a 256 ClinicSafeAI-1.8.1.dmg` (Mac), and compare with the list.
- The app window uses Microsoft Edge WebView2 (part of Windows 10 and 11). Without it, ClinicSafeAI
  says so and does not start; it never opens in a web browser instead. Windows Update installs it.
