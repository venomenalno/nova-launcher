-- ===========================================================================
-- NOVA Launcher — chat schema for Supabase
-- Run this entire file once in: Supabase Dashboard -> SQL Editor -> New query.
-- Requires supabase_schema.sql (nova_profiles / nova_friends / nova_authenticate).
--
-- Security model matches the friends/skins schemas:
--   * nova_messages is private (RLS enabled, no table policies).
--   * The desktop app calls only the RPC functions below with its UUID + secret.
--   * Conversations: 'general' (company chat) or 'dm:<a>:<b>' (direct, the two
--     member uuids sorted) — 'dm:<peer_uuid>' written by older builds still works.
-- ===========================================================================

create extension if not exists pgcrypto;

drop function if exists public.nova_send_message(uuid, text, text, text);
drop function if exists public.nova_accept_friend(uuid, text, uuid);
drop function if exists public.nova_get_messages(uuid, text, text, int, timestamptz);
drop function if exists public.nova_poll_messages(uuid, text, timestamptz, int);

create table if not exists public.nova_messages (
    id               uuid primary key default gen_random_uuid(),
    conversation     text not null,
    sender_id        uuid not null references public.nova_profiles(id) on delete cascade,
    sender_nickname  text not null check (sender_nickname ~ '^[A-Za-z0-9_]{3,16}$'),
    body             text not null check (char_length(body) between 1 and 1000),
    created_at       timestamptz not null default now()
);

create index if not exists nova_messages_conversation_idx
    on public.nova_messages (conversation, created_at desc);

create index if not exists nova_messages_sender_idx
    on public.nova_messages (sender_id);

alter table public.nova_messages enable row level security;
revoke all on public.nova_messages from anon, authenticated;

-- One-time repair: requests accepted by older launchers could leave a
-- friendship row in a single direction, so one side never saw the friend.
insert into public.nova_friends (user_id, friend_id)
select f.friend_id, f.user_id
from public.nova_friends f
on conflict do nothing;

-- Older launchers call nova_accept_friend; keep it as an alias of the
-- canonical two-way accept so both clients write symmetric friendships.
create or replace function public.nova_accept_friend(
    p_id uuid,
    p_secret text,
    p_requester uuid
)
returns jsonb
language sql
security definer
set search_path = public, pg_temp
as $$
    select public.nova_respond_request(p_id, p_secret, p_requester, true);
$$;

revoke all on function public.nova_accept_friend(uuid, text, uuid) from public;
grant execute on function public.nova_accept_friend(uuid, text, uuid) to anon, authenticated;

-- Resolve the peer of a direct conversation from either key shape:
-- the canonical 'dm:<smaller_uuid>:<larger_uuid>' and the legacy 'dm:<peer>'.
create or replace function public.nova_dm_peer(
    p_id uuid,
    p_conversation text
)
returns uuid
language plpgsql
stable
security definer
set search_path = public, pg_temp
as $$
declare
    v_parts text[];
begin
    if p_conversation is null or p_conversation not like 'dm:%' then
        return null;
    end if;
    v_parts := string_to_array(substr(p_conversation, 4), ':');
    if array_length(v_parts, 1) = 1 then
        begin
            return v_parts[1]::uuid;
        exception when others then
            return null;
        end;
    end if;
    if array_length(v_parts, 1) = 2 then
        begin
            if v_parts[1] = p_id::text then
                return v_parts[2]::uuid;
            end if;
            return v_parts[1]::uuid;
        exception when others then
            return null;
        end;
    end if;
    return null;
end;
$$;

-- Every conversation key a pair of players may have written under, so a thread
-- started by an older launcher stays readable after the canonical switch.
create or replace function public.nova_conv_keys(
    p_id uuid,
    p_conversation text
)
returns setof text
language sql
stable
security definer
set search_path = public, pg_temp
as $$
    with peer as (
        select public.nova_dm_peer(p_id, p_conversation) as uuid_peer
    )
    select p_conversation
    union
    select 'dm:' || peer.uuid_peer::text
    from peer
    where peer.uuid_peer is not null
    union
    select 'dm:' || least(p_id::text, peer.uuid_peer::text)
         || ':' || greatest(p_id::text, peer.uuid_peer::text)
    from peer
    where peer.uuid_peer is not null;
