"use client";

import { useState } from "react";

import { getJob, getPlan, processFile, type Job, type Plan } from "./api";
import PlanView from "./PlanView";
import styles from "./review.module.css";

const STAGE: Record<Job["stage"], string> = {
  queued: "Waiting…",
  extracting: "Reading…",
  verifying: "Verifying…",
  ready: "Done",
  failed: "Failed",
};

const sleep = (ms: number) => new Promise((done) => setTimeout(done, ms));

// Upload -> poll the job every pollMs (no Realtime: the browser holds no
// Supabase key) -> show the plan for review.
export default function Review({ pollMs = 1500 }: { pollMs?: number }) {
  const [file, setFile] = useState<File | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function start() {
    if (!file) return;
    setBusy(true);
    setError(null);
    setPlan(null);
    setJob(null);
    try {
      const { job_id } = await processFile(file);
      for (;;) {
        const current = await getJob(job_id);
        setJob(current);
        if (current.stage === "ready" && current.care_plan_id) {
          setPlan(await getPlan(current.care_plan_id));
          break;
        }
        if (current.stage === "failed") break;
        await sleep(pollMs);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className={styles.upload}>
        <label>
          Discharge summary
          <input
            type="file"
            accept=".pdf,.txt"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          />
        </label>
        <button type="button" disabled={!file || busy} onClick={start}>
          Process
        </button>
        {job && (
          <span className={styles.progress}>
            <progress aria-label="Progress" value={job.progress_pct} max={100} />
            {STAGE[job.stage]} {job.progress_pct}%
          </span>
        )}
      </div>
      {job?.stage === "failed" && <p className={styles.error}>{job.error_msg}</p>}
      {error && <p className={styles.error}>{error}</p>}
      {plan && <PlanView key={plan.id} initial={plan} />}
    </>
  );
}
