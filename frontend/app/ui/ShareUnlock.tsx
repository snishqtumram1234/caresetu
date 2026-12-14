"use client";

import { useEffect, useState, type FormEvent } from "react";

import {
  audioUrl,
  shareGate,
  sheetUrl,
  unlockShare,
  VOICE_CREDIT,
  WAKING,
  type Lang,
  type Unlocked,
} from "./api";
import styles from "./review.module.css";

// The patient's page behind the QR code. Nothing about the patient is shown
// (or fetched) until the right PIN; the sheet is the same checked, escaped
// HTML as the PDF, shown in a sandbox (no scripts).
export default function ShareUnlock({ token }: { token: string }) {
  const [gate, setGate] = useState<{ pin_required: boolean } | null>(null);
  const [pin, setPin] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState<Unlocked | null>(null);
  const [lang, setLang] = useState<Lang>("en");

  useEffect(() => {
    shareGate(token).then(setGate, (e: unknown) =>
      setError(e instanceof Error ? e.message : "This link is not valid."),
    );
  }, [token]);

  async function unlock(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setOpen(await unlockShare(token, gate?.pin_required ? pin : null));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not open the sheet.");
    } finally {
      setBusy(false);
    }
  }

  if (open) {
    return (
      <>
        <div className={styles.toolbar}>
          <span className={styles.langs}>
            <button type="button" aria-pressed={lang === "en"} onClick={() => setLang("en")}>
              English
            </button>
            <button type="button" aria-pressed={lang === "hi"} onClick={() => setLang("hi")}>
              हिन्दी
            </button>
          </span>
          <a href={`${sheetUrl(open.plan_id, lang)}&download=1`}>Download PDF</a>
        </div>
        <p>
          <audio aria-label="Listen" controls preload="none" src={audioUrl(open.plan_id, lang)} />
          <br />
          <small>{VOICE_CREDIT}</small>
        </p>
        <iframe
          title="Your sheet"
          sandbox=""
          srcDoc={open.sheets[lang]}
          className={styles.preview}
        />
      </>
    );
  }
  return (
    <form onSubmit={unlock}>
      {gate?.pin_required && (
        <p>
          <label>
            PIN{" "}
            <input
              inputMode="numeric"
              autoComplete="off"
              maxLength={4}
              value={pin}
              onChange={(e) => setPin(e.target.value)}
            />
          </label>
        </p>
      )}
      {gate && (
        <button type="submit" disabled={busy}>
          {gate.pin_required ? "Open" : "Open my sheet"}
        </button>
      )}
      {error && <p className={styles.error}>{error}</p>}
      {!gate && !error && <p>{WAKING}</p>}
    </form>
  );
}
