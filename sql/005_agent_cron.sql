-- Run in the Supabase SQL Editor after TICK_SECRET is set in Vercel.
-- Replace YOUR-PROJECT and PUT_TICK_SECRET_HERE (in the editor only, never in the repository).
-- Running it again updates the job.
create extension if not exists pg_cron;
create extension if not exists pg_net;

select cron.schedule('agent-tick', '* * * * *', $$
  select net.http_post(
    url := 'https://YOUR-PROJECT.vercel.app/api/tick',
    headers := jsonb_build_object('Content-Type', 'application/json', 'X-Tick-Secret', 'PUT_TICK_SECRET_HERE'),
    body := '{}'::jsonb,
    timeout_milliseconds := 60000
  );
$$);

select cron.schedule('agent-cron-cleanup', '30 2 * * *', $$
  delete from cron.job_run_details where end_time < now() - interval '7 days';
$$);
