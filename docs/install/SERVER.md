# The clinic's server

With a server, everyone at the clinic works with the same saved names. One person checks a file and
downloads it; a colleague on another computer finds it under **Shared files** and can have it with the real
names back in it, or the original file. Each person signs in with a login, a password and six digits from an app on the phone.

You need one computer that stays on, on the clinic's own network. It can be one of the computers people
already use. The internet is not needed.

**Example.** Sarah checks a letter about Maria Gonzalez on her computer and downloads it with codes in place of names. Omar, at
another computer, opens **Shared files**, types `gonzalez`, and has three choices: the original letter exactly as Sarah added
it, the coded letter with the real names back in it, or the coded letter for an AI service. A coded file or an AI's answer that
reached him another way goes into **Restore names**.

## What each computer needs

- **The server:** Windows 10 or 11 with BitLocker or Device encryption on, 8 GB of free space, and best 16 GB of memory:
  the server takes up to 4.5 GB. With 8 GB, do little else on that computer. A Mac works too, with one difference: its server
  starts when the user who set it up logs in, not when the Mac starts.
- **Everyone else:** ClinicSafeAI, the same version as the server. Files are checked on the server.
- **Every person:** a phone with an authenticator app (Microsoft Authenticator, Google Authenticator).

## Set the server up

1. Install ClinicSafeAI on that computer (`INSTALL.md`) and open it.
2. New there, it asks for a password. That password is for names saved on this computer alone, so for a clinic it is not needed:
   choose **Use the clinic's server** below it, then **Make this computer the clinic's server**. Once you are in, the way is **Shared files** or
   **People** on the left, then **Set it up**.
3. On Windows, allow it to make changes. Windows names the publisher as unknown, because ClinicSafeAI is not signed yet. If it
   asks for an administrator's password, your IT support has one.
   If no question shows, click the flashing shield at the bottom of the screen. ClinicSafeAI is copied to `Program Files`, the
   clinic's computers may reach it on port 8443, and it starts with Windows from now on. This takes a few minutes. On a Mac
   there is no such question, but ClinicSafeAI has to have been dragged out of the disk image, to Applications.
4. Type the clinic's name, your name, a login and a password of 10 or more characters. **Continue**, scan the picture with the
   authenticator app on your phone, type its six digits, **Finish**.
   If you closed ClinicSafeAI before this step and it now asks for a set-up code: **Get the code from this computer**. Windows
   asks once more.
5. Write the clinic's **recovery passphrase** down and keep it away from the server. It is shown once.
6. **People** opens. If it says that Windows treats this network as public, no other computer reaches the server yet: in Windows,
   open Settings, Network & internet, choose the network, and select **Private network**.
7. If you used ClinicSafeAI on this computer before: **Settings**, **Names saved on this computer**, type this computer's password (its PIN, if it asks for that), then
   **Bring them over**. Files with codes from before are then restored by everyone who may see names. The names stay on this
   computer too. Others who may see names can do the same on their own computers.
   Seldom, a code from this computer already stands for something else at the clinic. ClinicSafeAI lists such codes: to restore
   files with them, sign out and choose **Work on this computer only**.

The computer no longer goes to sleep by itself. A closed lid or the Sleep command still stops the server.

A Mac may tell you that ClinicSafeAI can run in the background. That is the server: leave it on (System Settings, General, Login
Items & Extensions).

**A script of your IT support** can do steps 2 and 3 without questions, as an administrator, in the Windows account ClinicSafeAI
was installed in:
`"%LOCALAPPDATA%\Programs\ClinicSafeAI\ClinicSafeAI.exe" --clinic-server install --yes --report C:\server.txt`. The file then holds the
address, the check code and the set-up code, which the app asks for: **Use the clinic's server** below the password, then **I have an
address and a check code**. **ClinicSafeAI clinic server** in the Start menu does the same with questions; on a Mac,
`/Applications/ClinicSafeAI.app/Contents/MacOS/ClinicSafeAI --clinic-server install` in Terminal.

## Add the others

1. Open **People**, then **Add a person**: a name, a login, and what the person may do.
   - *Check and share files:* add files, approve and download them, find shared files with codes in place of names.
   - *See real names:* restore names, find shared files by a patient's name, download originals and, together with
     the first, see the names in the word lists.
   - *Manage the server:* people, the activity log, how long names are kept. It opens no file by itself, but whoever has it can
     give the other two to anyone, also to themselves. **Activity** shows it.
