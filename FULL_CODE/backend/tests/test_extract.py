import json
from pathlib import Path

import pytest

from caresetu.core.extract import ExtractionError, build_prompt, extract
from caresetu.core.ingest import ingest_file, ingest_text
from caresetu.core.llm import cached
from caresetu.core.schema import CarePlan

ROOT = Path(__file__).resolve().parents[2]
# The sample PDFs live in the top-level data/ folder (gitignored): skipped without it.
SAMPLES = ROOT.parent / "data" / "Discharge Summary Sample"
needs_samples = pytest.mark.skipif(not SAMPLES.exists(), reason="data/ not present")

SUMMARY = """FINAL DIAGNOSIS :
FEVER
ADVICE ON DISCHARGE MEDICINE :
S.NO | MEDICINE | DOSE | FREQUENCY | MORNING | NOON | EVENING | NIGHT | DAYS
1 | TAB. PCM | 500 MG | TWICE A DAY | YES | NO | NO | YES | 5
"""

# CL001 heading, CL002 FEVER, CL003 meds heading, CL004 header row, CL005 row
GOOD_PLAN = {
    "medicines": [
        {
            "clause_id": "CL005",
            "raw_quote": "TAB. PCM",
            "drug_name_source": "TAB. PCM",
            "med_action": "START",
            "patient_subject": "PATIENT",
            "dose_quantity": "500 MG",
            "frequency_text": "TWICE A DAY",
        }
    ],
    "warning_signs": [],
    "diet_activity": [],
    "follow_ups": [],
}


def plan_with(**changes: str) -> str:
    """GOOD_PLAN as JSON, with fields of its one medicine changed."""
    plan = json.loads(json.dumps(GOOD_PLAN))
    plan["medicines"][0].update(changes)
    return json.dumps(plan)


class FakeLLM:
    def __init__(self, replies: list[str]) -> None:
        self.replies = replies
        self.prompts: list[str] = []

    def __call__(self, prompt: str) -> str:
        self.prompts.append(prompt)
        return self.replies[len(self.prompts) - 1]


def test_good_json_is_parsed() -> None:
    llm = FakeLLM([json.dumps(GOOD_PLAN)])
    plan = extract(ingest_text(SUMMARY), llm)
    assert isinstance(plan, CarePlan)
    assert plan.medicines[0].dose_quantity == "500 MG"
    assert len(llm.prompts) == 1


def test_fenced_json_is_parsed() -> None:
    llm = FakeLLM(["```json\n" + json.dumps(GOOD_PLAN) + "\n```"])
    assert extract(ingest_text(SUMMARY), llm).medicines


def test_unstated_fields_stay_null() -> None:
    plan = extract(ingest_text(SUMMARY), FakeLLM([json.dumps(GOOD_PLAN)]))
    med = plan.medicines[0]
    assert med.timing is None
    assert med.duration_days is None
    assert med.frequency_code is None
    assert med.route is None
    assert med.ingredients == []


def test_broken_json_is_retried_once_with_the_error() -> None:
    llm = FakeLLM(['{"medicines": [', json.dumps(GOOD_PLAN)])
    plan = extract(ingest_text(SUMMARY), llm)
    assert plan.medicines
    assert len(llm.prompts) == 2
    assert '{"medicines": [' in llm.prompts[1]
    assert "rejected" in llm.prompts[1]


def test_schema_error_is_retried() -> None:
    llm = FakeLLM([plan_with(med_action="TAKE"), json.dumps(GOOD_PLAN)])
    assert extract(ingest_text(SUMMARY), llm).medicines
    assert "med_action" in llm.prompts[1]


def test_second_failure_raises() -> None:
    llm = FakeLLM(["not json", "still not json"])
    with pytest.raises(ExtractionError):
        extract(ingest_text(SUMMARY), llm)
    assert len(llm.prompts) == 2


def test_unknown_clause_id_is_rejected() -> None:
    llm = FakeLLM([plan_with(clause_id="CL999"), plan_with(clause_id="CL999")])
    with pytest.raises(ExtractionError):
        extract(ingest_text(SUMMARY), llm)
    assert "CL999" in llm.prompts[1]


def test_prompt_lists_blocks_with_ids_tags_and_cells() -> None:
    prompt = build_prompt(ingest_text(SUMMARY))
    assert "CL002 [DIAGNOSIS] FEVER" in prompt
    assert "CL005 [DISCHARGE_MEDS]" in prompt
    assert "name: TAB. PCM" in prompt and "days: 5" in prompt
    assert '"medicines"' in prompt  # the schema


