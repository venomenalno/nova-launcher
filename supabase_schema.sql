-- ===========================================================================
-- NOVA Launcher — friends schema for Supabase
-- Run this entire file once in: Supabase Dashboard -> SQL Editor -> New query.
--
-- Security model:
--   * Tables are private: RLS is enabled and no table policies exist.
--   * The desktop app never talks to the tables directly.  It calls the RPC
--     functions below with its own UUID and a long random local secret.
--   * Secrets are stored only as SHA-256 hashes in nova_profiles.
--   * anon key is safe to publish; it can execute only these RPCs.
-- ===========================================================================

create extension if not exists pgcrypto;

-- Drop function definitions when re-running this file.  The tables and user
-- data are kept (create table if not exists).
drop function if exists public.nova_sync(uuid, text, text, text, text, text, text, integer, text);
drop function if exists public.nova_find_user(uuid, text, text);
drop function if exists public.nova_send_request(uuid, text, uuid);
drop function if exists public.nova_respond_request(uuid, text, uuid, boolean);
drop function if exists public.nova_remove_friend(uuid, text, uuid);
drop function if exists public.nova_offline(uuid, text);
drop function if exists public.nova_authenticate(uuid, text);

-- ---------------------------------------------------------------- tables ---
create table if not exists public.nova_profiles (
    id             uuid primary key,
    friend_code    text not null unique
                   check (friend_code ~ '^[A-Z0-9]{6,12}$'),
    nickname       text not null
                   check (nickname ~ '^[A-Za-z0-9_]{3,16}$'),
    secret_hash    text not null,
    status         text not null default 'online'
                   check (status in ('online', 'playing', 'hosting', 'offline')),
    game_version   text not null default '',
    server_address text not null default '',
    server_port    integer check (server_port is null or server_port between 1 and 65535),
    server_version text not null default '',
    last_seen      timestamptz not null default now(),
    created_at     timestamptz not null default now()
);

create unique index if not exists nova_profiles_nickname_unique
    on public.nova_profiles (lower(nickname));

create table if not exists public.nova_friend_requests (
    id         uuid primary key default gen_random_uuid(),
    from_id    uuid not null references public.nova_profiles(id) on delete cascade,
    to_id      uuid not null references public.nova_profiles(id) on delete cascade,
    created_at timestamptz not null default now(),
    constraint nova_requests_not_self check (from_id <> to_id),
    constraint nova_requests_unique unique (from_id, to_id)
);

create index if not exists nova_requests_to_idx
    on public.nova_friend_requests (to_id);

create table if not exists public.nova_friends (
    user_id    uuid not null references public.nova_profiles(id) on delete cascade,
    friend_id  uuid not null references public.nova_profiles(id) on delete cascade,
    created_at timestamptz not null default now(),
    primary key (user_id, friend_id),
    constraint nova_friends_not_self check (user_id <> friend_id)
);

create index if not exists nova_friends_friend_idx
    on public.nova_friends (friend_id);

-- ---------------------------------------------------------- access rules ---
alter table public.nova_profiles        enable row level security;
alter table public.nova_friend_requests enable row level security;
alter table public.nova_friends         enable row level security;

revoke all on public.nova_profiles        from anon, authenticated;
revoke all on public.nova_friend_requests from anon, authenticated;
revoke all on public.nova_friends         from anon, authenticated;
grant usage on schema public to anon, authenticated;

-- ------------------------------------------------------------- helper ------
create or replace function public.nova_authenticate(p_id uuid, p_secret text)
returns boolean
language sql
stable
security definer
set search_path = public, pg_temp
as $$
    select exists (
        select 1
        from public.nova_profiles p
        where p.id = p_id
          and p.secret_hash = encode(digest(coalesce(p_secret, ''), 'sha256'), 'hex')
    );
$$;

revoke all on function public.nova_authenticate(uuid, text) from public;
grant execute on function public.nova_authenticate(uuid, text) to anon, authenticated;

