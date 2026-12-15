"""The API the website's pages 1-2 need (Chunk 12).

Upload -> background job (same pipeline as the CLI) -> read the plan -> a
doctor edits lines (audit-logged) -> publish -> fridge sheet PDF. Rows live in
Supabase (store.py) with the secret key; nothing secret is ever put in a
response, and a failed job reports a fixed message, never the error itself.
Logins are out of scope; only the local website may call it (CORS).
"""

import hashlib
import json
import logging
import math
import os
import re
import tempfile
import threading
import uuid
from collections import Counter
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal, cast

from dotenv import load_dotenv
from fastapi import BackgroundTasks, Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel, StringConstraints

from caresetu.core.extract import LLM
from caresetu.core.hindi import tts
from caresetu.core.hybrid import NO_TABLE, UNREAD, hybrid
from caresetu.core.ingest import Document, ingest_pdf, ingest_text
from caresetu.core.repair import Result, finish
from caresetu.core.schema import CarePlan, MedAction
from caresetu.core.simplify import as_read, free_texts
from caresetu.monitoring import init_sentry
from caresetu.share import (
    LOCK_EVERY,
    LOCK_FOR,
    MAX_FAILED,
    check_pin,
    hash_pin,
    new_pin,
    new_token,
)
from caresetu.store import Row, Store, SupabaseStore

log = logging.getLogger(__name__)
CACHE = Path(__file__).resolve().parents[2] / ".cache" / "llm"
MAX_UPLOAD = 10 * 1024 * 1024
TYPES = {".pdf": "application/pdf", ".txt": "text/plain"}
FAILED = "Processing failed. Try again or check the file."
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Server start: error reports (Sentry, no patient text) if SENTRY_DSN is
    set. Tests do not run this, so they never send reports."""
    init_sentry()
    yield


def public_url() -> str:
    """The website's address: the QR points there, and it is the only origin
    allowed to call this API from a browser (CORS)."""
    load_dotenv()
    return os.environ.get("PUBLIC_URL", "http://localhost:3000").rstrip("/")


app = FastAPI(title="CareSetu", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[public_url()],
    allow_methods=["GET", "POST", "PATCH"],
    allow_headers=["Content-Type"],
)


@lru_cache
def get_store() -> Store:
    return SupabaseStore.from_env()


@lru_cache
def get_llm() -> LLM | None:
    """The model chain with the disk cache, or None (rules only, plan flagged)
    with no model in .env or with CARESETU_NO_LLM=1 (the browser test: no tokens)."""
    from caresetu.core.llm import llm_from_env

    if os.environ.get("CARESETU_NO_LLM") == "1":
        return None

    try:
        return llm_from_env(CACHE)
    except RuntimeError:
        return None


StoreDep = Annotated[Store, Depends(get_store)]


SCORES = Path(__file__).resolve().parents[2] / "docs" / "scores.json"


@app.get("/api/scores")
def scores() -> Any:
    """Page 3 scorecard: our scorer's numbers, as recorded in docs/scores.json."""
    return json.loads(SCORES.read_text(encoding="utf-8"))


@app.get("/api/demo/mutations")
def mutations() -> list[str]:
    from caresetu.demo import MUTATIONS

    return list(MUTATIONS)


@app.post("/api/demo/mutate/{name}")
def mutate(name: str) -> dict[str, object]:
    """Page 3 demo: break a clean case one way and run the real checker on it."""
    from caresetu.demo import MUTATIONS, run

    if name not in MUTATIONS:
        raise HTTPException(404, "No such mutation.")
    return run(name)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


# --- process ------------------------------------------------------------------


def _ingest(data: bytes, suffix: str) -> Document:
    if suffix == ".txt":
        return ingest_text(data.decode("utf-8"))
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "upload.pdf"
        path.write_bytes(data)
        return ingest_pdf(path)


def _job(store: Store, job_id: str, **changes: Any) -> None:
    changes["updated_at"] = datetime.now(UTC).isoformat()
    store.update("jobs", changes, job_id=job_id)


