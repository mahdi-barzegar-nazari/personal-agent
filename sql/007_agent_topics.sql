-- Run once in the Supabase SQL Editor (after 006).
create table if not exists public.agent_topics (
  id         bigint generated always as identity primary key,
  chat_id    bigint not null,
  title      text   not null,
  query      text   not null,
  status     text   not null default 'pending' check (status in ('pending', 'open')),
  seen       jsonb  not null default '[]',  -- links already sent, so the brief shows only new ones
  last_sent  date,
  created_at timestamptz not null default now()
);
alter table public.agent_topics enable row level security;
grant select, insert, update, delete on public.agent_topics to service_role;

-- Searching and summarising takes longer than the old 10 s wait. Changes only the timeout; no secret needed.
select cron.alter_job(
  job_id := jobid,
  command := replace(command, 'timeout_milliseconds := 10000', 'timeout_milliseconds := 60000')
) from cron.job where jobname = 'agent-tick';
