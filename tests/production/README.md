# Production tests of the clinic's server (D-65)

Run by hand before a release that touches the server. They start the shipped server as a process of its own and work with
it as joined apps do, over TLS. Invented people and files only. `lab.py` holds what they share.

| Test | What happens | What has to hold |
|---|---|---|
| `crash.py --rounds 40` | The server is killed at a random moment while three people work, again and again | The vault is whole after every start; every file somebody was given as saved is there, its codes restore; no file without its original |
| `disk_full.py` (root) | The server's disk fills up while people work, also over a restart | Everybody is told so in plain words; nothing saved is lost; work goes on by itself once there is room |
| `network.py` (root, Linux) | Three computers on a network: slow, cut in the middle of a file, a new address, off and on, a stranger's server in its place | Files arrive whole or not at all; the app finds its server again and no other; only port 8443 is open |
| `hostile.py --calls 6000` | Every route by nobody and by every set of rights with bodies made at random; 400 connections left lying; bodies over the limit | No error of the server, no name to somebody who may not see it, nothing readable in the log or on the disk, the others are served |
| `load.py --people 8 --minutes 15 --models` | Eight people check, share, find and restore at the same time, with the real models | No detail in any download, the log or the disk; every file comes back as it was; memory stays level; times are printed |
| `window.py` (pywebview and a display) | A new person in the app's real window: joins with an invitation, signs in for the first time, shares a file | Every button that gives a file puts it on the disk, the original to the byte; nothing takes the screen away |

A real Windows and a real Mac: `.github/scripts/clinic_server_check.py`, in every installer build.