def _outputs(result: Result) -> tuple[Row, Row]:
    en_free, hi_free = {}, {}
    for text in free_texts(result.plan):
        en, hi = result.simple.get(text, (text, None))
        en_free[text], hi_free[text] = en, hi  # hi None: shown as written
    en_out = {**result.english, "free_text": en_free}
    hi_out = {**result.hindi, "free_text": hi_free}
    return en_out, hi_out


def h2_drugs() -> Path | None:
    """The official H2 drug reference (H2_DRUG_REFERENCE in .env, else the
    hackathon pack next to FULL_CODE/). None when it is not there."""
    default = Path(__file__).resolve().parents[3] / "data/H2/data/drug_reference.csv"
    path = Path(os.environ.get("H2_DRUG_REFERENCE") or default)
    return path if path.is_file() else None


def _read(doc: Document, llm: LLM | None) -> Result:
    """An official H2 summary is read by rules with the official drug list (no
    LLM, no GLiNER); any other summary goes through the hybrid reader."""
    from caresetu.core.h2_plan import h2_result, is_h2

    if is_h2(doc.text):
        drugs = h2_drugs()
        if drugs is not None:
            return h2_result(doc, drugs)
        log.warning("H2 summary, but no drug reference: using the hybrid reader")
    from caresetu.core.finder import finder_from_env

    plan, plan_review = hybrid(doc, llm, finder_from_env())
    return finish(doc, plan, plan_review, llm)


def run_job(
    store: Store, llm: LLM | None, job_id: str, document_id: str, doc: Document
) -> None:
    try:
        _job(store, job_id, stage="extracting", progress_pct=30)
        result = _read(doc, llm)
        plan = result.plan
        _job(store, job_id, stage="verifying", progress_pct=70)
        en_out, hi_out = _outputs(result)
        version = 1 + len(store.select("care_plans", document_id=document_id))
        row = store.insert(
            "care_plans",
            {
                "document_id": document_id,
                "version": version,
                "canonical_json": plan.model_dump(mode="json"),
                "en_output_json": en_out,
                "hi_output_json": hi_out,
                "readability_json": result.readability,
                "status": "needs_review" if result.needs_human_review else "draft",
            },
        )
        store.insert(
            "verification_runs",
            {
                "care_plan_id": row["id"],
                "layer_results_json": {
                    "review": result.review,
                    "notes": result.notes,
                    "issues": [vars(i) for i in result.issues],
                },
                "repair_diffs_json": dict(result.stats),
                "overall_status": "needs_review"
                if result.needs_human_review
                else "pass",
            },
        )
        _job(store, job_id, stage="ready", progress_pct=100, care_plan_id=row["id"])
    except Exception:
        log.exception("job %s failed", job_id)  # details in the server log only
        _job(store, job_id, stage="failed", error_msg=FAILED)


@app.post("/api/documents/process", status_code=202)
async def process(
    background: BackgroundTasks,
    store: StoreDep,
    llm: Annotated[LLM | None, Depends(get_llm)],
    file: Annotated[UploadFile, File()],
) -> dict[str, str]:
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in TYPES:
        raise HTTPException(422, "Upload a .pdf or .txt discharge summary.")
    data = await file.read(MAX_UPLOAD + 1)
    if not data or len(data) > MAX_UPLOAD:
        raise HTTPException(422, "The file is empty or larger than 10 MB.")
    try:
        doc = _ingest(data, suffix)
    except Exception:  # noqa: BLE001 - any unreadable upload is the user's 422
        raise HTTPException(422, "Could not read this file.") from None
    sha = hashlib.sha256(data).hexdigest()
    found = store.select("documents", content_sha256=sha)
    if found:
        document = found[0]
    else:
        store.upload("uploads", f"{sha}{suffix}", data, TYPES[suffix])
        document = store.insert(
            "documents",
            {
                "content_sha256": sha,
                "filename": Path(file.filename or "").name,
                "raw_text": doc.text,
                "offset_ledger_json": [b.model_dump(mode="json") for b in doc.blocks],
            },
        )
    job = store.insert("jobs", {"document_id": document["id"], "stage": "queued"})
    background.add_task(run_job, store, llm, job["job_id"], document["id"], doc)
    return {"job_id": job["job_id"], "document_id": document["id"]}


