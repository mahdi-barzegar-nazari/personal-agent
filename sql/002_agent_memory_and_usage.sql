-- Run once in the Supabase SQL Editor (after 001).
-- Conversation memory: the last few messages per chat, so the model keeps context between requests.
create table if not exists public.agent_messages (
  id         uuid primary key default gen_random_uuid(),
  chat_id    bigint not null,
  role       text   not null check (role in ('user', 'assistant')),
  content    text   not null,
  created_at timestamptz not null default now()
);
create index if not exists agent_messages_chat_created_idx
  on public.agent_messages (chat_id, created_at desc);
alter table public.agent_messages enable row level security;
grant select, insert, delete on public.agent_messages to service_role;

-- Daily counter: one row per day and chat. This is what enforces the daily message limit.
create table if not exists public.agent_usage (
  day     date    not null,
  chat_id bigint  not null,
  count   integer not null default 0,
  primary key (day, chat_id)
);
alter table public.agent_usage enable row level security;
grant select, insert, update on public.agent_usage to service_role;

-- Atomic "count one more call and tell me the total" (called by the app through the REST API).
create or replace function public.agent_bump_usage(p_day date, p_chat bigint)
returns integer
language sql
as $$
  insert into public.agent_usage (day, chat_id, count)
  values (p_day, p_chat, 1)
  on conflict (day, chat_id) do update set count = public.agent_usage.count + 1
  returning public.agent_usage.count;
$$;
revoke all on function public.agent_bump_usage(date, bigint) from public, anon, authenticated;
grant execute on function public.agent_bump_usage(date, bigint) to service_role;
