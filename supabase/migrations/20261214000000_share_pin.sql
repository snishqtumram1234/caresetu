-- Chunk 18: the QR share link's PIN and its rate limit. The PIN itself is
-- never stored: only a salted PBKDF2 hash. Wrong PINs are counted here (not in
-- memory) so a restart does not reset the limit. Rights are unchanged:
-- service_role already has them on care_plans; the browser roles have none.
alter table public.care_plans
  add column share_pin_hash text,
  add column share_failed integer not null default 0 check (share_failed >= 0),
  add column share_locked_until timestamptz;