# --- read ---------------------------------------------------------------------


def _one(store: Store, table: str, key: str, value: str) -> Row:
    try:
        uuid.UUID(value)
    except ValueError:
        raise HTTPException(404, "Not found.") from None
    rows = store.select(table, **{key: value})
    if not rows:
        raise HTTPException(404, "Not found.")
    return rows[0]


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str, store: StoreDep) -> dict[str, Any]:
    job = _one(store, "jobs", "job_id", job_id)
    return {
        "job_id": job["job_id"],
        "stage": job["stage"],
        "progress_pct": job.get("progress_pct", 0),
        "error_msg": job.get("error_msg"),
        "care_plan_id": job.get("care_plan_id"),
    }


def _lines(plan: CarePlan, blocks: list[Row], en_out: Row, hi_out: Row) -> list[Row]:
    """Every line of the plan in both languages, with its clause and the place
    in the source text it came from. line_id is the clause id, plus ".2", ".3"
    when one clause gives more than one line."""
    where = {b["clause_id"]: b for b in blocks}
    lines: list[Row] = []

    def add(clause_id: str, kind: str, en: Row, hi: Row, **extra: Any) -> None:
        n = sum(1 for ln in lines if ln["clause_id"] == clause_id)
        block = where.get(clause_id)
        lines.append(
            {
                "line_id": clause_id if n == 0 else f"{clause_id}.{n + 1}",
                "clause_id": clause_id,
                "kind": kind,
                "en": en,
                "hi": hi,
                "source": {"start": block["start"], "end": block["end"]}
                if block
                else None,
                **extra,
            }
        )

    home = [m for m in plan.medicines if m.med_action != MedAction.IN_HOSPITAL_ONLY]
    for m, en, hi in zip(home, en_out["medicines"], hi_out["medicines"], strict=True):
        add(m.clause_id, "medicine", en, hi["display"])
    for f, en, hi in zip(
        plan.follow_ups, en_out["follow_ups"], hi_out["follow_ups"], strict=True
    ):
        add(f.clause_id, "follow_up", {"text": en}, {"text": hi})
    shown = [
        (w.clause_id, t)
        for w in plan.warning_signs
        for t in (w.trigger_condition, w.action)
        if t
    ]
    shown += [(d.clause_id, as_read(d)) for d in plan.diet_activity]
    for clause_id, text in shown:
        en, hi = en_out["free_text"].get(text, text), hi_out["free_text"].get(text)
        add(clause_id, "free_text", {"text": en}, {"text": hi}, source_text=text)
    return lines


def _flag(lines: list[Row], results: Row) -> list[str]:
    """Give each line the checker issues for its clause and the review notes
    that name its clause id or quote its source text. Returns what fits no line."""
    general: list[str] = []
    for line in lines:
        line["flags"] = []
    for issue in results.get("issues", []):
        hit = [ln for ln in lines if ln["clause_id"] == issue["clause_id"]]
        text = f"{issue['kind']}: {issue['detail']}"
        for ln in hit:
            ln["flags"].append(text)
        if not hit:
            general.append(text)
    for note in results.get("review", []):
        hit = [
            ln
            for ln in lines
            if re.search(rf"\b{re.escape(ln['clause_id'])}\b", note)
            or (ln.get("source_text") and ln["source_text"] in note)
        ]
        for ln in hit:
            # the card already shows its text: do not repeat it in the flag
            source = ln.get("source_text")
            short = note.removesuffix(f": {source}") if source else note
            ln["flags"].append(short)
        if not hit:
            general.append(note)
    return general