$$;

-- Shared permission helper: the caller must be authenticated and, for a
-- direct conversation, must be in an accepted friendship with the peer.
create or replace function public.nova_chat_allowed(
    p_id uuid,
    p_secret text,
    p_conversation text
)
returns boolean
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_peer uuid;
begin
    if not public.nova_authenticate(p_id, p_secret) then
        return false;
    end if;
    if p_conversation = 'general' then
        return true;
    end if;
    v_peer := public.nova_dm_peer(p_id, p_conversation);
    if v_peer is null then
        return false;
    end if;
    return exists (
        select 1
        from public.nova_friends f
        where (f.user_id = p_id and f.friend_id = v_peer)
           or (f.user_id = v_peer and f.friend_id = p_id)
    );
end;
$$;

-- ---------------------------------------------------------------- send ------
create or replace function public.nova_send_message(
    p_id uuid,
    p_secret text,
    p_conversation text,
    p_body text
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_body text := btrim(coalesce(p_body, ''));
    v_conv text := coalesce(p_conversation, '');
    v_peer uuid;
    v_nick text;
    v_msg_id uuid;
    v_created timestamptz;
begin
    if not public.nova_authenticate(p_id, p_secret) then
        return jsonb_build_object('ok', false, 'error', 'unauthorized');
    end if;
    if not public.nova_chat_allowed(p_id, p_secret, v_conv) then
        return jsonb_build_object('ok', false, 'error', 'forbidden');
    end if;
    if length(v_body) < 1 or length(v_body) > 1000 then
        return jsonb_build_object('ok', false, 'error', 'invalid_body');
    end if;

    -- Store the canonical pair key whatever shape the client used, so both
    -- sides of the thread read one row set.
    v_peer := public.nova_dm_peer(p_id, v_conv);
    if v_peer is not null then
        v_conv := 'dm:' || least(p_id::text, v_peer::text)
                       || ':' || greatest(p_id::text, v_peer::text);
    end if;

    select nickname into v_nick from public.nova_profiles where id = p_id;

    insert into public.nova_messages (conversation, sender_id, sender_nickname, body)
    values (v_conv, p_id, v_nick, v_body)
    returning id, created_at into v_msg_id, v_created;

    return jsonb_build_object(
        'ok', true,
        'message', jsonb_build_object(
            'id', v_msg_id,
            'conversation', v_conv,
            'sender_id', p_id,
            'sender_nickname', v_nick,
            'body', v_body,
            'created_at', v_created
        )
    );
end;
$$;

-- ------------------------------------------------------------- history ------
create or replace function public.nova_get_messages(
    p_id uuid,
    p_secret text,
    p_conversation text,
    p_limit int default 80,
    p_before timestamptz default null
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
begin
    if not public.nova_chat_allowed(p_id, p_secret, coalesce(p_conversation, '')) then
        return jsonb_build_object('ok', false, 'error', 'forbidden');
    end if;

    return jsonb_build_object(
        'ok', true,
        'messages', coalesce((
            select jsonb_agg(jsonb_build_object(
                'id', m.id,
                'conversation', m.conversation,
                'sender_id', m.sender_id,
                'sender_nickname', m.sender_nickname,
                'body', m.body,
                'created_at', m.created_at
            ) order by m.created_at desc)
            from (
                select *
                from public.nova_messages m
                where m.conversation in (
                          select conv_key
                          from public.nova_conv_keys(p_id, coalesce(p_conversation, '')) as ck(conv_key)
                      )
                  and (p_before is null or m.created_at < p_before)
                order by m.created_at desc
                limit greatest(1, least(200, coalesce(p_limit, 80)))
            ) m
        ), '[]'::jsonb)
    );
end;
$$;

-- ------------------------------------------------- account protection -------
-- Optional cloud binding: Google / e-mail (Supabase Auth) and a one-time
-- recovery key.  Existing profiles keep their id, nickname, friend_code,
-- friendships, chats and skins — only these new columns are touched.

alter table public.nova_profiles
    add column if not exists auth_user_id uuid;
alter table public.nova_profiles
    add column if not exists auth_email text not null default '';
alter table public.nova_profiles
    add column if not exists recovery_key_hash text;

-- Appearance travels with the account so a fresh PC restores the same skin
-- and interface theme right after "Войти в аккаунт".
alter table public.nova_profiles
    add column if not exists skin_id text not null default '';
alter table public.nova_profiles
    add column if not exists skin_name text not null default '';
alter table public.nova_profiles
    add column if not exists skin_model text not null default 'classic';
alter table public.nova_profiles
    add column if not exists skin_base64 text not null default '';
alter table public.nova_profiles
    add column if not exists theme text not null default 'dark';
alter table public.nova_profiles
    add column if not exists custom_theme jsonb not null default '{}'::jsonb;
-- A custom avatar is a compact 128x128 image sent as a data URL.  The column is
-- created before nova_profile_json() is defined: that function reads every
-- column of the record parameter, and an unknown attribute makes PostgreSQL
-- report a missing FROM-clause entry instead of a missing column.
alter table public.nova_profiles
    add column if not exists avatar_url text not null default '';

create unique index if not exists nova_profiles_auth_user_idx
    on public.nova_profiles (auth_user_id)
    where auth_user_id is not null;

create index if not exists nova_profiles_recovery_idx
    on public.nova_profiles (recovery_key_hash)
    where recovery_key_hash is not null;

-- One canonical profile payload for every auth RPC.
create or replace function public.nova_profile_json(p public.nova_profiles)
returns jsonb
language sql
stable
set search_path = public, pg_temp
as $$
    select jsonb_build_object(
        'id', p.id,
        'nickname', p.nickname,
        'friend_code', p.friend_code,
        'auth_user_id', p.auth_user_id,
        'auth_email', p.auth_email,
        'has_recovery', (p.recovery_key_hash is not null),
        'skin_id', p.skin_id,
        'skin_name', p.skin_name,
        'skin_model', p.skin_model,
        'skin_base64', p.skin_base64,
        'theme', p.theme,
        'custom_theme', p.custom_theme,
        'avatar_url', p.avatar_url
    );
$$;

revoke all on function public.nova_profile_json(public.nova_profiles) from public;

-- Skin + theme are saved here on every change, so another PC can restore
-- them together with the nickname.
create or replace function public.nova_save_appearance(
    p_id uuid,
    p_secret text,
    p_skin_id text default '',
    p_skin_name text default '',
    p_skin_model text default 'classic',
    p_skin_base64 text default '',
    p_theme text default 'dark',
    p_custom_theme jsonb default '{}'::jsonb
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_skin_id text := left(btrim(coalesce(p_skin_id, '')), 120);
    v_skin_name text := left(btrim(coalesce(p_skin_name, '')), 48);
    v_model text := lower(coalesce(p_skin_model, 'classic'));
    v_skin text := coalesce(p_skin_base64, '');
    v_theme text := lower(coalesce(p_theme, 'dark'));
    v_colors jsonb := case
        when jsonb_typeof(coalesce(p_custom_theme, '{}'::jsonb)) = 'object'
            then coalesce(p_custom_theme, '{}'::jsonb)
        else '{}'::jsonb
    end;
begin
    if not public.nova_authenticate(p_id, p_secret) then
        return jsonb_build_object('ok', false, 'error', 'unauthorized');
    end if;
    if v_model not in ('classic', 'slim') then
        v_model := 'classic';
    end if;
    if v_theme not in ('dark', 'light', 'custom') then
        v_theme := 'dark';
    end if;
    if length(v_skin) > 400000 then
        return jsonb_build_object('ok', false, 'error', 'invalid_skin');
    end if;

    update public.nova_profiles
    set skin_id = v_skin_id,
        skin_name = v_skin_name,
        skin_model = v_model,
        skin_base64 = v_skin,
        theme = v_theme,
        custom_theme = v_colors,
        last_seen = now()
    where id = p_id;

    return jsonb_build_object('ok', true);
end;
$$;

revoke all on function public.nova_save_appearance(uuid, text, text, text, text, text, text, jsonb) from public;
grant execute on function public.nova_save_appearance(uuid, text, text, text, text, text, text, jsonb) to anon, authenticated;

-- ------------------------------------------------- own profile picture -----
-- Stored on the profile (column added above) and travels back inside every
-- friend object of nova_sync, so the list and the chat show it without another
-- request.
create or replace function public.nova_set_avatar(
    p_id uuid,
    p_secret text,
    p_avatar_url text default ''
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_hash text := encode(digest(coalesce(p_secret, ''), 'sha256'), 'hex');
    v_avatar text := btrim(coalesce(p_avatar_url, ''));
begin
    if p_id is null then
        return jsonb_build_object('ok', false, 'error', 'unauthorized');
    end if;

    -- Only a small inline image may be stored: an arbitrary string here would
    -- let one client poison every friend's interface with a huge payload.
    if v_avatar <> '' and (v_avatar !~ '^data:image/(png|jpeg|webp);base64,' or length(v_avatar) > 200000) then
        return jsonb_build_object('ok', false, 'error', 'invalid_avatar');
    end if;

    if not exists (
        select 1 from public.nova_profiles
        where id = p_id and secret_hash = v_hash
    ) then
        return jsonb_build_object('ok', false, 'error', 'bad_secret');
    end if;

    update public.nova_profiles
    set avatar_url = v_avatar,
        last_seen = now()
    where id = p_id;

    return jsonb_build_object('ok', true, 'avatar_url', v_avatar);
end;
$$;

revoke all on function public.nova_set_avatar(uuid, text, text) from public;
grant execute on function public.nova_set_avatar(uuid, text, text) to anon, authenticated;

-- Same nine arguments as supabase_schema.sql created, so older launchers keep
-- working; the friend snapshot additionally carries the avatar.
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
            'server_version', p.server_version,
            'avatar_url', p.avatar_url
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

-- Which profile (if any) is linked to the caller's Supabase Auth user?
create or replace function public.nova_auth_profile()
returns jsonb
language plpgsql
stable
security definer
set search_path = public, pg_temp
as $$
declare
    v_uid uuid := auth.uid();
    v_profile public.nova_profiles%rowtype;
begin
    if v_uid is null then
        return jsonb_build_object('ok', false, 'error', 'unauthorized');
    end if;
    select * into v_profile
    from public.nova_profiles
    where auth_user_id = v_uid;
    if v_profile.id is null then
        return jsonb_build_object('ok', true, 'profile', null);
    end if;
    return jsonb_build_object('ok', true, 'profile', public.nova_profile_json(v_profile));
end;
$$;

revoke all on function public.nova_auth_profile() from public;
grant execute on function public.nova_auth_profile() to anon, authenticated;

-- "Добавить аккаунт → через Google / E-mail": create a brand-new profile
-- already linked to the verified Auth user.  Fails instead of overwriting
-- when the Google/e-mail is already linked elsewhere.
create or replace function public.nova_create_auth_profile(
    p_id uuid,
    p_friend_code text,
    p_nickname text,
    p_new_secret text,
    p_email text default ''
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_uid uuid := auth.uid();
    v_hash text := encode(digest(coalesce(p_new_secret, ''), 'sha256'), 'hex');
    v_nick text := btrim(coalesce(p_nickname, ''));
    v_code text := upper(regexp_replace(coalesce(p_friend_code, ''), '[^A-Za-z0-9]', '', 'g'));
    v_email text := lower(btrim(coalesce(p_email, '')));
    v_profile public.nova_profiles%rowtype;
begin
    if v_uid is null then
        return jsonb_build_object('ok', false, 'error', 'unauthorized');
    end if;
    if p_id is null then
        return jsonb_build_object('ok', false, 'error', 'bad_id');
    end if;
    if length(coalesce(p_new_secret, '')) < 20 then
        return jsonb_build_object('ok', false, 'error', 'bad_secret');
    end if;
    if v_nick !~ '^[A-Za-z0-9_]{3,16}$' then
        return jsonb_build_object('ok', false, 'error', 'invalid_nickname');
    end if;
    if v_code !~ '^[A-Z0-9]{6,12}$' then
        return jsonb_build_object('ok', false, 'error', 'code_taken');
    end if;
    if exists (
        select 1 from public.nova_profiles where auth_user_id = v_uid
    ) then
        return jsonb_build_object('ok', false, 'error', 'auth_taken');
    end if;
    if exists (
        select 1 from public.nova_profiles where lower(nickname) = lower(v_nick)
    ) then
        return jsonb_build_object('ok', false, 'error', 'nickname_taken');
    end if;
    if exists (
        select 1 from public.nova_profiles where friend_code = v_code
    ) then
        return jsonb_build_object('ok', false, 'error', 'code_taken');
    end if;
    if exists (
        select 1 from public.nova_profiles where id = p_id
    ) then
        return jsonb_build_object('ok', false, 'error', 'id_taken');
    end if;

    begin
        insert into public.nova_profiles (
            id, friend_code, nickname, secret_hash, status,
            auth_user_id, auth_email, last_seen
        ) values (
            p_id, v_code, v_nick, v_hash, 'online',
            v_uid, v_email, now()
        )
        returning * into v_profile;
    exception when unique_violation then
        return jsonb_build_object('ok', false, 'error', 'code_taken');
    end;

    return jsonb_build_object(
        'ok', true,
        'profile', public.nova_profile_json(v_profile)
    );
end;
$$;

revoke all on function public.nova_create_auth_profile(uuid, text, text, text, text) from public;
grant execute on function public.nova_create_auth_profile(uuid, text, text, text, text) to anon, authenticated;

-- Bind a verified Supabase Auth user to the current player row (secret auth).
create or replace function public.nova_link_auth_user(
    p_id uuid,
    p_secret text,
    p_auth_user_id uuid,
    p_email text default ''
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_email text := lower(btrim(coalesce(p_email, '')));
    v_profile public.nova_profiles%rowtype;
begin
    if not public.nova_authenticate(p_id, p_secret) then
        return jsonb_build_object('ok', false, 'error', 'unauthorized');
    end if;
    if p_auth_user_id is null then
        return jsonb_build_object('ok', false, 'error', 'bad_auth');
    end if;
    if exists (
        select 1 from public.nova_profiles
        where auth_user_id = p_auth_user_id and id <> p_id
    ) then
        return jsonb_build_object('ok', false, 'error', 'auth_taken');
    end if;

    begin
        update public.nova_profiles
        set auth_user_id = p_auth_user_id,
            auth_email = v_email,
            last_seen = now()
        where id = p_id
        returning * into v_profile;
    exception when unique_violation then
        return jsonb_build_object('ok', false, 'error', 'auth_taken');
    end;

    if v_profile.id is null then
        return jsonb_build_object('ok', false, 'error', 'not_found');
    end if;

    return jsonb_build_object(
        'ok', true,
        'profile', public.nova_profile_json(v_profile)
    );
end;
$$;

revoke all on function public.nova_link_auth_user(uuid, text, uuid, text) from public;
grant execute on function public.nova_link_auth_user(uuid, text, uuid, text) to anon, authenticated;

-- Restore on a new PC: the caller proves identity with the Supabase Auth JWT
-- (auth.uid()), receives the old profile and rotates its local secret.
create or replace function public.nova_restore_profile_by_auth(
    p_new_secret text,
    p_email text default ''
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_uid uuid := auth.uid();
    v_secret text := coalesce(p_new_secret, '');
    v_profile public.nova_profiles%rowtype;
begin
    if v_uid is null then
        return jsonb_build_object('ok', false, 'error', 'unauthorized');
    end if;
    if length(v_secret) < 20 then
        return jsonb_build_object('ok', false, 'error', 'bad_secret');
    end if;

    update public.nova_profiles
    set secret_hash = encode(digest(v_secret, 'sha256'), 'hex'),
        auth_email = coalesce(nullif(lower(btrim(coalesce(p_email, ''))), ''), auth_email),
        last_seen = now()
    where auth_user_id = v_uid
    returning * into v_profile;

    if v_profile.id is null then
        return jsonb_build_object('ok', false, 'error', 'not_found');
    end if;

    return jsonb_build_object(
        'ok', true,
        'profile', public.nova_profile_json(v_profile)
    );
end;
$$;

revoke all on function public.nova_restore_profile_by_auth(text, text) from public;
grant execute on function public.nova_restore_profile_by_auth(text, text) to anon, authenticated;

-- Store only the SHA-256 hash of NOVA-KEY-....  The key itself stays with the
-- player (printed once in the launcher).
create or replace function public.nova_set_recovery_key(
    p_id uuid,
    p_secret text,
    p_key text
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_key text := upper(regexp_replace(coalesce(p_key, ''), '[^A-Za-z0-9]', '', 'g'));
begin
    if not public.nova_authenticate(p_id, p_secret) then
        return jsonb_build_object('ok', false, 'error', 'unauthorized');
    end if;
    if length(v_key) < 20 or left(v_key, 7) <> 'NOVAKEY' then
        return jsonb_build_object('ok', false, 'error', 'bad_key');
    end if;

    update public.nova_profiles
    set recovery_key_hash = encode(digest(v_key, 'sha256'), 'hex'),
        last_seen = now()
    where id = p_id;

    return jsonb_build_object('ok', true);
end;
$$;

revoke all on function public.nova_set_recovery_key(uuid, text, text) from public;
grant execute on function public.nova_set_recovery_key(uuid, text, text) to anon, authenticated;

-- One-click restore by recovery key.  The key is single-use: it is cleared
-- after a successful restore and the local secret is rotated.
create or replace function public.nova_restore_by_key(
    p_key text,
    p_new_secret text
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_key text := upper(regexp_replace(coalesce(p_key, ''), '[^A-Za-z0-9]', '', 'g'));
    v_secret text := coalesce(p_new_secret, '');
    v_profile public.nova_profiles%rowtype;
begin
    if length(v_secret) < 20 then
        return jsonb_build_object('ok', false, 'error', 'bad_secret');
    end if;

    update public.nova_profiles
    set secret_hash = encode(digest(v_secret, 'sha256'), 'hex'),
        recovery_key_hash = null,
        last_seen = now()
    where recovery_key_hash = encode(digest(v_key, 'sha256'), 'hex')
    returning * into v_profile;

    if v_profile.id is null then
        return jsonb_build_object('ok', false, 'error', 'bad_key');
    end if;

    return jsonb_build_object(
        'ok', true,
        'profile', public.nova_profile_json(v_profile)
    );
end;
$$;

revoke all on function public.nova_restore_by_key(text, text) from public;
grant execute on function public.nova_restore_by_key(text, text) to anon, authenticated;

-- ------------------------------------------------------ account deletion ----
-- Full removal of a NOVA account.  Everything that hangs off the profile goes
-- with it, so the nickname (and the friend code) is free for another player the
-- moment the call returns.  The caller proves ownership either with the local
-- profile secret or, when that secret was rotated on another PC, with the
-- linked Supabase Auth user (Google / e-mail JWT).
drop function if exists public.nova_delete_profile(uuid, text);

create or replace function public.nova_delete_profile(
    p_profile_id uuid,
    p_profile_secret text default ''
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_uid uuid := auth.uid();
    v_profile public.nova_profiles%rowtype;
begin
    if p_profile_id is null then
        return jsonb_build_object('ok', false, 'error', 'not_found');
    end if;

    select * into v_profile from public.nova_profiles where id = p_profile_id;

    if v_profile.id is null then
        -- Already gone: report success so a launcher that removed its local
        -- copy first never sticks on a permanent "delete failed" error.
        return jsonb_build_object('ok', true, 'deleted', false, 'nickname', '');
    end if;

    if not public.nova_authenticate(p_profile_id, coalesce(p_profile_secret, ''))
       and (v_uid is null or v_uid <> v_profile.auth_user_id) then
        return jsonb_build_object('ok', false, 'error', 'unauthorized');
    end if;

    -- Friendships, requests and skins fall away through the "on delete cascade"
    -- keys; chats also need the conversation text, because the rows written by
    -- the peer point at the surviving sender.
    delete from public.nova_messages m
    where m.sender_id = p_profile_id
       or (
            m.conversation like 'dm:%'
            and p_profile_id::text = any (string_to_array(substr(m.conversation, 4), ':'))
       );

    delete from public.nova_friend_requests r
    where r.from_id = p_profile_id or r.to_id = p_profile_id;

    delete from public.nova_friends f
    where f.user_id = p_profile_id or f.friend_id = p_profile_id;

    -- Older installs may never have run supabase_skins.sql.
    begin
        delete from public.nova_skins s
        where s.user_id = p_profile_id;
    exception when undefined_table then
        null;
    end;

    delete from public.nova_profiles p
    where p.id = p_profile_id;

    return jsonb_build_object(
        'ok', true,
        'deleted', true,
        'nickname', v_profile.nickname,
        'friend_code', v_profile.friend_code
    );
end;
$$;

revoke all on function public.nova_delete_profile(uuid, text) from public;
grant execute on function public.nova_delete_profile(uuid, text) to anon, authenticated;

-- ------------------------------------------------------ live polling --------
-- One call per poll tick: returns every message in every conversation the
-- caller may see that appeared after p_since (used for live updates and for
-- unread badges without opening each dialog).
create or replace function public.nova_poll_messages(
    p_id uuid,
    p_secret text,
    p_since timestamptz default null,
    p_limit int default 200
)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
    v_rows jsonb;
begin
    if not public.nova_authenticate(p_id, p_secret) then
        return jsonb_build_object('ok', false, 'error', 'unauthorized');
    end if;

    with friends as (
        select case when f.user_id = p_id then f.friend_id else f.user_id end as friend_id
        from public.nova_friends f
        where f.user_id = p_id or f.friend_id = p_id
    ), allowed as (
        select 'general'::text as conversation
        union
        select 'dm:' || friend_id::text from friends
        union
        -- rows the peer wrote under the old scheme, keyed with my own uuid
        select 'dm:' || p_id::text from friends
        union
        select 'dm:' || least(p_id::text, friend_id::text)
             || ':' || greatest(p_id::text, friend_id::text) from friends
    )
    select coalesce(jsonb_agg(jsonb_build_object(
        'id', m.id,
        'conversation', m.conversation,
        'sender_id', m.sender_id,
        'sender_nickname', m.sender_nickname,
        'body', m.body,
        'created_at', m.created_at
    ) order by m.created_at asc), '[]'::jsonb)
    into v_rows
    from (
        select m.*
        from public.nova_messages m
        join allowed a on a.conversation = m.conversation
        where (p_since is null or m.created_at > p_since)
        order by m.created_at asc
        limit greatest(1, least(500, coalesce(p_limit, 200)))
    ) m;

    return jsonb_build_object('ok', true, 'messages', v_rows, 'server_time', now());
end;
$$;
