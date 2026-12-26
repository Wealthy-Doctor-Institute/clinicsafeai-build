"""Authenticode signatures of the Windows build (D-4, D-28): list what needs signing, verify all is signed.

Windows 11 Smart App Control blocks any executable or library that is unsigned and has no cloud
reputation, and it checks every DLL and .pyd that python loads, not only ClinicSafeAI.exe. Wheels
from PyPI (spaCy, torch, numpy, tokenizers, ...) ship unsigned .pyd and .dll files, so an unsigned
build stops at the first one ("Application Control policy blocked this file"). A clinic must
never be asked to turn Smart App Control off: every binary in the build is signed instead.

    python scripts/windows_signing.py list-unsigned --root dist/ClinicSafeAI --catalog dist/unsigned.txt
    (sign the files in the catalog: .github/workflows/desktop.yml, Artifact Signing)
    python scripts/windows_signing.py verify --root dist/ClinicSafeAI

Files that already carry a valid RSA signature from their publisher (python312.dll from the
Python Software Foundation, the Visual C++ runtime from Microsoft) keep it. Smart App Control does
not accept ECC signatures, so an ECC-signed file is signed again. Runs on Windows (PowerShell
Get-AuthenticodeSignature); `--report-only` prints the result without failing.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

PE_SUFFIXES = {".exe", ".dll", ".pyd", ".sys", ".ocx", ".cpl", ".scr", ".msi", ".msix"}
BATCH = 200


@dataclass(frozen=True)
class Signature:
    path: str            # relative to the root, with forward slashes
    status: str          # Valid, NotSigned, HashMismatch, NotTrusted, UnknownError, ...
    algorithm: str       # public key algorithm of the signer: RSA, ECC, or "" when unsigned
    subject: str         # signer subject, "" when unsigned

    @property
    def accepted(self) -> bool:
        """What Smart App Control accepts: a valid signature with an RSA key."""
        return self.status == "Valid" and self.algorithm.upper().startswith("RSA")


def is_pe(path: Path) -> bool:
    """A Windows executable or library, by extension or by its "MZ" header."""
    if path.suffix.lower() in PE_SUFFIXES:
        return True
    if path.suffix:
        return False
    try:
        with path.open("rb") as f:
            return f.read(2) == b"MZ"
    except OSError:
        return False


def pe_files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file() and is_pe(p))


_PS = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$paths = Get-Content -LiteralPath $args[0] -Encoding UTF8
$out = foreach ($p in $paths) {
  $s = Get-AuthenticodeSignature -LiteralPath $p
  $alg = ''
  $subject = ''
  if ($s.SignerCertificate) {
    $alg = $s.SignerCertificate.PublicKey.Oid.FriendlyName
    $subject = $s.SignerCertificate.Subject
  }
  [pscustomobject]@{ path = $p; status = [string]$s.Status; algorithm = [string]$alg; subject = [string]$subject }
}
@($out) | ConvertTo-Json -Compress -Depth 3
"""


def powershell_runner(paths: list[Path], scratch: Path) -> list[dict]:
    """Signature details of `paths` from Get-AuthenticodeSignature (one PowerShell per batch)."""
    listing = scratch / "signature-paths.txt"
    script = scratch / "signatures.ps1"
    script.write_text(_PS, encoding="utf-8")
    # A nested Windows PowerShell 5 process can inherit PowerShell 7's incompatible
    # security module. Let the selected shell discover its own system modules.
    shell = shutil.which("pwsh") or "powershell"
    env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
    rows: list[dict] = []
    for start in range(0, len(paths), BATCH):
        listing.write_text("\n".join(str(p) for p in paths[start:start + BATCH]), encoding="utf-8")
        done = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                               "-File", str(script), str(listing)], stdout=subprocess.PIPE, encoding="utf-8",
                              env=env, check=True)
        data = json.loads(done.stdout or "[]")
        rows.extend(data if isinstance(data, list) else [data])
    return rows


def signatures(root: Path, runner: Callable[[list[Path], Path], list[dict]] = powershell_runner,
               scratch: Path | None = None) -> list[Signature]:
    files = pe_files(root)
    if not files:
        return []
    scratch = scratch or root.parent
    by_path = {str(Path(r["path"]).resolve()): r for r in runner(files, scratch)}
    out = []
    for path in files:
        row = by_path.get(str(path.resolve()), {})
        out.append(Signature(path.relative_to(root).as_posix(), str(row.get("status") or "UnknownError"),
                             str(row.get("algorithm") or ""), str(row.get("subject") or "")))
    return out


def summary(sigs: Iterable[Signature]) -> dict:
    sigs = list(sigs)
    rejected = [s for s in sigs if not s.accepted]
    by_status: dict[str, int] = {}
    for s in rejected:
        key = "ECC signature" if s.status == "Valid" else s.status
        by_status[key] = by_status.get(key, 0) + 1
    return {"binaries": len(sigs), "accepted": len(sigs) - len(rejected), "rejected": by_status,
            "examples": [s.path for s in rejected[:20]]}


def main(argv: list[str] | None = None,
         runner: Callable[[list[Path], Path], list[dict]] = powershell_runner) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    listing = sub.add_parser("list-unsigned", help="write the binaries that need a signature to a catalog")
    listing.add_argument("--root", required=True, type=Path)
    listing.add_argument("--catalog", required=True, type=Path,
                         help="one path per line, relative to the catalog file (Artifact Signing files-catalog)")
    verify = sub.add_parser("verify", help="fail unless every binary has a valid RSA signature")
    verify.add_argument("--root", required=True, type=Path)
    verify.add_argument("--report-only", action="store_true", help="print the result, never fail")
    args = parser.parse_args(argv)

    root = args.root.resolve()
    if not root.is_dir():
        print(f"{root} is not a folder", file=sys.stderr)
        return 2
    sigs = signatures(root, runner)
    result = summary(sigs)
    if args.command == "list-unsigned":
        base = args.catalog.resolve().parent
        todo = [os.path.relpath(root / s.path, base).replace("/", "\\") for s in sigs if not s.accepted]
        args.catalog.write_text("\n".join(todo) + ("\n" if todo else ""), encoding="utf-8")
        print(f"{len(todo)} of {len(sigs)} binaries need a signature; listed in {args.catalog}")
        return 0
    print(json.dumps(result, indent=2))
    if result["accepted"] == result["binaries"]:
        print(f"All {result['binaries']} binaries have a valid RSA signature: Smart App Control can run this build.")
        return 0
    print(f"{result['binaries'] - result['accepted']} binaries are not signed in a way Smart App Control "
          "accepts. Do not hand this build to a clinic.", file=sys.stderr)
    return 0 if args.report_only else 1


if __name__ == "__main__":
    raise SystemExit(main())
