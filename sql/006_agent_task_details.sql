-- Run once in the Supabase SQL Editor (after 004). No new grants: the table already has them.
alter table public.agent_tasks
  add column if not exists note           text,     -- friendly reminder text the owner confirmed
  add column if not exists repeat_minutes integer check (repeat_minutes is null or repeat_minutes >= 15),
  add column if not exists repeat_night   boolean not null default false,
  add column if not exists replaces       bigint;   -- a pending edit points at the task it replaces