-- -------------------------------------------------- sync / presence --------
create or replace function public.nova_sync(
    p_id uuid,
    p_secret text,
    p_friend_code text,
    p_nickname text,
    p_status text,
    p_game_version text default '',
    p_server_address text default '',
    p_server_port integer default null,
    p_server_version text default ''
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_hash text := encode(digest(coalesce(p_secret, ''), 'sha256'), 'hex');
    v_nick text := btrim(coalesce(p_nickname, ''));
    v_code text := upper(regexp_replace(coalesce(p_friend_code, ''), '[^A-Za-z0-9]', '', 'g'));
    v_status text := lower(coalesce(p_status, 'online'));
    v_address text;
    v_port integer;
    v_sver text;
    v_friends jsonb;
    v_requests jsonb;
begin
    if p_id is null then
        return jsonb_build_object('ok', false, 'error', 'unauthorized');
    end if;

    if v_nick !~ '^[A-Za-z0-9_]{3,16}$' then
        return jsonb_build_object('ok', false, 'error', 'invalid_nickname');
    end if;

    if v_status not in ('online', 'playing', 'hosting', 'offline') then
        v_status := 'online';
    end if;

    if v_status = 'hosting' then
        v_address := btrim(coalesce(p_server_address, ''));
        v_port := p_server_port;
        v_sver := btrim(coalesce(p_server_version, ''));
        if v_port is null or v_port < 1 or v_port > 65535 then
            v_port := null;
        end if;
    else
        v_address := '';
        v_port := null;
        v_sver := '';
    end if;

    if exists (select 1 from public.nova_profiles where id = p_id) then
        if not exists (
            select 1 from public.nova_profiles
            where id = p_id and secret_hash = v_hash
        ) then
            return jsonb_build_object('ok', false, 'error', 'bad_secret');
        end if;

        if exists (
            select 1 from public.nova_profiles
            where lower(nickname) = lower(v_nick) and id <> p_id
        ) then
            return jsonb_build_object('ok', false, 'error', 'nickname_taken');
        end if;

        if v_code = '' then
            select friend_code into v_code from public.nova_profiles where id = p_id;
        end if;

        if exists (
            select 1 from public.nova_profiles
            where friend_code = v_code and id <> p_id
        ) then
            return jsonb_build_object('ok', false, 'error', 'code_taken');
        end if;

        update public.nova_profiles
        set nickname       = v_nick,
            friend_code    = v_code,
            status         = v_status,
            game_version   = btrim(coalesce(p_game_version, '')),
            server_address = v_address,
            server_port    = v_port,
            server_version = v_sver,
            last_seen      = now()
        where id = p_id;
    else
        if v_code !~ '^[A-Z0-9]{6,12}$' then
            return jsonb_build_object('ok', false, 'error', 'code_taken');
        end if;

        if exists (select 1 from public.nova_profiles where lower(nickname) = lower(v_nick)) then
            return jsonb_build_object('ok', false, 'error', 'nickname_taken');
        end if;

        if exists (select 1 from public.nova_profiles where friend_code = v_code) then
            return jsonb_build_object('ok', false, 'error', 'code_taken');
        end if;

        begin
            insert into public.nova_profiles (
                id, friend_code, nickname, secret_hash, status,
                game_version, server_address, server_port, server_version, last_seen
            ) values (
                p_id, v_code, v_nick, v_hash, v_status,
                btrim(coalesce(p_game_version, '')), v_address, v_port, v_sver, now()
            );
        exception when unique_violation then
            return jsonb_build_object('ok', false, 'error', 'code_taken');
        end;
    end if;

    select coalesce(jsonb_agg(item order by (item->>'status' = 'offline'), lower(item->>'nickname')), '[]'::jsonb)
    into v_friends
    from (
        select jsonb_build_object(
            'id', p.id,
            'nickname', p.nickname,
            'friend_code', p.friend_code,
            'status', case
                when p.last_seen < now() - interval '45 seconds' then 'offline'
                else p.status
            end,
            'last_seen', p.last_seen,
            'game_version', p.game_version,
            'server_address', p.server_address,
            'server_port', p.server_port,
            'server_version', p.server_version
        ) as item
        from (
            -- Friendship must read the same on both sides. Older builds that
            -- accepted a request with a one-way insert left rows in a single
            -- direction, so a friend list built only from user_id lost them.
            select f.friend_id as friend_id
            from public.nova_friends f
            where f.user_id = p_id
            union
            select f.user_id as friend_id
            from public.nova_friends f
            where f.friend_id = p_id
        ) fr
        join public.nova_profiles p on p.id = fr.friend_id
        where fr.friend_id <> p_id
    ) s;

    select coalesce(jsonb_agg(item order by created_at), '[]'::jsonb)
    into v_requests
    from (
        select r.created_at, jsonb_build_object(
            'id', p.id,
            'nickname', p.nickname,
            'friend_code', p.friend_code,
            'created_at', r.created_at
        ) as item
        from public.nova_friend_requests r
        join public.nova_profiles p on p.id = r.from_id
        where r.to_id = p_id
    ) q;

    return jsonb_build_object(
        'ok', true,
        'profile', jsonb_build_object(
            'id', p_id,
            'nickname', v_nick,
            'friend_code', v_code
        ),
        'friends', v_friends,
        'requests', v_requests
    );
end;
$$;

revoke all on function public.nova_sync(uuid, text, text, text, text, text, text, integer, text) from public;
grant execute on function public.nova_sync(uuid, text, text, text, text, text, text, integer, text)
    to anon, authenticated;

-- ---------------------------------------------------------- user search ----
create or replace function public.nova_find_user(
    p_id uuid,
    p_secret text,
    p_query text
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_query text := btrim(coalesce(p_query, ''));
    v_code text := upper(regexp_replace(coalesce(p_query, ''), '[^A-Za-z0-9]', '', 'g'));
begin
    if not public.nova_authenticate(p_id, p_secret) then
        return jsonb_build_object('ok', false, 'error', 'unauthorized');
    end if;

    if char_length(v_query) < 3 then
        return jsonb_build_object('ok', false, 'error', 'not_found');
    end if;

    return jsonb_build_object(
        'ok', true,
        'users', coalesce((
            select jsonb_agg(item order by lower(item->>'nickname'))
            from (
                select jsonb_build_object(
                    'id', prof.id,
                    'nickname', prof.nickname,
                    'friend_code', prof.friend_code,
                    'status', case
                        when prof.last_seen < now() - interval '45 seconds' then 'offline'
                        else prof.status
                    end,
                    'is_friend', exists (
                        select 1 from public.nova_friends f
                        where f.user_id = p_id and f.friend_id = prof.id
                    ),
                    'request_sent', exists (
                        select 1 from public.nova_friend_requests r
                        where r.from_id = p_id and r.to_id = prof.id
                    ),
                    'request_incoming', exists (
                        select 1 from public.nova_friend_requests r
                        where r.from_id = prof.id and r.to_id = p_id
                    )
                ) as item
                from public.nova_profiles prof
                where prof.id <> p_id
                  and (
                      prof.friend_code = v_code
                      or strpos(lower(prof.nickname), lower(v_query)) > 0
                  )
                order by lower(prof.nickname)
                limit 10
            ) found
        ), '[]'::jsonb)
    );
end;
$$;

revoke all on function public.nova_find_user(uuid, text, text) from public;
grant execute on function public.nova_find_user(uuid, text, text) to anon, authenticated;

-- -------------------------------------------------------- friend requests --
create or replace function public.nova_send_request(
    p_id uuid,
    p_secret text,
    p_target uuid
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_outgoing integer;
begin
    if not public.nova_authenticate(p_id, p_secret) then
        return jsonb_build_object('ok', false, 'error', 'unauthorized');
    end if;

    if p_target is null or not exists (select 1 from public.nova_profiles where id = p_target) then
        return jsonb_build_object('ok', false, 'error', 'not_found');
    end if;

    if p_target = p_id then
        return jsonb_build_object('ok', false, 'error', 'self_request');
    end if;

    if exists (
        select 1 from public.nova_friends
        where user_id = p_id and friend_id = p_target
    ) then
        return jsonb_build_object('ok', false, 'error', 'already_friends');
    end if;

    -- Reciprocal pending request: accept it immediately.
    if exists (
        select 1 from public.nova_friend_requests
        where from_id = p_target and to_id = p_id
    ) then
        insert into public.nova_friends (user_id, friend_id)
        values (p_id, p_target), (p_target, p_id)
        on conflict do nothing;

        delete from public.nova_friend_requests
        where (from_id = p_id and to_id = p_target)
           or (from_id = p_target and to_id = p_id);

        return jsonb_build_object('ok', true, 'accepted', true);
    end if;

    if exists (
        select 1 from public.nova_friend_requests
        where from_id = p_id and to_id = p_target
    ) then
        return jsonb_build_object('ok', false, 'error', 'request_exists');
    end if;

    select count(*) into v_outgoing
    from public.nova_friend_requests
    where from_id = p_id;

    if v_outgoing >= 30 then
        return jsonb_build_object('ok', false, 'error', 'rate_limited');
    end if;

    begin
        insert into public.nova_friend_requests (from_id, to_id)
        values (p_id, p_target);
    exception when unique_violation then
        return jsonb_build_object('ok', false, 'error', 'request_exists');
    end;

    return jsonb_build_object('ok', true);
end;
$$;

revoke all on function public.nova_send_request(uuid, text, uuid) from public;
grant execute on function public.nova_send_request(uuid, text, uuid) to anon, authenticated;

create or replace function public.nova_respond_request(
    p_id uuid,
    p_secret text,
    p_requester uuid,
    p_accept boolean
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
begin
    if not public.nova_authenticate(p_id, p_secret) then
        return jsonb_build_object('ok', false, 'error', 'unauthorized');
    end if;

    if not exists (
        select 1 from public.nova_friend_requests
        where from_id = p_requester and to_id = p_id
    ) then
        return jsonb_build_object('ok', false, 'error', 'request_not_found');
    end if;

    if coalesce(p_accept, false) then
        insert into public.nova_friends (user_id, friend_id)
        values (p_id, p_requester), (p_requester, p_id)
        on conflict do nothing;

        delete from public.nova_friend_requests
        where (from_id = p_requester and to_id = p_id)
           or (from_id = p_id and to_id = p_requester);
    else
        delete from public.nova_friend_requests
        where from_id = p_requester and to_id = p_id;
    end if;

    return jsonb_build_object('ok', true, 'accepted', coalesce(p_accept, false));
end;
$$;

revoke all on function public.nova_respond_request(uuid, text, uuid, boolean) from public;
grant execute on function public.nova_respond_request(uuid, text, uuid, boolean) to anon, authenticated;

create or replace function public.nova_remove_friend(
    p_id uuid,
    p_secret text,
    p_friend uuid
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
begin
    if not public.nova_authenticate(p_id, p_secret) then
        return jsonb_build_object('ok', false, 'error', 'unauthorized');
    end if;

    if not exists (
        select 1 from public.nova_friends
        where user_id = p_id and friend_id = p_friend
    ) then
        return jsonb_build_object('ok', false, 'error', 'friend_not_found');
    end if;

    delete from public.nova_friends
    where (user_id = p_id and friend_id = p_friend)
       or (user_id = p_friend and friend_id = p_id);

    delete from public.nova_friend_requests
    where (from_id = p_id and to_id = p_friend)
       or (from_id = p_friend and to_id = p_id);

    return jsonb_build_object('ok', true);
end;
$$;

revoke all on function public.nova_remove_friend(uuid, text, uuid) from public;
grant execute on function public.nova_remove_friend(uuid, text, uuid) to anon, authenticated;

-- ----------------------------------------------------------- go offline ----
create or replace function public.nova_offline(p_id uuid, p_secret text)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
begin
    if not public.nova_authenticate(p_id, p_secret) then
        return jsonb_build_object('ok', false, 'error', 'unauthorized');
    end if;

    update public.nova_profiles
    set status = 'offline',
        last_seen = now() - interval '2 minutes',
        server_address = '',
        server_port = null,
        server_version = ''
    where id = p_id;

    return jsonb_build_object('ok', true);
end;
$$;

revoke all on function public.nova_offline(uuid, text) from public;
grant execute on function public.nova_offline(uuid, text) to anon, authenticated;
