-- Run once in the Supabase SQL Editor (after 008). No new grants: the tables already have them.
alter table public.agent_tasks add column if not exists send_to text;  -- null = follow the default for its kind
alter table public.agent_settings
  add column if not exists send_once   text,
  add column if not exists send_repeat text,
  add column if not exists send_brief  text,
  add column if not exists last_door   text;  -- where the owner last wrote or pressed a button