@needs_samples
def test_prompt_shows_both_readings_of_uncertain_rows() -> None:
    doc = ingest_file(SAMPLES / "PA01.pdf")
    prompt = build_prompt(doc)
    zerodol = next(
        b
        for b in doc.blocks
        if b.row_cells and b.row_cells["name"] == "TAB. ZERODOL SP"
    )
    section = prompt.split(f"{zerodol.clause_id} [DISCHARGE_MEDS]")[1].split("\nCL")[0]
    assert "LAYOUT_UNCERTAIN" in section
    assert "frequency: B" in section  # as printed
    assert "frequency: TWICE A DAY" in section  # wrapped cell joined
    assert "differ" in prompt and "null" in prompt


@needs_samples
def test_empty_cells_are_shown_as_empty() -> None:
    doc = ingest_file(SAMPLES / "PA02.pdf")
    prompt = build_prompt(doc)
    pcm = next(b for b in doc.blocks if b.row_cells and b.row_cells["name"] == "PCM")
    line = prompt.split(f"{pcm.clause_id} [DISCHARGE_MEDS]")[1].split("\nCL")[0]
    assert "dose: (empty)" in line and "frequency: (empty)" in line


def test_cache_second_run_makes_no_calls(tmp_path: Path) -> None:
    llm = FakeLLM([json.dumps(GOOD_PLAN)])
    doc = ingest_text(SUMMARY)
    first = extract(doc, cached(llm, "model-x", tmp_path))
    second = extract(doc, cached(llm, "model-x", tmp_path))
    assert first == second
    assert len(llm.prompts) == 1


def test_cache_key_includes_model(tmp_path: Path) -> None:
    llm = FakeLLM([json.dumps(GOOD_PLAN), json.dumps(GOOD_PLAN)])
    doc = ingest_text(SUMMARY)
    extract(doc, cached(llm, "model-x", tmp_path))
    extract(doc, cached(llm, "model-y", tmp_path))
    assert len(llm.prompts) == 2


def test_split_has_no_overlap_and_7_3_per_domain() -> None:
    split = json.loads((ROOT / "synthetic" / "split.json").read_text(encoding="utf-8"))
    assert not set(split["dev"]) & set(split["holdout"])
    domains: dict[str, list[int]] = {}
    for path in sorted((ROOT / "synthetic").glob("batch_*.json")):
        for item in json.loads(path.read_text(encoding="utf-8")):
            counts = domains.setdefault(item["domain"], [0, 0])
            counts[0 if item["id"] in split["dev"] else 1] += 1
    assert len(domains) == 5
    assert all(c == [7, 3] for c in domains.values())


def test_holdout_ids_are_never_referenced_in_code() -> None:
    split = json.loads((ROOT / "synthetic" / "split.json").read_text(encoding="utf-8"))
    code = "".join(
        p.read_text(encoding="utf-8")
        for p in (ROOT / "backend" / "caresetu").rglob("*.py")
    )
    assert not [i for i in split["holdout"] if i in code]


# --- live: real Groq call, skipped unless `pytest -m live` ------------------


@pytest.mark.live
@pytest.mark.parametrize("name", ["PA01", "PA03", "PA09"])
def test_live_groq_on_real_samples(name: str) -> None:
    from caresetu.core.llm import groq_from_env

    doc = ingest_file(SAMPLES / f"{name}.pdf")
    llm, model_id = groq_from_env()
    plan = extract(doc, cached(llm, model_id, ROOT / ".cache" / "llm"))
    ids = {b.clause_id for b in doc.blocks}
    rows = [b for b in doc.blocks if b.row_cells and b.row_cells.get("sr_no")]
    for row in rows:
        assert row.row_cells is not None
        assert any(m.clause_id == row.clause_id for m in plan.medicines), (
            f"table row dropped: {row.row_cells['name']}"
        )
    cited = (
        {m.clause_id for m in plan.medicines}
        | {w.clause_id for w in plan.warning_signs}
        | {d.clause_id for d in plan.diet_activity}
        | {f.clause_id for f in plan.follow_ups}
    )
    assert cited <= ids
    # a dose cell is copied exactly (rows whose readings agree on the dose)
    for row in rows:
        assert row.row_cells is not None
        dose = row.row_cells["dose"]
        if dose in (None, "0") or (
            row.row_cells_shifted and row.row_cells_shifted["dose"] != dose
        ):
            continue
        meds = [m for m in plan.medicines if m.clause_id == row.clause_id]
        assert [m.dose_quantity for m in meds] == [dose], row.row_cells["name"]
