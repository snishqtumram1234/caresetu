-- Chunk 12: a job points at the care plan it produced (the same file can be
-- processed again, giving version 2). Rights are unchanged: service_role
-- already has them on jobs; the browser roles have none.
alter table public.jobs
  add column care_plan_id uuid references public.care_plans (id);
