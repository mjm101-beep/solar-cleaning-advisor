-- ECEG 301 Team 5 - Solar Panel Cleaning Advisor
-- Stores every decision the ESP32 makes so the solar-field manager can see it on the dashboard.

-- 1) Reports table -----------------------------------------------------------
create table public.cleaning_reports (
  id               bigint generated always as identity primary key,
  created_at       timestamptz not null default now(),
  device_id        text        not null,

  -- measurements over the decision period
  clean_power_w    double precision not null,   -- average power of the cleaned test panel
  dirty_power_w    double precision not null,   -- average power of the uncleaned test panel
  clean_energy_wh  double precision,            -- energy of cleaned panel over the period
  dirty_energy_wh  double precision,            -- energy of uncleaned panel over the period
  period_seconds   integer,
  sample_count     integer,

  -- economics
  loss_percent     double precision not null,   -- (clean - dirty) / clean * 100
  annual_kwh       double precision not null,   -- manager input: field output per year
  kwh_lost         double precision not null,   -- loss_percent * annual_kwh
  price_per_kwh    numeric(10, 5)   not null,   -- $/kWh from the price API
  price_source     text             not null,
  dollars_lost     numeric(14, 2)   not null,   -- kwh_lost * price_per_kwh
  cleaning_cost    numeric(14, 2)   not null,   -- manager input: $ to clean the field once

  decision         text not null
                   check (decision in ('CLEAN', 'DO_NOT_CLEAN', 'INSUFFICIENT_LIGHT')),
  notified         boolean not null default false
);

create index cleaning_reports_created_at_idx on public.cleaning_reports (created_at desc);

-- Anyone may read reports (they are non-sensitive panel readings shown on the public dashboard).
-- Nobody may write directly: inserts only go through submit_report(), which checks the device token.
alter table public.cleaning_reports enable row level security;

create policy "dashboard can read reports"
  on public.cleaning_reports
  for select
  to anon, authenticated
  using (true);

-- 2) Device tokens (private schema = not reachable through the REST API) -----
create schema if not exists private;
revoke all on schema private from public, anon, authenticated;

create table private.device_tokens (
  token_hash  text primary key,          -- sha256 hex of the token stored on the ESP32
  device_id   text not null,
  created_at  timestamptz not null default now()
);

-- 3) Insert function used by the Vercel API ---------------------------------
create or replace function public.submit_report(p_token text, p_report jsonb)
returns public.cleaning_reports
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_device text;
  v_row    public.cleaning_reports;
begin
  select t.device_id
    into v_device
    from private.device_tokens t
   where t.token_hash = encode(sha256(convert_to(coalesce(p_token, ''), 'UTF8')), 'hex');

  if v_device is null then
    raise exception 'invalid device token' using errcode = '28000';
  end if;

  insert into public.cleaning_reports (
    device_id, clean_power_w, dirty_power_w, clean_energy_wh, dirty_energy_wh,
    period_seconds, sample_count, loss_percent, annual_kwh, kwh_lost,
    price_per_kwh, price_source, dollars_lost, cleaning_cost, decision, notified
  ) values (
    v_device,
    (p_report->>'clean_power_w')::double precision,
    (p_report->>'dirty_power_w')::double precision,
    (p_report->>'clean_energy_wh')::double precision,
    (p_report->>'dirty_energy_wh')::double precision,
    (p_report->>'period_seconds')::integer,
    (p_report->>'sample_count')::integer,
    (p_report->>'loss_percent')::double precision,
    (p_report->>'annual_kwh')::double precision,
    (p_report->>'kwh_lost')::double precision,
    (p_report->>'price_per_kwh')::numeric,
    left(coalesce(p_report->>'price_source', 'unknown'), 200),
    (p_report->>'dollars_lost')::numeric,
    (p_report->>'cleaning_cost')::numeric,
    p_report->>'decision',
    coalesce((p_report->>'notified')::boolean, false)
  )
  returning * into v_row;

  return v_row;
end;
$$;

revoke execute on function public.submit_report(text, jsonb) from public;
grant execute on function public.submit_report(text, jsonb) to anon, authenticated;
