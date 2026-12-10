-- ===========================================================================
-- NOVA Launcher — skins schema for Supabase
-- Run this entire file once in: Supabase Dashboard -> SQL Editor -> New query.
-- Requires supabase_schema.sql (nova_profiles / nova_friends / nova_authenticate).
--
-- Security model matches the friends schema:
--   * nova_skins is private (RLS enabled, no table policies).
--   * The desktop app calls only the RPC functions below with its UUID + secret.
--   * Skin PNGs are stored as base64 text together with the arm model.
-- ===========================================================================

create extension if not exists pgcrypto;

drop function if exists public.nova_set_skin(uuid, text, text, text, text);
drop function if exists public.nova_get_skins(uuid, text);

create table if not exists public.nova_skins (
    user_id     uuid primary key references public.nova_profiles(id) on delete cascade,
    nickname    text not null check (nickname ~ '^[A-Za-z0-9_]{3,16}$'),
    model       text not null default 'classic' check (model in ('classic', 'slim')),
    skin_base64 text not null,
    updated_at  timestamptz not null default now()
);

create index if not exists nova_skins_nickname_idx
    on public.nova_skins (lower(nickname));

alter table public.nova_skins enable row level security;
revoke all on public.nova_skins from anon, authenticated;

-- ------------------------------------------------------------- set skin ----
create or replace function public.nova_set_skin(
    p_id uuid,
    p_secret text,
    p_nickname text,
    p_model text,
    p_skin_base64 text
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_nick text := btrim(coalesce(p_nickname, ''));
    v_model text := lower(coalesce(p_model, 'classic'));
    v_skin text := coalesce(p_skin_base64, '');
begin
    if not public.nova_authenticate(p_id, p_secret) then
        return jsonb_build_object('ok', false, 'error', 'unauthorized');
    end if;
    if v_nick !~ '^[A-Za-z0-9_]{3,16}$' then
        return jsonb_build_object('ok', false, 'error', 'invalid_nickname');
    end if;
    if v_model not in ('classic', 'slim') then
        v_model := 'classic';
    end if;
    if length(v_skin) < 64 or length(v_skin) > 400000 then
        return jsonb_build_object('ok', false, 'error', 'invalid_skin');
    end if;

    insert into public.nova_skins (user_id, nickname, model, skin_base64, updated_at)
    values (p_id, v_nick, v_model, v_skin, now())
    on conflict (user_id) do update
        set nickname = excluded.nickname,
            model = excluded.model,
            skin_base64 = excluded.skin_base64,
            updated_at = now();

    return jsonb_build_object('ok', true, 'model', v_model);
end;
$$;

revoke all on function public.nova_set_skin(uuid, text, text, text, text) from public;
grant execute on function public.nova_set_skin(uuid, text, text, text, text) to anon, authenticated;

-- ------------------------------------------------------------- get skins ---
-- Returns the caller's skin plus the skins of all accepted friends.
create or replace function public.nova_get_skins(p_id uuid, p_secret text)
returns jsonb
language plpgsql
stable
security definer
set search_path = public, pg_temp
as $$
declare
    v_result jsonb;
begin
    if not public.nova_authenticate(p_id, p_secret) then
        return jsonb_build_object('ok', false, 'error', 'unauthorized');
    end if;

    select coalesce(jsonb_agg(jsonb_build_object(
        'user_id', s.user_id,
        'nickname', s.nickname,
        'model', s.model,
        'skin_base64', s.skin_base64,
        'updated_at', s.updated_at
    )), '[]'::jsonb)
    into v_result
    from public.nova_skins s
    where s.user_id = p_id
       or s.user_id in (
            select f.friend_id from public.nova_friends f where f.user_id = p_id
       );

    return jsonb_build_object('ok', true, 'skins', v_result);
end;
$$;

revoke all on function public.nova_get_skins(uuid, text) from public;
grant execute on function public.nova_get_skins(uuid, text) to anon, authenticated;
