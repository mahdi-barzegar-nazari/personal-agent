-- Run once in the Supabase SQL Editor.
-- Remembers which Telegram updates were already handled, so Telegram retries never run twice.
create table if not exists public.agent_processed_updates (
  update_id  bigint primary key,
  created_at timestamptz not null default now()
);

-- Row Level Security on, with no policies: the public (anon) key can do nothing here.
-- Only the server-side secret key, which bypasses RLS, can read and write.
alter table public.agent_processed_updates enable row level security;
grant select, insert, delete on public.agent_processed_updates to service_role;
