"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { getPlan, sheetUrl, type Lang, type Plan } from "./api";
import styles from "./review.module.css";

// Page 2: the A4 fridge sheet in English or Hindi, previewed and downloadable.
export default function Sheet({ planId }: { planId: string }) {
  const [plan, setPlan] = useState<Plan | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [lang, setLang] = useState<Lang>("en");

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
  if (!plan) return <p>Loading…</p>;
  const url = sheetUrl(plan.id, lang);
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
        <a href={`${url}&download=1`}>Download PDF</a>
      </div>
      {plan.status !== "published" && (
        <p className={styles.error}>
          Draft: not published yet. A doctor must check it before it is given to the patient.
        </p>
      )}
      <iframe title="Sheet preview" src={url} className={styles.preview} />
      <p>
        <Link href="/">← Back to review</Link>
      </p>
    </>
  );
}