2. **Copy the invitation** and give it to that person, by hand or on paper if you can: until it is used, whoever has it and is on the
   clinic's network can sign in with it. It works once, within three days. It is shown once: if it is lost, choose the person and
   **New first sign-in code**.
3. On the person's computer: open ClinicSafeAI and choose **Use the clinic's server**, below the password. No password of that computer is needed for it. If
   ClinicSafeAI is already open: **Shared files**, then **Connect**. Paste the invitation, then **Connect**.
   A Mac may ask whether ClinicSafeAI may find devices on the local network: allow it, and choose **Connect** again if it
   did not connect. It may ask again after an update.
4. The person chooses a password of 10 or more characters, **Continue**, scans the picture with the authenticator app on their
   phone, types its six digits, **Finish**.

A patient has the same code in every file. Somebody who may not see names, but already knows a patient's name, can
find that patient's coded files by the code. Give *Check and share files* only to people who may know who the patients are.

ClinicSafeAI remembers the server. **Work on this computer only**, below the sign-in, goes back to the names saved on that
computer; they are separate from the clinic's and stay where they are. To connect again: **Use the clinic's server**, then **I have
an address and a check code**. A manager finds both under **Settings**.

**In a web browser** the same screens are at `https://<server address>:8443`. A browser warns about the
server's certificate until your IT support installs `https://<server address>:8443/clinic-server.pem` as a trusted
authority on that computer. The app needs none of this: it knows the server by the check code. If a browser
warns, do not type a password. A new person chooses **First time here, or a new phone?** there and types the login and the first
sign-in code from the invitation.

## Every day

- A person is signed out after 15 minutes without use, and after 12 hours in any case. Open files are closed then.
- Every file that is approved and downloaded is listed under **Shared files** for everyone who may check files or see
  names. Its original is kept with it, encrypted, as long as the file is shared and no longer than the clinic keeps names
  (**Settings**). Who shared it, or a manager who has **Shared files** too, can stop sharing it; the original goes with it.
- **Activity** shows a manager who did what. No patient is named in it.
- **Forgotten password, or a lost phone:** under **People**, choose the person and **New first sign-in code**. The
  person chooses **First time here, or a new phone?** below the sign-in and types it. The old password ends at once.
- **The only manager cannot sign in:** **I manage ClinicSafeAI and can't sign in**, with the clinic's recovery passphrase.
- **Somebody leaves:** **Stop their sign-in**, or **Remove**. It holds at once.

## Copies of the saved names

The server's folder is the only place where the clinic's names are. The server writes an encrypted copy to its
`backup` folder every few hours (once a day when it is larger than 1 GB), one file a day, and keeps the newest seven (two
when it is larger than 1 GB), none longer than two weeks:

- Windows: `C:\ProgramData\ClinicSafeAI Server\backup` (only administrators can open it)
- Mac: `~/Library/Application Support/ClinicSafeAI/server/backup`

**Have this folder copied to another machine every day.** A copy is of no use without the recovery passphrase, and the
names are lost if both the server and the copies are.

A new recovery passphrase (**Settings**, **Make a new one**) opens the server's own copies too. Copies you took elsewhere before
that still open with the old one, and so does the server's vault for someone who has both: if the old passphrase may be in the
wrong hands, delete those copies.

**Names, shared files and their originals are kept until somebody removes them**: one file with *Stop sharing* under **Shared
files**, one patient with *Delete one patient*. The store therefore grows: 40 files of 200 KB on a working day are about 4 GB in a
year, and the copies need as much again, twice. If your clinic has a rule for how long it keeps such files, choose **Delete after a
time** under **Settings**: then what is older goes by itself, every day.

*Delete one patient* (**Settings**) removes the patient's names, shared files and originals, also from these copies. A file that
is still being checked at that moment, or added later, saves its names again. Copies you keep elsewhere still hold the patient:
replace them with the newest one. So does a computer that saved the patient before it worked with the server, also after its
names were brought over: there, choose **Work on this computer only** and delete the patient under **Settings** too.

## Moving the server, or after it broke

