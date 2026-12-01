-- Additive release step. Does not change existing table policies or purchase data.
-- Expose only the signed-in account's subscription status, never credentials.
begin;
set local lock_timeout = '5s';
create schema rs_member_private;
revoke all on schema rs_member_private from public, anon, authenticated;
grant usage on schema rs_member_private to authenticated;
create function rs_member_private.my_subscription()
returns jsonb
language plpgsql stable security definer set search_path = ''
as $$
declare
  verified_email text;
  matches integer;
  valid_tier text;
  valid_expiry timestamptz;
begin
  select lower(btrim(u.email)) into verified_email
    from auth.users u
    join auth.sessions s on s.user_id = u.id
    where u.id = auth.uid()
      and s.id::text = auth.jwt()->>'session_id'
      and u.email_confirmed_at is not null
      and u.deleted_at is null
      and (u.banned_until is null or u.banned_until <= now())
      and u.is_anonymous is false
      and (s.not_after is null or s.not_after > now())
      and lower(btrim(u.email)) = lower(btrim(auth.jwt()->>'email'));
  if verified_email is null or verified_email = '' then
    return jsonb_build_object('verified',false,'active',false,'tier','free','expires_at',null);
  end if;
  select count(*), min(l.tier), max(l.expires_at)
    into matches, valid_tier, valid_expiry
    from public.pro_licenses l
    where lower(btrim(l.email)) = verified_email;
  if matches <> 1 then
    return jsonb_build_object('verified',true,'active',false,'tier','free','expires_at',null);
  end if;
  if exists(select 1 from public.pro_licenses l
      where lower(btrim(l.email)) = verified_email and l.is_active is true
      and (l.expires_at is null or l.expires_at > now()))
      and coalesce(valid_tier,'starter') in ('starter','premium','professional') then
    return jsonb_build_object('verified',true,'active',true,'tier',coalesce(valid_tier,'starter'),'expires_at',valid_expiry);
  end if;
  return jsonb_build_object('verified',true,'active',false,'tier','free','expires_at',null);
end;
$$;
revoke all on function rs_member_private.my_subscription() from public, anon, authenticated;
grant execute on function rs_member_private.my_subscription() to authenticated;
create function public.rs_my_subscription()
returns jsonb
language sql stable security invoker set search_path = ''
as $$ select rs_member_private.my_subscription() $$;
revoke all on function public.rs_my_subscription() from public, anon, authenticated;
grant execute on function public.rs_my_subscription() to authenticated;
commit;
