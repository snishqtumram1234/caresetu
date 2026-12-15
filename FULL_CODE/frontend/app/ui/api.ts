// Calls to the CareSetu API (backend/caresetu/api.py). The browser never talks
// to Supabase: it holds no key at all, only this API's address.

export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type Lang = "en" | "hi";
export type Fields = Record<string, string | null>;

export type Line = {
  line_id: string;
  clause_id: string;
  kind: "medicine" | "follow_up" | "free_text";
  en: Fields;
  hi: Fields;
  source: { start: number; end: number } | null;
  source_text?: string;
  flags: string[];
};

export type Plan = {
  id: string;
  document_id: string;
  version: number;
  status: "draft" | "needs_review" | "published";
  needs_human_review: boolean;
  review: string[];
  unread_text: boolean; // the model did not read the paragraphs
  no_table: boolean; // no medicine table was read: maybe no medicines at all
  general_flags: string[];
  lines: Line[];
  document: { filename: string; text: string };
};

export type Job = {
  job_id: string;
  stage: "queued" | "extracting" | "verifying" | "ready" | "failed";
  progress_pct: number;
  error_msg: string | null;
  care_plan_id: string | null;
};

export const OFFLINE = "Cannot reach the CareSetu server. Check the connection and try again.";
export const SERVER_ERROR = "The server had a problem. Try again in a minute.";
// The free backend sleeps when idle; the first request wakes it.
export const WAKING = "Loading… The first visit can take up to a minute while the server wakes up.";

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let r: Response;
  try {
    r = await fetch(`${API}${path}`, init);
  } catch {
    throw new Error(OFFLINE); // no answer at all (offline, server down, blocked)
  }
  if (!r.ok) {
    const body = await r.json().catch(() => null);
    const detail = body?.detail;
    if (typeof detail === "string") throw new Error(detail);
    throw new Error(r.status >= 500 ? SERVER_ERROR : `Request failed (${r.status})`);
  }
  return (await r.json()) as T;
}

function json(method: string, body: unknown): RequestInit {
  return {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
}

export function processFile(file: File): Promise<{ job_id: string; document_id: string }> {
  const form = new FormData();
  form.append("file", file);
  return call("/api/documents/process", { method: "POST", body: form });
}

export function getJob(jobId: string): Promise<Job> {
  return call(`/api/jobs/${jobId}`);
}

export function getPlan(planId: string): Promise<Plan> {
  return call(`/api/care-plans/${planId}`);
}

export type Edit = {
  lang: Lang;
  field: string;
  text: string;
  reviewer_name: string;
  reason: string;
};

export function editLine(planId: string, lineId: string, edit: Edit): Promise<Line> {
  return call(`/api/care-plans/${planId}/clause/${lineId}`, json("PATCH", edit));
}

export function publish(
  planId: string,
  reviewerName: string,
  acknowledgeFlags: boolean,
  readText: boolean,
  noMedicines: boolean,
): Promise<{ id: string; status: string }> {
  return call(
    `/api/care-plans/${planId}/publish`,
    json("POST", {
      reviewer_name: reviewerName,
      acknowledge_flags: acknowledgeFlags,
      read_text: readText,
      no_medicines: noMedicines,
    }),
  );
}

export type SheetKind = "fridge-sheet" | "timetable";

export function sheetUrl(planId: string, lang: Lang, kind: SheetKind = "fridge-sheet"): string {
  return `${API}/api/care-plans/${planId}/${kind}.pdf?lang=${lang}`;
}

export type Run = {
  name: string;
  date: string;
  commit: string;
  correct: number;
  total: number;
  errors: Record<string, number>;
};

export type Scores = { note: string; runs: Run[] };

export type Issue = { kind: string; clause_id: string; detail: string };

export type MutationResult = {
  name: string;
  before: string;
  after: string;
  next_step: string;
  clean_issues: Issue[];
  issues: Issue[];
};

export function getScores(): Promise<Scores> {
  return call("/api/scores");
}

export function mutate(name: string): Promise<MutationResult> {
  return call(`/api/demo/mutate/${name}`, { method: "POST" });
}

// The free ElevenLabs plan asks for this credit; Piper speaks if ElevenLabs fails.
export const VOICE_CREDIT = "Voice: ElevenLabs (elevenlabs.io), or Piper when it is not available.";

// The plan read aloud: only for a published plan (the API answers 409 otherwise).
export function audioUrl(planId: string, lang: Lang): string {
  return `${API}/api/care-plans/${planId}/audio?lang=${lang}`;
}

// --- QR share link (Chunk 18) ---

export type Share = { token: string; url: string; pin: string | null };

// A new link for a published plan; the old one stops working. The PIN is shown only now.
export function makeShare(planId: string, pin: boolean): Promise<Share> {
  return call(`/api/care-plans/${planId}/share`, json("POST", { pin }));
}

// The unlock screen: no patient data, only whether a PIN is needed.
export function shareGate(token: string): Promise<{ pin_required: boolean }> {
  return call(`/api/share/${encodeURIComponent(token)}`);
}

export type Unlocked = { plan_id: string; sheets: Record<Lang, string> };

export function unlockShare(token: string, pin: string | null): Promise<Unlocked> {
  return call(`/api/share/${encodeURIComponent(token)}/unlock`, json("POST", { pin }));
}