def _plan_view(store: Store, row: Row) -> Row:
    document = store.select("documents", id=row["document_id"])[0]
    runs = store.select("verification_runs", care_plan_id=row["id"])
    results = runs[-1]["layer_results_json"] if runs else {}
    plan = CarePlan.model_validate(row["canonical_json"])
    lines = _lines(
        plan,
        document["offset_ledger_json"] or [],
        row["en_output_json"],
        row["hi_output_json"],
    )
    general = _flag(lines, results)
    return {
        "id": row["id"],
        "document_id": row["document_id"],
        "version": row["version"],
        "status": row["status"],
        "needs_human_review": row["status"] == "needs_review",
        "review": results.get("review", []),
        # Stop/hold medicines and advice written in sentences may be missing.
        "unread_text": any(r.startswith(UNREAD) for r in results.get("review", [])),
        # No medicine table was read: the plan may have no medicines at all.
        "no_table": any(r.startswith(NO_TABLE) for r in results.get("review", [])),
        "general_flags": general,
        "lines": lines,
        "document": {"filename": document["filename"], "text": document["raw_text"]},
    }


@app.get("/api/care-plans/{plan_id}")
def get_plan(plan_id: str, store: StoreDep) -> Row:
    return _plan_view(store, _one(store, "care_plans", "id", plan_id))


# --- edit + publish -----------------------------------------------------------


class Edit(BaseModel):
    lang: Literal["en", "hi"]
    field: str
    text: Text
    reviewer_name: Text
    reason: str | None = None


@app.patch("/api/care-plans/{plan_id}/clause/{line_id}")
def edit_line(plan_id: str, line_id: str, edit: Edit, store: StoreDep) -> Row:
    row = _one(store, "care_plans", "id", plan_id)
    if row["status"] == "published":
        raise HTTPException(409, "This plan is published and can no longer be edited.")
    lines = _plan_view(store, row)["lines"]
    line = next((ln for ln in lines if ln["line_id"] == line_id), None)
    if line is None:
        raise HTTPException(404, "No such line in this plan.")
    if edit.field not in line[edit.lang]:
        raise HTTPException(422, f"Field must be one of: {', '.join(line[edit.lang])}.")
    before = line[edit.lang][edit.field]
    out = row["en_output_json" if edit.lang == "en" else "hi_output_json"]
    same_kind = [ln["line_id"] for ln in lines if ln["kind"] == line["kind"]]
    i = same_kind.index(line_id)
    if line["kind"] == "medicine" and edit.lang == "en":
        out["medicines"][i][edit.field] = edit.text
    elif line["kind"] == "medicine":
        out["medicines"][i]["display"][edit.field] = edit.text
        out["medicines"][i]["tts"][edit.field] = tts(edit.text)  # spoken text follows
    elif line["kind"] == "follow_up":
        out["follow_ups"][i] = edit.text
    else:
        out["free_text"][line["source_text"]] = edit.text
    column = "en_output_json" if edit.lang == "en" else "hi_output_json"
    store.update("care_plans", {column: out}, id=plan_id)
    store.insert(
        "review_audit_logs",
        {
            "care_plan_id": plan_id,
            "reviewer_name": edit.reviewer_name,
            "action": "edit",
            "clause_id": line["clause_id"],
            "before_text": before,
            "after_text": edit.text,
            "reason": edit.reason,
        },
    )
    line[edit.lang][edit.field] = edit.text
    return cast(Row, line)


class Publish(BaseModel):
    reviewer_name: Text
    acknowledge_flags: bool = False
    read_text: bool = False  # "I read the paragraphs myself" (unread_text only)
    no_medicines: bool = False  # "this summary has no medicines" (no_table only)
    reason: str | None = None


@app.post("/api/care-plans/{plan_id}/publish")
def publish(plan_id: str, body: Publish, store: StoreDep) -> dict[str, str]:
    row = _one(store, "care_plans", "id", plan_id)
    if row["status"] == "published":
        raise HTTPException(409, "Already published.")
    if row["status"] == "needs_review" and not body.acknowledge_flags:
        raise HTTPException(
            422, "This plan has review flags: confirm you checked them."
        )
    view = _plan_view(store, row)
    if view["no_table"] and not body.no_medicines:
        raise HTTPException(
            422,
            "No medicine table was found, so this plan may be missing every "
            "medicine: publish only if the summary has no medicines to take at home.",
        )
    if view["unread_text"] and not body.read_text:
        raise HTTPException(
            422,
            "The model did not read this summary's paragraphs: confirm you read "
            "them yourself for stop/hold medicines and advice.",
        )
    store.update("care_plans", {"status": "published"}, id=plan_id)
    store.insert(
        "review_audit_logs",
        {
            "care_plan_id": plan_id,
            "reviewer_name": body.reviewer_name,
            "action": "publish",
            "reason": body.reason,
        },
    )
    return {"id": plan_id, "status": "published"}


