"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { editLine, getPlan, publish, sheetUrl, type Lang, type Line, type Plan } from "./api";
import styles from "./review.module.css";

const LABEL: Record<string, string> = {
  action: "Action",
  how_much: "How much",
  when: "When",
  how_long: "How long",
  note: "Note",
  text: "Text",
};

function title(line: Line): string {
  if (line.kind === "medicine") return line.en.what ?? line.clause_id;
  if (line.kind === "follow_up") return "Follow-up";
  return line.source_text ?? line.en.text ?? line.clause_id;
}

function shown(line: Line, lang: Lang, field: string): string {
  const value = line[lang][field];
  if (value) return value;
  if (lang === "hi" && line.kind === "free_text") return `${line.source_text} (as written)`;
  return "";
}

type CardProps = {
  line: Line;
  lang: Lang;
  planId: string;
  reviewer: string;
  editable: boolean;
  selected: boolean;
  onSelect: () => void;
  onSaved: (line: Line) => void;
};

function LineCard({ line, lang, planId, reviewer, editable, selected, onSelect, onSaved }: CardProps) {
  const [field, setField] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const name = title(line);
  // Postgres (jsonb) reorders keys: show them in reading order.
  const fields = Object.keys(LABEL).filter((f) => f in line[lang]);

  async function save() {
    if (!field) return;
    setError(null);
    try {
      const updated = await editLine(planId, line.line_id, {
        lang,
        field,
        text,
        reviewer_name: reviewer.trim(),
        reason,
      });
      onSaved(updated);
      setField(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not save.");
    }
  }

  return (
    <article aria-label={name} className={selected ? styles.cardSelected : styles.card}>
      <button type="button" className={styles.cardTitle} onClick={onSelect}>
        {name}
      </button>
      {line.flags.map((flag) => (
        <p key={flag} className={styles.flag}>
          {flag}
        </p>
      ))}
      <dl className={styles.fields}>
        {fields.map((f) => (
          <div key={f} className={styles.field}>
            <dt>{LABEL[f] ?? f}</dt>
            <dd>{shown(line, lang, f) || "—"}</dd>
            {editable && field !== f && (
              <button
                type="button"
                aria-label={`Edit ${LABEL[f] ?? f}`}
                onClick={() => {
                  setField(f);
                  setText(line[lang][f] ?? line.source_text ?? "");
                  setReason("");
                }}
              >
                Edit
              </button>
            )}
          </div>
        ))}
      </dl>
      {field && (
        <div className={styles.editor}>
          <label>
            New text
            <textarea value={text} onChange={(e) => setText(e.target.value)} rows={2} />
          </label>
          <label>
            Reason
            <input value={reason} onChange={(e) => setReason(e.target.value)} />
          </label>
          {!reviewer.trim() && <p className={styles.hint}>Enter your name at the top first.</p>}
          <button type="button" disabled={!reviewer.trim() || !text.trim()} onClick={save}>
            Save
          </button>
          <button type="button" onClick={() => setField(null)}>
            Cancel
          </button>
          {error && <p className={styles.error}>{error}</p>}
        </div>
      )}
    </article>
  );
}

export default function PlanView({ initial }: { initial: Plan }) {
  const [plan, setPlan] = useState(initial);
  const [lang, setLang] = useState<Lang>("en");
  const [selected, setSelected] = useState<string | null>(null);
  const [reviewer, setReviewer] = useState("");
  const [ticked, setTicked] = useState(false);
  const [readText, setReadText] = useState(false);
  const [noMedicines, setNoMedicines] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const mark = useRef<HTMLElement>(null);

  const published = plan.status === "published";
  const flagged = plan.lines.filter((l) => l.flags.length > 0);
  const checked = plan.lines.filter((l) => l.flags.length === 0);
  const source = plan.lines.find((l) => l.line_id === selected)?.source ?? null;
  const canPublish =
    !published &&
    reviewer.trim() !== "" &&
    (!plan.needs_human_review || ticked) &&
    (!plan.unread_text || readText) &&
    (!plan.no_table || noMedicines);

  useEffect(() => {
    mark.current?.scrollIntoView?.({ block: "center" });
  }, [selected]);

  function saved(updated: Line) {
    setPlan((p) => ({
      ...p,
      lines: p.lines.map((l) => (l.line_id === updated.line_id ? updated : l)),
    }));
  }

  async function onPublish() {
    setError(null);
    try {
      await publish(plan.id, reviewer.trim(), ticked, readText, noMedicines);
      setPlan(await getPlan(plan.id));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not publish.");
    }
  }

  const card = (line: Line) => (
    <LineCard
      key={line.line_id}
      line={line}
      lang={lang}
      planId={plan.id}
      reviewer={reviewer}
      editable={!published}
      selected={line.line_id === selected}
      onSelect={() => setSelected(line.line_id)}
      onSaved={saved}
    />
  );

  const text = plan.document.text;
  return (
    <div className={styles.review}>
      <div className={styles.toolbar}>
        <label>
          Reviewer name
          <input value={reviewer} onChange={(e) => setReviewer(e.target.value)} />
        </label>
        <span className={styles.langs}>
          <button type="button" aria-pressed={lang === "en"} onClick={() => setLang("en")}>
            English
          </button>
          <button type="button" aria-pressed={lang === "hi"} onClick={() => setLang("hi")}>
            हिन्दी
          </button>
        </span>
      </div>

      {plan.no_table && !published && (
        <div role="alert" className={styles.unread}>
          <strong>No medicine table was found in this summary.</strong> CareSetu reads
          medicines from the discharge medicine table, so this plan may be missing every
          medicine. Do not publish it unless the summary really has no medicines to take at
          home.
        </div>
      )}

      {plan.unread_text && !published && (
        <div role="alert" className={styles.unread}>
          <strong>The model could not read this summary&apos;s paragraphs.</strong> Medicines
          to stop or hold that are written in sentences (not in the table), tapers, diet and
          activity advice may be missing from this plan. Upload again in a minute (the model&apos;s
          limit resets), or read the paragraphs on the right yourself before publishing.
        </div>
      )}

      <div className={styles.columns}>
        <div className={styles.lines}>
          <section aria-label="Needs review">
            <h2>⚠ Needs review ({flagged.length})</h2>
            {flagged.map(card)}
          </section>
          {plan.general_flags.length > 0 && (
            <section aria-label="General notes">
              <h2>General notes ({plan.general_flags.length})</h2>
              <ul>
                {plan.general_flags.map((note) => (
                  <li key={note} className={styles.flag}>
                    {note}
                  </li>
                ))}
              </ul>
            </section>
          )}
          <section aria-label="Checked lines">
            <h2>✓ Checked lines ({checked.length})</h2>
            {checked.map(card)}
          </section>
        </div>

        <div className={styles.source}>
          <h2>Source · {plan.document.filename}</h2>
          <pre aria-label="Source text">
            {source ? (
              <>
                {text.slice(0, source.start)}
                <mark ref={mark}>{text.slice(source.start, source.end)}</mark>
                {text.slice(source.end)}
              </>
            ) : (
              text
            )}
          </pre>
        </div>
      </div>

      <div className={styles.publish}>
        {published ? (
          <>
            <strong>Published</strong>
            <Link href={`/sheet/${plan.id}`}>Open patient sheet</Link>
          </>
        ) : (
          <>
            {plan.needs_human_review && (
              <label>
                <input
                  type="checkbox"
                  checked={ticked}
                  onChange={(e) => setTicked(e.target.checked)}
                />
                I checked every flag
              </label>
            )}
            {plan.unread_text && (
              <label>
                <input
                  type="checkbox"
                  checked={readText}
                  onChange={(e) => setReadText(e.target.checked)}
                />
                I read the paragraphs myself: no stop/hold medicine or advice is missing
              </label>
            )}
            {plan.no_table && (
              <label>
                <input
                  type="checkbox"
                  checked={noMedicines}
                  onChange={(e) => setNoMedicines(e.target.checked)}
                />
                I checked the summary: it has no medicines to take at home
              </label>
            )}
            <button type="button" disabled={!canPublish} onClick={onPublish}>
              Publish
            </button>
          </>
        )}
        <a href={sheetUrl(plan.id, "en")} target="_blank" rel="noreferrer">
          English sheet (PDF)
        </a>
        <a href={sheetUrl(plan.id, "hi")} target="_blank" rel="noreferrer">
          Hindi sheet (PDF)
        </a>
        {error && <p className={styles.error}>{error}</p>}
      </div>
    </div>
  );
}
