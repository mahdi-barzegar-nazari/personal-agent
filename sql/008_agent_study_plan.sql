-- Run once in the Supabase SQL Editor (after 007). No new grants: the table already has them.
alter table public.agent_tasks
  add column if not exists plan bigint;  -- sessions proposed together as one study plan share this number
