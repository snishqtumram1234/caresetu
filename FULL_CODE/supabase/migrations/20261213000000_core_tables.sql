-- Chunk 11: the 5 tables (columns from spec Part 7) and 3 private buckets.
-- Locked to the backend: RLS on with no policies, and no table rights for the
-- browser roles (anon, authenticated). The backend uses the secret key
-- (service_role), which bypasses RLS. The browser reads nothing directly; job
-- progress comes from the API (GET /api/jobs/{id}), not Realtime.
-- Assumption: stage / status / action values below are ours, not the spec's
-- (it names only Extracting -> Verifying -> Ready).

create table public.documents (
  id uuid primary key default gen_random_uuid(),
  content_sha256 text not null unique,
  filename text not null,
  raw_text text not null,
  offset_ledger_json jsonb,
  domain_tag text,
  created_at timestamptz not null default now()
);

create table public.jobs (
  job_id uuid primary key default gen_random_uuid(),
  document_id uuid not null references public.documents (id),
  stage text not null default 'queued'
    check (stage in ('queued', 'extracting', 'verifying', 'ready', 'failed')),
  progress_pct integer not null default 0
    check (progress_pct between 0 and 100),
  error_msg text,
  updated_at timestamptz not null default now()
);

create table public.care_plans (
  id uuid primary key default gen_random_uuid(),
  document_id uuid not null references public.documents (id),
  version integer not null default 1 check (version >= 1),
  canonical_json jsonb,
  en_output_json jsonb,
  hi_output_json jsonb,
  readability_json jsonb,
  status text not null default 'draft'
    check (status in ('draft', 'needs_review', 'published')),
  share_token text unique,
  created_at timestamptz not null default now(),
  unique (document_id, version)
);

create table public.verification_runs (
  id uuid primary key default gen_random_uuid(),
  care_plan_id uuid not null references public.care_plans (id),
  layer_results_json jsonb,
  repair_diffs_json jsonb,
  overall_status text not null,
  created_at timestamptz not null default now()
);

create table public.review_audit_logs (
  id uuid primary key default gen_random_uuid(),
  care_plan_id uuid not null references public.care_plans (id),
  reviewer_name text not null,
  action text not null
    check (action in ('edit', 'override', 'escalate', 'publish')),
  clause_id text,
  before_text text,
  after_text text,
  reason text,
  created_at timestamptz not null default now()
);

create index on public.jobs (document_id);
create index on public.care_plans (document_id);
create index on public.verification_runs (care_plan_id);
create index on public.review_audit_logs (care_plan_id);

-- Lock 1: RLS on, no policies -> anon / authenticated see and change nothing.
alter table public.documents enable row level security;
alter table public.jobs enable row level security;
alter table public.care_plans enable row level security;
alter table public.verification_runs enable row level security;
alter table public.review_audit_logs enable row level security;

-- Lock 2: no table rights for the browser roles at all.
revoke all on table
  public.documents, public.jobs, public.care_plans,
  public.verification_runs, public.review_audit_logs
from anon, authenticated;

-- The audit log is append-only, for the backend too.
revoke update, delete, truncate on table public.review_audit_logs
from service_role, anon, authenticated;

-- Private buckets; storage.objects has no policies for them, so only the
-- backend (service_role) can read or write files.
insert into storage.buckets (id, name, public)
values
  ('uploads', 'uploads', false),
  ('pdfs', 'pdfs', false),
  ('audio', 'audio', false)
on conflict (id) do nothing;
