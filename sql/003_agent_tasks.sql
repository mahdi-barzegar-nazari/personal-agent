-- Run once in the Supabase SQL Editor (after 002).
-- The owner's tasks. 'pending' = proposed by the assistant, waiting for the confirm button.
create table if not exists public.agent_tasks (
  id         bigint generated always as identity primary key,
  chat_id    bigint not null,
  title      text   not null,
  due        date,
  status     text   not null default 'pending' check (status in ('pending', 'open', 'done')),
  created_at timestamptz not null default now(),
  done_at    timestamptz
);
create index if not exists agent_tasks_chat_status_idx on public.agent_tasks (chat_id, status, due);
alter table public.agent_tasks enable row level security;
grant select, insert, update, delete on public.agent_tasks to service_role;
