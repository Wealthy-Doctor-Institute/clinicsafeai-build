# Windows signing and Smart App Control (D-28)

## Why the app was blocked

Windows 11 Smart App Control blocks any program or library that is unsigned and has no cloud
reputation. It checks every `.dll` and `.pyd` that Python loads, not only `ClinicSafeAI.exe`.
spaCy, torch, numpy, tokenizers and most other wheels from PyPI ship unsigned compiled files. That
is why the engine stopped with "Application Control policy blocked this file". spaCy just happened
to be the first library loaded. Removing spaCy would not help: the next unsigned library would be
blocked.

Smart App Control runs a program it has no reputation data for when the program is signed with a
certificate from a CA in the Microsoft Trusted Root Program. All parts have to be signed:
executables, libraries and the installer. The signature must use an RSA key: as of January 2026,
Smart App Control does not treat ECC signatures as valid.

**A clinic must never be asked to turn Smart App Control off.** The release build is signed instead.

## What the build does now

`.github/workflows/desktop.yml`, launcher job, Windows:

1. `scripts/windows_signing.py list-unsigned` lists every `.exe`, `.dll` and `.pyd` (and any file
   with a PE header) that lacks a valid RSA signature. Files already signed by their publisher,
   such as `python312.dll` (Python Software Foundation) and the Visual C++ runtime (Microsoft),
   keep their signature. This includes the bundled text recognition in `tesseract/`
   (`tesseract.exe` and its DLLs, D-32), which its builders do not sign.
2. `azure/artifact-signing-action@v2` signs that list with SHA-256 and an RFC 3161 timestamp. It
   signs in through OIDC, so no secret is stored. A timestamped signature stays valid after the
   certificate expires.
3. `scripts/windows_signing.py verify` fails the build if any binary is still unsigned. On pull
   requests, and until signing is set up, it only reports and marks the build as an unsigned test
   build.
4. The zip is packed after signing.

If a copy is still blocked on a clinic computer, the app now says so in plain words and tells the
physician not to turn Smart App Control off (start-up code 6).

## One-time setup (WDI)

1. **Artifact Signing** (formerly Trusted Signing): create an Artifact Signing account in an Azure
   subscription owned by WDI. Complete a Public Trust identity validation for Wealthy Doctor
   Institute LLC and create a Public Trust certificate profile.
   - Microsoft's 2025 terms limited new organizations to those in the US and Canada with three
     years of verifiable history. Confirm WDI is eligible before relying on this.
   - The fallback is an OV code-signing certificate on a hardware token or cloud HSM from a CA in
     the Microsoft Trusted Root Program. It needs an RSA key, and the signing step would use that
     CA's tool instead.
2. **Azure access:** create an app registration with a federated credential for this repository's
   GitHub Actions. Assign it the "Artifact Signing Certificate Profile Signer" role on the profile.
3. **GitHub settings:**
   - Secrets: `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`.
   - Variables: `ARTIFACT_SIGNING_ENDPOINT` (the regional URI, for example
     `https://eus.codesigning.azure.net/`), `ARTIFACT_SIGNING_ACCOUNT`, `ARTIFACT_SIGNING_PROFILE`.
4. **Test it:** run the workflow on `main`, unzip the artifact on a Windows 11 PC with Smart App
   Control on, and start the app.
5. **Check a copy by hand:**
   `Get-ChildItem -Recurse -Include *.exe,*.dll,*.pyd | Get-AuthenticodeSignature | Where-Object Status -ne Valid`
   should print nothing.

The pricing page lists the Basic plan at USD 9.99 a month for 5,000 signatures. One build signs a
few hundred files.

The zip carries the Mark of the Web when it is downloaded. A signed installer (MSI or MSIX, planned
with the Tauri shell, M5) is the better hand-over. Signing the installer is not enough on its own:
the files it installs must be signed too.

macOS is a separate open item under D-4: Developer ID signing and notarization for Gatekeeper.

## Developers on Windows

Do not turn Smart App Control off on a computer that holds or opens patient data. Develop in one of
these instead:

- **WSL 2 (Ubuntu) or a Dev Container.** Linux wheels are not checked by Smart App Control. Run the
  Python tests, the engine and the browser tests there.
- **A separate development VM** with Smart App Control off, if a native Windows run is needed.
- **CI** builds and tests the Windows app on `windows-latest`, where Smart App Control is not active.

Since the April 2026 update for Windows 11 24H2 and 25H2, Smart App Control can be switched back
on from Windows Security without reinstalling Windows. Older builds needed a reset or reinstall.
Turning it off still opens the computer to every unsigned program, not just ours.
