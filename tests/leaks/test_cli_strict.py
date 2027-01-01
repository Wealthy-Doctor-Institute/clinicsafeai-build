"""The command line checks as strictly as the app (F-17)."""

from __future__ import annotations

from types import SimpleNamespace

from deid import cli, pipeline


def _run(tmp_path, monkeypatch, data: bytes, *more: str):
    monkeypatch.setenv("DEID_ENV", "development")
    seen = []
    made = pipeline.Deidentifier

    def spy(config):
        seen.append(config)
        return made(pipeline.DeidConfig(engines=("rules",), secret=config.secret))

    monkeypatch.setattr(pipeline, "Deidentifier", spy)
    source = tmp_path / "in"
    source.mkdir()
    (source / "note.txt").write_bytes(data)
    code = cli.main(["deidentify", "--in", str(source), "--out", str(tmp_path / "out"), *more])
    return SimpleNamespace(code=code, config=seen[0], written=[p for p in (tmp_path / "out").rglob("*.txt")])


def test_f17_a_file_that_is_not_utf_8_is_blocked_and_nothing_of_it_is_written(tmp_path, monkeypatch, capsys):
    done = _run(tmp_path, monkeypatch, "Patient: José Muñoz\n".encode("cp1252"), "--engines", "rules")
    assert done.code == cli.EXIT_BLOCKED and done.written == []
    said = "".join(capsys.readouterr())
    assert "Mu" not in said and "note" not in said                    # neither the text nor the file's name


def test_f17_a_mark_at_the_start_of_the_file_is_no_letter_of_it(tmp_path, monkeypatch):
    done = _run(tmp_path, monkeypatch, "Patient: José Muñoz\n".encode("utf-8-sig"), "--engines", "rules")
    assert len(done.written) == 1 and "Muñoz" not in done.written[0].read_text(encoding="utf-8")


def test_f17_the_second_check_runs_as_in_the_app(tmp_path, monkeypatch):
    assert _run(tmp_path, monkeypatch, b"Patient: Maria Gonzalez\n").config.verify_engines == ("openmed",)


def test_f17_with_the_rules_alone_no_model_is_asked_for(tmp_path, monkeypatch):
    assert _run(tmp_path, monkeypatch, b"Patient: Maria Gonzalez\n", "--engines", "rules").config.verify_engines == ()
