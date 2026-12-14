import json
from pathlib import Path

import pytest

from caresetu.cli import main
from caresetu.core.schema import CarePlan

SUMMARY = """FINAL DIAGNOSIS :
FEVER
ADVICE ON DISCHARGE MEDICINE :
S.NO | MEDICINE | DOSE | FREQUENCY | MORNING | NOON | EVENING | NIGHT | DAYS
1 | TAB. PCM | 500 MG | TWICE A DAY | YES | NO | NO | YES | 5
"""
LEFTOVERS: dict[str, list[str]] = {
    "row_notes": [],
    "other_medicines": [],
    "warning_signs": [],
    "diet_activity": [],
    "follow_ups": [],
}


def fake_llm(prompt: str) -> str:
    # the document with "BAD" in it never gets a valid reply
    return "not json" if "BAD" in prompt else json.dumps(LEFTOVERS)


def test_run_writes_one_plan_per_document_and_survives_a_bad_reply(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    batch = [
        {"id": "FAKE9001", "summary_text": SUMMARY},
        {"id": "FAKE9002", "summary_text": "BAD\n" + SUMMARY},
        {"id": "FAKE9003", "summary_text": SUMMARY},
    ]
    source = tmp_path / "batch.json"
    source.write_text(json.dumps(batch), encoding="utf-8")
    out = tmp_path / "out"

    code = main(["run", "--input", str(source), "--out", str(out)], llm=fake_llm)

    assert code == 0
    plan = CarePlan.model_validate_json(
        (out / "FAKE9001.json").read_text(encoding="utf-8")
    )
    assert plan.medicines[0].drug_name_source == "TAB. PCM"
    # the bad reply still leaves a rules-only plan, marked for review
    assert (out / "FAKE9002.json").exists()
    review = json.loads((out / "FAKE9002.review.json").read_text(encoding="utf-8"))
    assert "ValidationError" in review[-1]
    assert not (out / "FAKE9001.review.json").exists()
    assert "3/3 documents written" in capsys.readouterr().out


def test_run_without_llm_needs_no_key(tmp_path: Path) -> None:
    (tmp_path / "one.txt").write_text(SUMMARY, encoding="utf-8")
    out = tmp_path / "out"
    assert (
        main(
            ["run", "--input", str(tmp_path / "one.txt"), "--out", str(out), "--no-llm"]
        )
        == 0
    )
    assert sorted(p.name for p in out.iterdir()) == [
        "one.json",
        "one.out.json",
        "one.report.json",
        "one.review.json",
    ]


def test_run_on_a_folder_of_text_files(tmp_path: Path) -> None:
    folder = tmp_path / "in"
    folder.mkdir()
    (folder / "one.txt").write_text(SUMMARY, encoding="utf-8")
    (folder / "notes.docx").write_text("ignored", encoding="utf-8")
    out = tmp_path / "out"
    assert main(["run", "--input", str(folder), "--out", str(out)], llm=fake_llm) == 0
    assert sorted(p.name for p in out.iterdir()) == [
        "one.json",
        "one.out.json",
        "one.report.json",
    ]


def test_run_keeps_only_the_chosen_split(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[2] / "synthetic"
    split = json.loads((root / "split.json").read_text(encoding="utf-8"))
    batch = [
        {"id": split["dev"][0], "summary_text": SUMMARY},
        {"id": split["holdout"][0], "summary_text": SUMMARY},
    ]
    source = tmp_path / "batch.json"
    source.write_text(json.dumps(batch), encoding="utf-8")
    out = tmp_path / "out"
    main(
        ["run", "--input", str(source), "--out", str(out), "--ids", "dev"], llm=fake_llm
    )
    kept = split["dev"][0]
    assert sorted(p.name for p in out.iterdir()) == [
        f"{kept}.json",
        f"{kept}.out.json",
        f"{kept}.report.json",
    ]


def test_score_counts_absent_plans_as_failed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["score", "--pred", str(tmp_path), "--ids", "dev"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("35 documents, 0/")
    assert "missing_medicine" in out


def test_run_writes_the_checked_lines(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "one.txt").write_text(SUMMARY, encoding="utf-8")
    out = tmp_path / "out"
    main(["run", "--input", str(tmp_path / "one.txt"), "--out", str(out)], llm=fake_llm)
    lines = json.loads((out / "one.out.json").read_text(encoding="utf-8"))
    assert lines["needs_human_review"] is False
    assert lines["issues"] == []
    assert lines["english"]["medicines"][0]["how_much"] == (
        "Take 500 mg (number of tablets not written)"
    )
    assert lines["hindi"]["medicines"][0]["display"]["when"].startswith("दिन में दो बार")
    assert "repair:" in capsys.readouterr().out


def test_run_pdf_writes_both_fridge_sheets(tmp_path: Path) -> None:
    (tmp_path / "one.txt").write_text(SUMMARY, encoding="utf-8")
    out = tmp_path / "out"
    args = ["run", "--input", str(tmp_path / "one.txt"), "--out", str(out)]
    assert main([*args, "--no-llm", "--pdf"]) == 0
    for lang in ("en", "hi"):
        assert (out / f"one.{lang}.pdf").read_bytes().startswith(b"%PDF")


def test_progress_with_hindi_survives_a_windows_console(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A review note can quote Hindi. Printed to a cp1252 console (Windows,
    output sent to a file), it crashed the dev run at summary 30 of 35."""
    import io
    import sys

    console = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", console)
    (tmp_path / "one.txt").write_text(SUMMARY + "\nIF PAIN: दर्द\n", encoding="utf-8")
    out = tmp_path / "out"
    args = ["run", "--input", str(tmp_path / "one.txt"), "--out", str(out), "--no-llm"]
    assert main(args) == 0
    print("डॉक्टर")  # the same stream, after main() set it up