# --- fridge sheet -------------------------------------------------------------


def _result(store: Store, plan_id: str) -> Result:
    """The stored plan and its lines, as the sheets need them."""
    row = _one(store, "care_plans", "id", plan_id)
    en_out, hi_out = row["en_output_json"], row["hi_output_json"]
    simple = {
        t: (en, hi_out["free_text"].get(t)) for t, en in en_out["free_text"].items()
    }
    view = _plan_view(store, row)
    review = (
        [] if row["status"] == "published" else view["review"] or ["not published yet"]
    )
    return Result(
        plan=CarePlan.model_validate(row["canonical_json"]),
        simple=cast(dict[str, tuple[str, str]], simple),
        english=en_out,
        hindi=hi_out,
        issues=[],
        review=review,
        notes=[],
        stats=Counter(),
        readability=row["readability_json"] or [],
    )


def _pdf(pdf: bytes, name: str, download: bool) -> Response:
    """download=1 saves it as a file (a link's download attribute does not
    work across origins, and the website is on another port)."""
    saved = f'attachment; filename="{name}"'
    return Response(
        pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": saved if download else "inline"},
    )


@app.get("/api/care-plans/{plan_id}/fridge-sheet.pdf")
def fridge_sheet(
    plan_id: str, lang: Literal["en", "hi"], store: StoreDep, download: bool = False
) -> Response:
    """The A4 fridge sheet."""
    from caresetu.core.fridge import sheet_pdf  # needs WeasyPrint's libraries

    row = _one(store, "care_plans", "id", plan_id)
    shared = row["status"] == "published" and row.get("share_token")
    url = f"{public_url()}/s/{row['share_token']}" if shared else None
    pdf = sheet_pdf(_result(store, plan_id), lang, share_url=url)
    return _pdf(pdf, f"caresetu-{plan_id}-{lang}.pdf", download)


Speaker = Callable[[list[str], str], tuple[bytes, str]]


def get_speaker() -> Speaker:
    """ElevenLabs (key ELEVEN_LABS_API in .env) with Piper offline as fallback."""
    from caresetu.core.audio import eleven_from_env, piper, speak

    eleven = eleven_from_env()
    return lambda sentences, lang: speak(sentences, lang, eleven, piper)


@app.get("/api/care-plans/{plan_id}/audio")
def audio(
    plan_id: str,
    lang: Literal["en", "hi"],
    store: StoreDep,
    speaker: Annotated[Speaker, Depends(get_speaker)],
) -> Response:
    """The plan read aloud. Only a published (doctor-approved) plan is read. The
    file is stored under a hash of its script, so any change makes a new one."""
    from caresetu.core.audio import AudioUnavailable, script

    row = _one(store, "care_plans", "id", plan_id)
    if row["status"] != "published":
        raise HTTPException(409, "Audio is made only after the plan is published.")
    sentences = script(_result(store, plan_id), lang)
    said = json.dumps([lang, sentences], ensure_ascii=False).encode()
    path = f"{plan_id}/{lang}-{hashlib.sha256(said).hexdigest()[:16]}"
    stored = store.download("audio", path)
    if stored is None:
        try:
            stored = speaker(sentences, lang)
        except AudioUnavailable:
            raise HTTPException(503, "Audio is not available right now.") from None
        store.upload("audio", path, *stored)
    return Response(stored[0], media_type=stored[1])


@app.get("/api/care-plans/{plan_id}/timetable.pdf")
def timetable(
    plan_id: str, lang: Literal["en", "hi"], store: StoreDep, download: bool = False
) -> Response:
    """The 7-day tick-box timetable (A4 landscape)."""
    from caresetu.core.timetable import timetable_pdf  # needs WeasyPrint's libraries

    pdf = timetable_pdf(_result(store, plan_id), lang)
    return _pdf(pdf, f"caresetu-{plan_id}-timetable-{lang}.pdf", download)


