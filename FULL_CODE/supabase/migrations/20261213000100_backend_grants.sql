-- The hosted project does not grant new tables to the API roles by default, so
-- the backend (service_role) needs explicit rights. The browser roles (anon,
-- authenticated) still get none. The audit log stays append-only: read and add.

grant select, insert, update, delete on table
  public.documents, public.jobs, public.care_plans, public.verification_runs
to service_role;

grant select, insert on table public.review_audit_logs to service_role;
