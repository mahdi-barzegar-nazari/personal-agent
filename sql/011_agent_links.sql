-- Run once in the Supabase SQL Editor. Links the bot showed, so a button can open them inside the bot.
create table if not exists public.agent_links (
  id         bigint generated always as identity primary key,
  chat_id    bigint not null,
  batch      bigint not null,                  -- links shown in one message
  kind       text   not null default 'news',   -- 'news' (shown to the owner) or 'page' (opened)
  url        text   not null,
  created_at timestamptz not null default now()
);
create index if not exists agent_links_chat_idx on public.agent_links (chat_id, kind, batch desc);
alter table public.agent_links enable row level security;
grant select, insert, delete on public.agent_links to service_role;
