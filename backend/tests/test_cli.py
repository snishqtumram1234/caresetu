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
PLAN = {
    "medicines": [
        {
            "clause_id": "CL005",
            "raw_quote": "TAB. PCM",
            "drug_name_source": "TAB. PCM",
            "med_action": "START",
            "patient_subject": "PATIENT",
        }
    ],
    "warning_signs": [],
    "diet_activity": [],
    "follow_ups": [],
}


def fake_llm(prompt: str) -> str:
    # the document with "BAD" in it never gets a valid reply
    return "not json" if "BAD" in prompt else json.dumps(PLAN)


def test_run_writes_one_plan_per_document_and_survives_a_failure(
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

    assert code == 1  # one document failed
    plan = CarePlan.model_validate_json(
        (out / "FAKE9001.json").read_text(encoding="utf-8")
    )
    assert plan.medicines[0].drug_name_source == "TAB. PCM"
    assert (out / "FAKE9003.json").exists()
    assert not (out / "FAKE9002.json").exists()
    error = json.loads((out / "FAKE9002.error.json").read_text(encoding="utf-8"))
    assert "ExtractionError" in error["error"]
    assert "2/3 documents written" in capsys.readouterr().out


def test_run_on_a_folder_of_text_files(tmp_path: Path) -> None:
    folder = tmp_path / "in"
    folder.mkdir()
    (folder / "one.txt").write_text(SUMMARY, encoding="utf-8")
    (folder / "notes.md").write_text("ignored", encoding="utf-8")
    out = tmp_path / "out"
    assert main(["run", "--input", str(folder), "--out", str(out)], llm=fake_llm) == 0
    assert sorted(p.name for p in out.iterdir()) == ["one.json"]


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
    assert [p.stem for p in out.iterdir()] == [split["dev"][0]]


def test_score_counts_absent_plans_as_failed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["score", "--pred", str(tmp_path), "--ids", "dev"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("35 documents, 0/")
    assert "missing_medicine" in out
