"""scripts/windows_signing.py (D-28): every binary of the Windows build carries a signature Smart
App Control accepts. PowerShell is replaced by a fake so the logic runs on every system."""

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("windows_signing", ROOT / "scripts" / "windows_signing.py")
ws = importlib.util.module_from_spec(spec)
sys.modules["windows_signing"] = ws          # dataclasses look the module up while it loads
spec.loader.exec_module(ws)


def build(tmp_path):
    app = tmp_path / "dist" / "ClinicSafeAI"
    files = {
        "ClinicSafeAI.exe": b"MZ...", "_internal/python312.dll": b"MZ...",
        "_internal/spacy/attrs.cp312-win_amd64.pyd": b"MZ...", "_internal/torch/lib/c10.dll": b"MZ...",
        "_internal/extra/helper": b"MZ...",                       # no extension, PE header
        "_internal/spacy/lang/en/stop_words.py": b"STOP = set()", "_internal/base_library.zip": b"PK..",
        "models/gliner2/model.safetensors": b"\x00\x01",
    }
    for rel, data in files.items():
        (app / rel).parent.mkdir(parents=True, exist_ok=True)
        (app / rel).write_bytes(data)
    return app


def fake(states):
    def runner(paths, scratch):
        rows = []
        for p in paths:
            name = Path(p).name
            status, alg = states.get(name, ("NotSigned", ""))
            rows.append({"path": str(p), "status": status, "algorithm": alg, "subject": "CN=Test" if alg else ""})
        return rows
    return runner


def test_only_windows_binaries_are_checked(tmp_path):
    app = build(tmp_path)
    found = sorted(p.relative_to(app).as_posix() for p in ws.pe_files(app))
    assert found == ["ClinicSafeAI.exe", "_internal/extra/helper", "_internal/python312.dll",
                     "_internal/spacy/attrs.cp312-win_amd64.pyd", "_internal/torch/lib/c10.dll"]


def test_catalog_lists_unsigned_and_ecc_signed_files_and_keeps_publisher_signatures(tmp_path):
    app = build(tmp_path)
    catalog = tmp_path / "dist" / "unsigned.txt"
    runner = fake({"python312.dll": ("Valid", "RSA"), "c10.dll": ("Valid", "ECC")})
    assert ws.main(["list-unsigned", "--root", str(app), "--catalog", str(catalog)], runner=runner) == 0
    listed = catalog.read_text().split()
    assert "ClinicSafeAI\\_internal\\python312.dll" not in listed            # keeps the PSF signature
    assert "ClinicSafeAI\\_internal\\torch\\lib\\c10.dll" in listed          # ECC is not accepted
    assert "ClinicSafeAI\\_internal\\spacy\\attrs.cp312-win_amd64.pyd" in listed
    assert "ClinicSafeAI\\ClinicSafeAI.exe" in listed and len(listed) == 4


def test_verify_fails_on_any_unsigned_binary_and_passes_when_all_are_signed(tmp_path, capsys):
    app = build(tmp_path)
    one_missing = {n: ("Valid", "RSA") for n in ("ClinicSafeAI.exe", "python312.dll", "c10.dll", "helper")}
    assert ws.main(["verify", "--root", str(app)], runner=fake(one_missing)) == 1
    assert "attrs.cp312-win_amd64.pyd" in capsys.readouterr().out
    assert ws.main(["verify", "--root", str(app), "--report-only"], runner=fake(one_missing)) == 0
    every = {**one_missing, "attrs.cp312-win_amd64.pyd": ("Valid", "RSA")}
    assert ws.main(["verify", "--root", str(app)], runner=fake(every)) == 0


def test_a_broken_signature_is_not_accepted(tmp_path):
    app = build(tmp_path)
    sigs = ws.signatures(app, fake({"ClinicSafeAI.exe": ("HashMismatch", "RSA")}))
    assert not next(s for s in sigs if s.path == "ClinicSafeAI.exe").accepted
    assert ws.summary(sigs)["rejected"]["HashMismatch"] == 1
