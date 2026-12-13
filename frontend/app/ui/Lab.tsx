"use client";

import { useEffect, useState } from "react";

import { getScores, mutate, type MutationResult, type Scores } from "./api";
import styles from "./review.module.css";

// Page 3: the scorecard, and six buttons that each break a clean demo plan one
// way so the real safety checker can be seen catching it.
const BUTTONS: [string, string][] = [
  ["drop_medicine", "Drop a medicine"],
  ["alter_dose", "Alter dose (75 mg → 150 mg)"],
  ["shift_frequency", "Frequency shift (1 tab BD → 2 tab OD)"],
  ["inject_timing", 'Inject "morning with food"'],
  ["flip_english", "Flip English negation"],
  ["flip_hindi", "Flip Hindi negation"],
];

function pct(correct: number, total: number): string {
  return `${correct}/${total} (${((100 * correct) / total).toFixed(1)}%)`;
}

function words(key: string): string {
  const text = key.replaceAll("_", " ");
  return text[0].toUpperCase() + text.slice(1);
}

export default function Lab() {
  const [scores, setScores] = useState<Scores | null>(null);
  const [result, setResult] = useState<MutationResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    getScores().then(setScores, () => setError("Could not load the scores."));
  }, []);

  async function run(name: string) {
    setBusy(true);
    setError(null);
    try {
      setResult(await mutate(name));
    } catch {
      setError("Could not run that mutation.");
    } finally {
      setBusy(false);
    }
  }

  const errorKeys = scores ? Object.keys(scores.runs[0]?.errors ?? {}) : [];
  const kinds = result ? [...new Set(result.issues.map((i) => i.kind))] : [];
  return (
    <>
      <h2>Score</h2>
      {scores && (
        <>
          <p>{scores.note}</p>
          <table aria-label="Scores" className={styles.scores}>
            <thead>
              <tr>
                <th></th>
                {scores.runs.map((r) => (
                  <th key={r.name}>{r.name}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              <tr>
                <th>Key medicines fully correct</th>
                {scores.runs.map((r) => (
                  <td key={r.name}>
                    <strong>{pct(r.correct, r.total)}</strong>
                  </td>
                ))}
              </tr>
              {errorKeys.map((k) => (
                <tr key={k}>
                  <th>{words(k)}</th>
                  {scores.runs.map((r) => (
                    <td key={r.name}>{r.errors[k] ?? "–"}</td>
                  ))}
                </tr>
              ))}
              <tr>
                <th>Run</th>
                {scores.runs.map((r) => (
                  <td key={r.name}>
                    {r.date} · {r.commit}
                  </td>
                ))}
              </tr>
            </tbody>
          </table>
        </>
      )}

      <h2>Break it</h2>
      <p>
        Each button takes a clean demo plan (test data, not a patient), changes one thing, and runs
        the real safety checker on it.
      </p>
      <div className={styles.toolbar}>
        {BUTTONS.map(([name, label]) => (
          <button key={name} type="button" disabled={busy} onClick={() => run(name)}>
            {label}
          </button>
        ))}
      </div>
      {error && <p className={styles.error}>{error}</p>}
      {result && (
        <section aria-label="Result" className={styles.result}>
          <p>
            <strong>{kinds.length ? `Caught: ${kinds.join(", ")}` : "Not caught"}</strong>
          </p>
          <p>
            Before: <code>{result.before}</code>
          </p>
          <p>
            After: <code>{result.after}</code>
          </p>
          <ul>
            {result.issues.map((i, n) => (
              <li key={n}>
                {i.kind} ({i.clause_id}): {i.detail}
              </li>
            ))}
          </ul>
          <p>
            {result.clean_issues.length === 0
              ? "Clean case: no problems found before the change."
              : `Clean case already had ${result.clean_issues.length} problem(s).`}
          </p>
          <p>{result.next_step}</p>
        </section>
      )}
    </>
  );
}
