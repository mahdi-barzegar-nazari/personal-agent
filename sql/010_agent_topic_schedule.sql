-- Run once in the Supabase SQL Editor (after 007). No new grants: the table already has them.
alter table public.agent_topics
  add column if not exists at_time    text,    -- 'HH:MM' Tehran; null = together with the morning brief
  add column if not exists every_days integer not null default 1 check (every_days between 1 and 30),
  add column if not exists next_due   date;    -- next day a topic with its own time is sent
