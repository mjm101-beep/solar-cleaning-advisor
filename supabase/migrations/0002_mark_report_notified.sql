-- Lets the API flag a report as "manager was notified" (only with a valid device token).
create or replace function public.mark_report_notified(p_token text, p_id bigint)
returns void
language plpgsql
security definer
set search_path = ''
as $$
begin
  if not exists (
    select 1 from private.device_tokens t
     where t.token_hash = encode(sha256(convert_to(coalesce(p_token, ''), 'UTF8')), 'hex')
  ) then
    raise exception 'invalid device token' using errcode = '28000';
  end if;

  update public.cleaning_reports set notified = true where id = p_id;
end;
$$;

revoke execute on function public.mark_report_notified(text, bigint) from public;
grant execute on function public.mark_report_notified(text, bigint) to anon, authenticated;
