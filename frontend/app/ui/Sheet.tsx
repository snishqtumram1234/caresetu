"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import {
  audioUrl,
  getPlan,
  makeShare,
  sheetUrl,
  type Lang,
  type Plan,
  type Share,
  type SheetKind,
  VOICE_CREDIT,
  WAKING,
} from "./api";
import styles from "./review.module.css";

// Page 2: the A4 fridge sheet or the 7-day timetable, in English or Hindi,
// previewed and downloadable.
export default function Sheet({ planId }: { planId: string }) {
  const [plan, setPlan] = useState<Plan | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [lang, setLang] = useState<Lang>("en");
  const [kind, setKind] = useState<SheetKind>("fridge-sheet");
  const [shared, setShared] = useState(0); // reloads the preview: the sheet gains the QR

  useEffect(() => {
    getPlan(planId).then(setPlan, (e: unknown) =>
      setError(
        e instanceof Error && e.message === "Not found."
          ? "Care plan not found."
          : "Could not load the care plan.",
      ),
    );
  }, [planId]);

  if (error) return <p className={styles.error}>{error}</p>;
  if (!plan) return <p>{WAKING}</p>;
  const url = sheetUrl(plan.id, lang, kind);
  return (
    <>
      <div className={styles.toolbar}>
        <span>
          {plan.document.filename} · version {plan.version} ·{" "}
          {plan.status === "published" ? "Published" : "Draft"}
        </span>
        <span className={styles.langs}>
          <button type="button" aria-pressed={lang === "en"} onClick={() => setLang("en")}>
            English
          </button>
          <button type="button" aria-pressed={lang === "hi"} onClick={() => setLang("hi")}>
            हिन्दी
          </button>
        </span>
        <span className={styles.langs}>
          <button
            type="button"
            aria-pressed={kind === "fridge-sheet"}
            onClick={() => setKind("fridge-sheet")}
          >
            Fridge sheet
          </button>
          <button
            type="button"
            aria-pressed={kind === "timetable"}
            onClick={() => setKind("timetable")}
          >
            7-day timetable
          </button>
        </span>
        <a href={`${url}&download=1`}>Download PDF</a>
      </div>
      {plan.status !== "published" && (
        <p className={styles.error}>
          Draft: not published yet. A doctor must check it before it is given to the patient.
        </p>
      )}
      {plan.status === "published" ? (
        <p>
          {/* Read aloud only once a doctor has approved the plan. */}
          <audio aria-label="Listen" controls preload="none" src={audioUrl(plan.id, lang)} />
          <br />
          <small>{VOICE_CREDIT}</small>
        </p>
      ) : (
        <p>Audio is made only after a doctor publishes the plan.</p>
      )}
      {plan.status === "published" && <SharePanel planId={plan.id} onShared={setShared} />}
      <iframe key={shared} title="Sheet preview" src={url} className={styles.preview} />
      <p>
        <Link href="/">← Back to review</Link>
      </p>
    </>
  );
}

// The QR share link: made only for a published plan. The PIN is shown once.
function SharePanel({ planId, onShared }: { planId: string; onShared: (n: number) => void }) {
  const [askPin, setAskPin] = useState(true);
  const [share, setShare] = useState<Share | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function create() {
    setError(null);
    try {
      setShare(await makeShare(planId, askPin));
      onShared(Date.now());
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not make a share link.");
    }
  }

  return (
    <div className={styles.toolbar}>
      <label>
        <input type="checkbox" checked={askPin} onChange={(e) => setAskPin(e.target.checked)} />{" "}
        Ask for a PIN
      </label>
      <button type="button" onClick={create}>
        {share ? "Make a new link (the old one stops working)" : "Create share link"}
      </button>
      {share && (
        <span>
          Link (QR on the fridge sheet): <code>{share.url}</code>
          {share.pin ? (
            <>
              {" "}
              · PIN: <strong>{share.pin}</strong> (shown only now: give it to the patient)
            </>
          ) : (
            " · no PIN"
          )}
        </span>
      )}
      {error && <span className={styles.error}>{error}</span>}
    </div>
  );
}
