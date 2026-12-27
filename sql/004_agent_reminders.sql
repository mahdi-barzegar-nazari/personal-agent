-- Run once in the Supabase SQL Editor (after 003).
alter table public.agent_tasks
  add column if not exists remind_at   timestamptz,
  add column if not exists reminded_at timestamptz;

create table if not exists public.agent_settings (
  chat_id    bigint primary key,
  brief_time text,          -- 'HH:MM' Tehran time, null = off
  last_brief date,
  last_tick  timestamptz
);
alter table public.agent_settings enable row level security;
grant select, insert, update on public.agent_settings to service_role;