# --- QR share link (Chunk 18) -------------------------------------------------


def get_now() -> datetime:
    return datetime.now(UTC)


NowDep = Annotated[datetime, Depends(get_now)]
# Share answers are never cached, indexed or sent on as a referrer.
PRIVATE = {
    "X-Robots-Tag": "noindex, nofollow, noarchive",
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
}
# One unlock at a time, so parallel guesses cannot all read the same count of
# wrong PINs (the API runs as one process).
_UNLOCK = threading.Lock()


class ShareOptions(BaseModel):
    pin: bool = True


@app.post("/api/care-plans/{plan_id}/share")
def make_share(plan_id: str, body: ShareOptions, store: StoreDep) -> dict[str, Any]:
    """A new link (the old one stops working) and its PIN, shown only now."""
    row = _one(store, "care_plans", "id", plan_id)
    if row["status"] != "published":
        raise HTTPException(409, "Only a published plan can be shared.")
    token, pin = new_token(), new_pin() if body.pin else None
    store.update(
        "care_plans",
        {
            "share_token": token,
            "share_pin_hash": hash_pin(pin) if pin else None,
            "share_failed": 0,
            "share_locked_until": None,
        },
        id=plan_id,
    )
    return {"token": token, "url": f"{public_url()}/s/{token}", "pin": pin}


def _shared(store: Store, token: str) -> Row:
    rows = store.select("care_plans", share_token=token)
    if not rows or rows[0]["status"] != "published":
        raise HTTPException(404, "This link is not valid.", headers=PRIVATE)
    return rows[0]


@app.get("/api/share/{token}")
def share_gate(token: str, store: StoreDep, response: Response) -> dict[str, bool]:
    """The unlock screen only: no patient data at all."""
    row = _shared(store, token)
    response.headers.update(PRIVATE)
    return {"pin_required": row["share_pin_hash"] is not None}


class Unlock(BaseModel):
    pin: Annotated[str, StringConstraints(max_length=10)] | None = None


@app.post("/api/share/{token}/unlock")
def share_unlock(
    token: str, body: Unlock, store: StoreDep, now: NowDep, response: Response
) -> dict[str, Any]:
    with _UNLOCK:
        row = _shared(store, token)
        failed = row["share_failed"]
        if failed >= MAX_FAILED:
            raise HTTPException(
                429, "This link is locked. Ask the hospital for a new one.", PRIVATE
            )
        until = row["share_locked_until"]
        until = datetime.fromisoformat(until) if isinstance(until, str) else until
        if until is not None and now < until:
            raise _locked(until, now)
        stored = row["share_pin_hash"]
        if stored is not None and not check_pin(body.pin or "", stored):
            failed += 1
            lock = now + LOCK_FOR if failed % LOCK_EVERY == 0 else None
            store.update(
                "care_plans",
                {
                    "share_failed": failed,
                    "share_locked_until": lock.isoformat() if lock else None,
                },
                id=row["id"],
            )
            if failed >= MAX_FAILED:
                raise HTTPException(
                    429, "This link is locked. Ask the hospital for a new one.", PRIVATE
                )
            if lock is not None:
                raise _locked(lock, now)
            raise HTTPException(401, "Wrong PIN.", PRIVATE)
        if failed or until is not None:
            store.update(
                "care_plans",
                {"share_failed": 0, "share_locked_until": None},
                id=row["id"],
            )
    from caresetu.core.fridge import sheet_html

    result = _result(store, row["id"])
    response.headers.update(PRIVATE)
    return {
        "plan_id": row["id"],
        "sheets": {lang: sheet_html(result, lang) for lang in ("en", "hi")},
    }


def _locked(until: datetime, now: datetime) -> HTTPException:
    wait = max(1, math.ceil((until - now).total_seconds()))
    return HTTPException(
        429,
        "Too many wrong PINs. Try again later.",
        {**PRIVATE, "Retry-After": str(wait)},
    )