1. Install ClinicSafeAI on the new computer.
2. Take the newest `vault-<date>.db` and the `vault-<date>.db.recovery` beside it. Put both in one folder there.
3. Press the Windows key and R, and run
   `"%LOCALAPPDATA%\Programs\ClinicSafeAI\ClinicSafeAI.exe" --clinic-server recover`.
   Choose the copy, then type the clinic's recovery passphrase. A window then shows the address and the check code.
   On a Mac, run this and the other commands below in Terminal, with
   `/Applications/ClinicSafeAI.app/Contents/MacOS/ClinicSafeAI` in place of the part in quotes.
4. Open ClinicSafeAI there, choose **Use the clinic's server**, then **I have an address and a check code**, and sign in. Look at
   **People**: somebody who was removed after the copy was made is back on the list. Remove them again.
5. Everyone signs in as before; the check code is the same. Each app knows the server's name and its last addresses. If it does
   not find it, choose **Work on this computer only** once and connect to the new address in the same way.

Do not leave the old server running: files checked there afterwards would not be in the new one.

## A new version

Do this when nobody is working: everyone is signed out and open files are closed. Install it on the server first and open it.
If it says that another version is on the server, choose **Update the server on this computer**. If it does not say so, the
server still has the old version: choose **ClinicSafeAI clinic server** in the Start menu (on a Mac, the command with `install`
above). Then install it on the other computers. When an app and the server cannot work together, the app says so.

If a Mac does not let you replace ClinicSafeAI because it is in use, stop the server first with `--clinic-server remove`.

## Start again

For an empty server after a trial, or when the names are lost and there is no copy: press the Windows key and R, and run
`"%LOCALAPPDATA%\Programs\ClinicSafeAI\ClinicSafeAI.exe" --clinic-server start-again`. What was there is set aside in the
server's folder as `before-1` and opens only with its recovery passphrase; delete that folder when nobody needs it.
A window then shows the new check code and a set-up code. In ClinicSafeAI, choose **Work on this computer only**, then **Use the
clinic's server** and **I have an address and a check code**, and go on with step 4 of the set-up. Everyone else is added again,
chooses **Work on this computer only** once too, and connects with the new invitation.

## If it does not work

- **"The clinic's server does not answer":** is it on? Is this computer on the clinic's own network, not on a guest
  network or a VPN? On the server, Windows has to treat the network as *Private*: the server is not reachable on
  networks Windows calls *Public*, and a new Wi-Fi often is. On the server, open Settings, Network & internet, choose the network,
  and select **Private network**. **People** and **Settings** show a manager when that is needed. On a Mac, look
  under System Settings, Privacy & Security, Local Network: ClinicSafeAI has to be allowed. If the server is a Mac with its
  firewall on, ClinicSafeAI has to be allowed there too (System Settings, Network, Firewall), again after an update. After a
  restart, the server of a Mac answers once the person who set it up has logged in.
- **"The disk where ClinicSafeAI keeps the names is full":** make room on the server's disk. Nothing that was saved is lost, and
  work goes on without a restart.
- **"The check code does not match":** compare it with the one a manager sees under **Settings**. If it is typed right, stop:
  another machine answers in the server's place.
- **"The server is installed and does not start", and a drive is not encrypted:** the message names the drive. Turn on BitLocker
  for that drive, let it finish, then **Make this computer the clinic's server** again. Versions 1.7.0 to 1.8.0 said this on
  Windows computers that were encrypted too: install 1.8.1 there and choose the button again.
- **The server does not start, or checks no file:** the reason is the last line of `server.log`, in the folder that
  holds `backup`.
- **Someone keeps being told to wait:** five wrong tries for a login stop that login for five minutes, whoever made them. The
  activity log shows them.
- **Six digits are refused:** they work once, so wait for the next ones. If those are refused too, the phone's or the server's
  clock is wrong. Set both to the network's time.

To stop being the server: press the Windows key and R, and run
`"%LOCALAPPDATA%\Programs\ClinicSafeAI\ClinicSafeAI.exe" --clinic-server remove`. The saved names are not deleted.
Do this before you uninstall ClinicSafeAI on that computer: uninstalling it does not stop the server. If it is uninstalled
already, run `"%ProgramFiles%\ClinicSafeAI Server\ClinicSafeAI.exe" --clinic-server remove`. Afterwards the folder
`C:\Program Files\ClinicSafeAI Server` can be deleted. `C:\ProgramData\ClinicSafeAI Server` holds the names: delete it only when
nobody needs them any more.
