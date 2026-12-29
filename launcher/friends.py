from __future__ import annotations

import http.server
import json
import logging
import re
import secrets
import threading
import urllib.parse
import uuid
import webbrowser
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import requests

from .config import Config, validate_nickname


logger = logging.getLogger("nova.friends")

STATUS_LABELS = {
    "online": "В сети",
    "playing": "В игре",
    "hosting": "Создал сервер",
    "offline": "Не в сети",
}

FRIEND_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
STATUS_VALUES = tuple(STATUS_LABELS)


def describe_supabase_failure(exc: Exception, url: str) -> str:
    """Name the real reason a Supabase call failed: a deleted / paused project
    resolves to nothing, which is a very different problem from a dropped
    connection."""
    text = str(exc)
    host = url.split("//")[-1].split("/")[0] if url else "supabase.co"
    if any(marker in text for marker in ("NameResolutionError", "getaddrinfo", "Name or service not known", "nodename nor servname", "Temporary failure in name resolution")):
        return (
            f"Проект Supabase «{host}» не найден: домен не резолвится. "
            "Скорее всего, проект удалён или приостановлен — создайте его заново в Supabase и вставьте новый URL и anon key."
        )
    if "SSLError" in text or "CERTIFICATE_VERIFY_FAILED" in text:
        return f"Supabase «{host}»: ошибка TLS-сертификата. Проверьте системное время и прокси."
    if "ReadTimeout" in text or "timed out" in text:
        return f"Supabase «{host}» не ответил за 12 секунд. Повторим попытку автоматически."
    return f"Нет связи с Supabase «{host}». Проверьте интернет, VPN или прокси."


class FriendsError(Exception):
    """An error message ready to be displayed in the Friends page."""


def pretty_friend_code(code: str) -> str:
    raw = re.sub(r"[^A-Z0-9]", "", (code or "").upper())
    if len(raw) > 4:
        return f"{raw[:4]}-{raw[4:]}"
    return raw or "—"


@dataclass
class Friend:
    id: str
    nickname: str
    status: str = "offline"
    friend_code: str = ""
    last_seen: str = ""
    game_version: str = ""
    server_address: str = ""
    server_port: int = 0
    server_version: str = ""
    avatar_url: str = ""

    @classmethod
    def from_payload(cls, data: dict[str, Any]) -> "Friend":
        port = 0
        try:
            port = int(data.get("server_port") or 0)
        except (TypeError, ValueError):
            port = 0
        status = str(data.get("status") or "offline")
        if status not in STATUS_LABELS:
            status = "offline"
        avatar = str(data.get("avatar_url") or "").strip()
        if not avatar.startswith("data:image/") or len(avatar) > 200_000:
            avatar = ""
        return cls(
            id=str(data.get("id") or ""),
            nickname=str(data.get("nickname") or "Player"),
            status=status,
            friend_code=str(data.get("friend_code") or ""),
            last_seen=str(data.get("last_seen") or ""),
            game_version=str(data.get("game_version") or ""),
            server_address=str(data.get("server_address") or ""),
            server_port=max(0, min(65535, port)),
            server_version=str(data.get("server_version") or ""),
            avatar_url=avatar,
        )

    @property
    def status_label(self) -> str:
        return STATUS_LABELS.get(self.status, "Не в сети")

    @property
    def is_online(self) -> bool:
        return self.status in ("online", "playing", "hosting")

    @property
    def can_join(self) -> bool:
        return bool(
            self.status == "hosting"
            and self.server_address
            and self.server_port > 0
        )

    @property
    def join_version(self) -> str:
        return self.server_version or self.game_version


@dataclass
class FriendRequest:
    id: str
    nickname: str
    friend_code: str = ""
    created_at: str = ""

    @classmethod
    def from_payload(cls, data: dict[str, Any]) -> "FriendRequest":
        return cls(
            id=str(data.get("id") or ""),
            nickname=str(data.get("nickname") or "Player"),
            friend_code=str(data.get("friend_code") or ""),
            created_at=str(data.get("created_at") or ""),
        )


@dataclass
class UserSearchResult:
    id: str
    nickname: str
    friend_code: str = ""
    status: str = "offline"
    is_friend: bool = False
    request_sent: bool = False
    request_incoming: bool = False

    @classmethod
    def from_payload(cls, data: dict[str, Any]) -> "UserSearchResult":
        status = str(data.get("status") or "offline")
        if status not in STATUS_LABELS:
            status = "offline"
        return cls(
            id=str(data.get("id") or ""),
            nickname=str(data.get("nickname") or "Player"),
            friend_code=str(data.get("friend_code") or ""),
            status=status,
            is_friend=bool(data.get("is_friend")),
            request_sent=bool(data.get("request_sent")),
            request_incoming=bool(data.get("request_incoming")),
        )


@dataclass
class FriendsSnapshot:
    friends: list[Friend] = field(default_factory=list)
    requests: list[FriendRequest] = field(default_factory=list)
    nickname: str = ""
    friend_code: str = ""
    fetched_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def pending_count(self) -> int:
        return len(self.requests)


class FriendsService:
    """Thin Supabase REST client for NOVA friends.

    The anon key is safe to ship in the desktop app.  Every mutating call is a
    PostgreSQL SECURITY DEFINER RPC, authenticated by the per-user random
    secret; direct table access is blocked by RLS (see supabase_schema.sql).
    """

    RPC_TIMEOUT = (6, 12)
    USER_AGENT = "NovaLauncher/1.2.2 (Windows; friends sync)"
    # A single hiccup must not flash the red "no connection" banner.
    NET_WARN_AFTER = 4

    def __init__(self, config: Config):
        self.config = config
        self.net_failures = 0
        self.net_failure = False
        self._ensure_identity(save=True)

    # -------------------------------------------------------------- identity
    def _ensure_identity(self, save: bool = False) -> None:
        identity = self.config.friend_identity
        changed = False
        if not identity.get("id"):
            identity["id"] = str(uuid.uuid4())
            changed = True
        if not identity.get("secret"):
            identity["secret"] = secrets.token_urlsafe(36)
            changed = True
        if not identity.get("code"):
            identity["code"] = self._new_friend_code()
            changed = True
        if changed:
            self.config.friend_identity = identity
            if save:
                try:
                    self.config.save()
                except OSError:
                    logger.exception("Не удалось сохранить профиль друзей")

    @staticmethod
    def _new_friend_code() -> str:
        return "".join(secrets.choice(FRIEND_CODE_ALPHABET) for _ in range(8))

    def rotate_friend_code(self) -> str:
        identity = self.config.friend_identity
        identity["code"] = self._new_friend_code()
        self.config.friend_identity = identity
        self.config.save()
        return identity["code"]

    def create_profile(self, nickname: str) -> dict[str, Any]:
        """Create a fresh passwordless NOVA profile and make it active.

        The current local identity stays untouched until the server accepts
        the new nickname, so a failed attempt never loses the old profile.
        """
        valid, message = validate_nickname(nickname)
        if not valid:
            raise FriendsError(message)
        if not self.configured:
            raise FriendsError("Сначала подключите Supabase во вкладке «Друзья».")
        nickname = nickname.strip()
        identity = {
            "id": str(uuid.uuid4()),
            "secret": secrets.token_urlsafe(36),
            "code": self._new_friend_code(),
            "auth_user_id": "",
            "auth_email": "",
            "recovery_saved": False,
        }
        payload: dict[str, Any] = {
            "p_id": identity["id"],
            "p_secret": identity["secret"],
            "p_friend_code": identity["code"],
            "p_nickname": nickname,
            "p_status": "online",
            "p_game_version": "",
            "p_server_address": "",
            "p_server_port": None,
            "p_server_version": "",
        }
        last_error: FriendsError | None = None
        for _ in range(5):
            try:
                self._rpc("nova_sync", payload)
                last_error = None
                break
            except FriendsError as exc:
                last_error = exc
                if "Код друга уже занят" not in str(exc):
                    raise
                identity["code"] = self._new_friend_code()
                payload["p_friend_code"] = identity["code"]
        if last_error is not None:
            raise FriendsError("Не удалось создать аккаунт. Попробуйте другое имя ещё раз.")

        self.config.friend_identity = identity
        self.config.remember_account(nickname, identity)
        self.config.nickname = nickname
        self.config.add_nickname(nickname)
        self.config.save()
        logger.info("Создан новый аккаунт: %s", nickname)
        return {
            "mode": "created",
            "nickname": nickname,
            "code": identity["code"],
            "profile_id": identity["id"],
            "email": "",
        }

    def delete_profile(self, nickname: str = "", identity: dict[str, Any] | None = None) -> bool:
        """Erase a NOVA cloud profile so its nickname is free again.

        Everything the account owns in the cloud (friendships, requests, chats,
        skins) is removed by the same RPC.  A profile that was never uploaded
        simply disappears locally.
        """
        identity = identity or self.config.friend_identity
        profile_id = str(identity.get("id") or "").strip()
        name = (nickname or self.config.nickname or "").strip()
        if not profile_id:
            self.config.forget_account(name)
            self.config.save()
            return False
        secret = str(identity.get("secret") or "")
        self._rpc("nova_delete_profile", {"p_profile_id": profile_id, "p_profile_secret": secret})
        if profile_id == str(self.config.friend_identity.get("id") or "").strip():
            self.config.friend_identity = {}
        self.config.forget_account(name)
        self.config.save()
        logger.info("Облачный профиль %s удалён, ник «%s» освобождён", profile_id, name)
        return True

    @property
    def identity(self) -> dict[str, str]:
        self._ensure_identity(save=False)
        return self.config.friend_identity

    @property
    def friend_code(self) -> str:
        return self.identity.get("code", "")

    @property
    def configured(self) -> bool:
        return bool(self.config.supabase_url and self.config.supabase_anon_key)

    def set_credentials(self, url: str, anon_key: str) -> None:
        url = (url or "").strip().rstrip("/")
        anon_key = (anon_key or "").strip()
        if not re.match(r"^https?://", url, re.IGNORECASE):
            raise FriendsError("Адрес Supabase должен начинаться с https://")
        if not anon_key:
            raise FriendsError("Вставьте anon key из настроек Supabase.")
        self.config.supabase_url = url
        self.config.supabase_anon_key = anon_key
        self.config.save()

    # ------------------------------------------------------------------- REST
    def _rpc(self, function: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not self.configured:
            raise FriendsError("Сначала подключите Supabase во вкладке «Друзья».")
        url = f"{self.config.supabase_url}/rest/v1/rpc/{function}"
        headers = {
            "apikey": self.config.supabase_anon_key,
            "Authorization": f"Bearer {self.config.supabase_anon_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": self.USER_AGENT,
        }
        try:
            response = requests.post(
                url,
                json=payload,
                headers=headers,
                timeout=self.RPC_TIMEOUT,
            )
        except requests.RequestException as exc:
            self.net_failures += 1
            self.net_failure = True
            logger.warning("Supabase недоступен (%s): %s", self.net_failures, exc)
            raise FriendsError(describe_supabase_failure(exc, self.config.supabase_url)) from exc

        if response.status_code >= 400:
            self.net_failures = 0
            self.net_failure = False
            message = ""
            try:
                data = response.json()
                message = str(data.get("message") or data.get("hint") or data.get("details") or "")
            except ValueError:
                message = response.text.strip()[:300]
            logger.warning("Supabase RPC %s: HTTP %s %s", function, response.status_code, message)
            if response.status_code in (401, 403):
                raise FriendsError(
                    "Supabase отклонил anon key. Проверьте ключ и SQL-схему (доступ к RPC)."
                )
            if response.status_code == 404:
                raise FriendsError(
                    "На сервере нет функций NOVA. Выполните supabase_schema.sql и supabase_chat.sql в SQL Editor."
                )
            raise FriendsError(
                "Ошибка Supabase"
                + (f": {message}" if message else f" (HTTP {response.status_code}).")
            )

        self.net_failures = 0
        self.net_failure = False
        try:
            data = response.json()
        except ValueError as exc:
            raise FriendsError("Supabase вернул некорректный ответ. Проверьте адрес проекта.") from exc
        if not isinstance(data, dict):
            raise FriendsError("Supabase вернул неожиданный ответ. Обновите SQL-схему.")
        if data.get("ok") is False:
            error_code = str(data.get("error") or "")
            failure = FriendsError(self._error_text(error_code))
            failure.code = error_code
            raise failure
        return data

    @staticmethod
    def _error_text(code: str) -> str:
        messages = {
            "unauthorized": "Профиль не подтверждён. Перезапустите лаунчер или проверьте config.json.",
            "bad_secret": "Секрет профиля не совпадает. Возможно, config.json скопирован с другого ПК.",
            "nickname_taken": "Этот никнейм уже занят в сети друзей. Выберите другой на Главной "
                              "или войдите в этот аккаунт через «Войти в аккаунт».",
            "invalid_nickname": "Никнейм не подходит: 3–16 латинских букв, цифр или _.",
            "code_taken": "Код друга уже занят. Лаунчер попробует сгенерировать новый.",
            "not_found": "Пользователь не найден.",
            "request_exists": "Заявка уже отправлена.",
            "already_friends": "Вы уже друзья.",
            "self_request": "Нельзя добавить себя в друзья.",
            "request_not_found": "Заявка больше не существует.",
            "friend_not_found": "Этот пользователь уже не в списке друзей.",
            "rate_limited": "Слишком много запросов. Подождите несколько секунд.",
            "auth_taken": "Этот Google / E-mail уже привязан к другому аккаунту. Используйте «Войти в аккаунт».",
            "bad_key": "Резервный ключ не подошёл. Проверьте NOVA-KEY-… и попробуйте снова.",
            "id_taken": "Не удалось создать профиль: идентификатор занят. Повторите попытку.",
        }
        return messages.get(code, f"Ошибка друзей: {code or 'unknown'}.")

    # --------------------------------------------------------------- helpers
    def _identity_payload(self) -> dict[str, str]:
        identity = self.identity
        return {"p_id": identity["id"], "p_secret": identity["secret"]}

    def _sync_payload(
        self,
        nickname: str,
        status: str,
        game_version: str,
        server_address: str,
        server_port: int | None,
        server_version: str,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            **self._identity_payload(),
            "p_friend_code": self.friend_code,
            "p_nickname": nickname,
            "p_status": status if status in STATUS_VALUES else "online",
            "p_game_version": game_version or "",
            "p_server_address": server_address or "",
            "p_server_port": int(server_port) if server_port else None,
            "p_server_version": server_version or "",
        }
        return payload

    # ------------------------------------------------------------------- API
    def sync(
        self,
        nickname: str,
        status: str = "online",
        game_version: str = "",
        server_address: str = "",
        server_port: int | None = None,
        server_version: str = "",
    ) -> FriendsSnapshot:
        valid, message = validate_nickname(nickname)
        if not valid:
            raise FriendsError(message)

        payload = self._sync_payload(
            nickname,
            status,
            game_version,
            server_address,
            server_port,
            server_version,
        )
        try:
            data = self._rpc("nova_sync", payload)
        except FriendsError as exc:
            if "Код друга уже занят" not in str(exc):
                raise
            self.rotate_friend_code()
            payload["p_friend_code"] = self.friend_code
            data = self._rpc("nova_sync", payload)

        friends = []
        seen_friends: set[str] = set()
        for item in data.get("friends") or []:
            if isinstance(item, dict):
                try:
                    friend = Friend.from_payload(item)
                except Exception:
                    logger.debug("Некорректная запись друга: %s", item)
                    continue
                if friend.id in seen_friends:
                    continue
                seen_friends.add(friend.id)
                friends.append(friend)
        requests_out = []
        for item in data.get("requests") or []:
            if isinstance(item, dict):
                try:
                    requests_out.append(FriendRequest.from_payload(item))
                except Exception:
                    logger.debug("Некорректная заявка: %s", item)
        friends.sort(key=lambda f: (not f.is_online, f.nickname.lower()))
        requests_out.sort(key=lambda r: r.created_at)

        profile = data.get("profile") if isinstance(data.get("profile"), dict) else {}
        return FriendsSnapshot(
            friends=friends,
            requests=requests_out,
            nickname=str(profile.get("nickname") or nickname),
            friend_code=str(profile.get("friend_code") or self.friend_code),
        )

    def set_avatar(self, avatar_url: str = "") -> str:
        """Publish (or clear) the picture friends see in the list and in chat."""
        avatar = str(avatar_url or "").strip()
        if avatar and (not avatar.startswith("data:image/") or len(avatar) > 200_000):
            raise FriendsError("Подойдёт изображение PNG, JPG или WEBP.")
        data = self._rpc(
            "nova_set_avatar",
            {**self._identity_payload(), "p_avatar_url": avatar},
        )
        return str(data.get("avatar_url") or avatar) if isinstance(data, dict) else avatar

    def search(self, query: str) -> list[UserSearchResult]:
        query = (query or "").strip()
        if len(query) < 3:
            raise FriendsError("Введите минимум 3 символа: ник или код друга.")
        data = self._rpc(
            "nova_find_user",
            {**self._identity_payload(), "p_query": query},
        )
        users = []
        for item in data.get("users") or []:
            if isinstance(item, dict):
                users.append(UserSearchResult.from_payload(item))
        return users

    def send_request(self, target_id: str) -> None:
        self._rpc(
            "nova_send_request",
            {**self._identity_payload(), "p_target": target_id},
        )

    def respond_request(self, requester_id: str, accept: bool) -> None:
        self._rpc(
            "nova_respond_request",
            {
                **self._identity_payload(),
                "p_requester": requester_id,
                "p_accept": bool(accept),
            },
        )

    def remove_friend(self, friend_id: str) -> None:
        self._rpc(
            "nova_remove_friend",
            {**self._identity_payload(), "p_friend": friend_id},
        )

    def set_offline(self) -> None:
        if not self.configured:
            return
        try:
            self._rpc("nova_offline", self._identity_payload())
        except Exception:
            logger.debug("Не удалось отметить себя offline", exc_info=True)


class AuthError(FriendsError):
    """A recoverable account-auth problem shown in the account dialog."""

    def __init__(self, message: str, code: str = "", nickname: str = ""):
        super().__init__(message)
        self.code = code
        self.nickname = nickname


_CALLBACK_HTML = """<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><title>NOVA Launcher</title>
<style>body{font:16px/1.5 Segoe UI,Arial,sans-serif;background:#0d1420;color:#e8f1ff;
display:flex;align-items:center;justify-content:center;height:100vh;margin:0}
.card{max-width:460px;padding:36px 40px;border-radius:18px;background:#162238;
box-shadow:0 18px 60px rgba(0,0,0,.45);text-align:center}h1{font-size:22px;margin:0 0 10px}
p{opacity:.75;margin:0}</style></head>
<body><div class="card"><h1 id="t">Вход через Google…</h1><p id="m">Завершаю привязку аккаунта.</p></div>
<script>
(function(){
  var params = new URLSearchParams(location.hash ? location.hash.slice(1) : location.search.slice(1));
  var payload = {
    access_token: params.get('access_token') || '',
    refresh_token: params.get('refresh_token') || '',
    error: params.get('error') || '',
    error_description: params.get('error_description') || '',
    state: params.get('state') || ''
  };
  fetch('/token', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(payload)})
    .then(function(){
      document.getElementById('t').textContent = payload.error ? 'Вход отменён' : 'Готово';
      document.getElementById('m').textContent = 'Можно закрыть эту вкладку и вернуться в NOVA Launcher.';
      setTimeout(function(){ try { window.close(); } catch (e) {} }, 900);
    })
    .catch(function(){
      document.getElementById('t').textContent = 'Не удалось завершить вход';
      document.getElementById('m').textContent = 'Вернитесь в NOVA Launcher и попробуйте снова.';
    });
})();
</script></body></html>"""


class SupabaseAuth:
    """Sign-in / restore helpers built on Supabase Auth + NOVA RPCs.

    Google uses the implicit flow: the system browser is sent to
    ``/auth/v1/authorize`` and Supabase redirects back to a one-shot local
    server, which hands the access token to the launcher.  E-mail uses
    Supabase's 6-digit OTP.  The recovery key is an offline-independent
    fallback: only its SHA-256 hash is stored in ``nova_profiles``.
    """

    KEY_PREFIX = "NOVA-KEY-"
    KEY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    CALLBACK_TIMEOUT = 180
    # Stable port so one Redirect URL in Supabase covers every sign-in:
    # http://127.0.0.1:43117/callback
    CALLBACK_PORT = 43117
    GOOGLE_SCOPE = "email profile"

    def __init__(self, friends: FriendsService):
        self.friends = friends
        self.config = friends.config

    # ------------------------------------------------------------------ http
    def _endpoint(self, path: str) -> str:
        return f"{self.config.supabase_url.rstrip('/')}{path}"

    def _headers(self, token: str = "") -> dict[str, str]:
        bearer = token or self.config.supabase_anon_key
        return {
            "apikey": self.config.supabase_anon_key,
            "Authorization": f"Bearer {bearer}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": FriendsService.USER_AGENT,
        }

    def _post(self, path: str, payload: dict[str, Any], token: str = "") -> dict[str, Any]:
        if not self.friends.configured:
            raise AuthError("Сначала подключите Supabase во вкладке «Друзья».")
        try:
            response = requests.post(
                self._endpoint(path),
                json=payload,
                headers=self._headers(token),
                timeout=(6, 12),
            )
        except requests.RequestException as exc:
            logger.warning("Supabase Auth недоступен: %s", exc)
            raise AuthError(describe_supabase_failure(exc, self.config.supabase_url)) from exc
        return self._parse(response, path)

    def _get(self, path: str, token: str) -> dict[str, Any]:
        try:
            response = requests.get(
                self._endpoint(path),
                headers=self._headers(token),
                timeout=(6, 12),
            )
        except requests.RequestException as exc:
            logger.warning("Supabase Auth недоступен: %s", exc)
            raise AuthError(describe_supabase_failure(exc, self.config.supabase_url)) from exc
        return self._parse(response, path)

    @staticmethod
    def _parse(response: requests.Response, path: str) -> dict[str, Any]:
        try:
            data = response.json()
        except ValueError:
            data = {}
        if response.status_code >= 400:
            message = ""
            if isinstance(data, dict):
                message = str(
                    data.get("error_description")
                    or data.get("msg")
                    or data.get("message")
                    or data.get("error")
                    or ""
                )
            logger.warning("Supabase Auth %s: HTTP %s %s", path, response.status_code, message)
            if response.status_code == 429:
                raise AuthError("Слишком много попыток. Подождите минуту и повторите.")
            raise AuthError(message or f"Supabase Auth вернул HTTP {response.status_code}.")
        return data if isinstance(data, dict) else {}

    def _rpc(self, function: str, payload: dict[str, Any], token: str = "") -> dict[str, Any]:
        return self._post(f"/rest/v1/rpc/{function}", payload, token)

    def _identity_payload(self) -> dict[str, str]:
        identity = self.friends.identity
        return {"p_id": identity["id"], "p_secret": identity["secret"]}

    # ----------------------------------------------------------------- google
    def _start_callback_server(self) -> tuple[Any, int, dict[str, Any], threading.Event]:
        holder: dict[str, Any] = {}
        done = threading.Event()
        state = secrets.token_urlsafe(16)
        holder["expected_state"] = state

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:  # noqa: D401 - quiet access log
                return

            def _send(self, body: str, status: int = 200) -> None:
                raw = body.encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                try:
                    self.wfile.write(raw)
                except OSError:
                    pass

            def do_GET(self) -> None:  # noqa: N802 - http.server API
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path != "/callback":
                    self._send("", 204)
                    return
                query = urllib.parse.parse_qs(parsed.query)
                if query.get("error"):
                    holder["error"] = (query.get("error") or [""])[0]
                    holder["error_description"] = (query.get("error_description") or [""])[0]
                    done.set()
                    self._send(_CALLBACK_HTML)
                    return
                self._send(_CALLBACK_HTML)

            def do_POST(self) -> None:  # noqa: N802 - http.server API
                if urllib.parse.urlparse(self.path).path != "/token":
                    self._send("", 204)
                    return
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                    body = self.rfile.read(length) if length else b"{}"
                    data = json.loads(body.decode("utf-8") or "{}")
                except (ValueError, OSError):
                    data = {}
                if isinstance(data, dict):
                    holder.update(data)
                    if not data.get("access_token") and not data.get("error"):
                        holder["error"] = "no_token"
                self._send(_CALLBACK_HTML)
                done.set()

        server = None
        for port in (self.CALLBACK_PORT, 0):
            try:
                server = http.server.HTTPServer(("127.0.0.1", port), Handler)
                break
            except OSError:
                continue
        if server is None:
            raise AuthError("Не удалось открыть локальный порт для входа. Закройте другой вход и повторите.")
        port = int(server.server_address[1])
        threading.Thread(target=server.serve_forever, name="nova-auth-callback", daemon=True).start()
        return server, port, holder, done

    def start_google(self) -> str:
        """Open Google in the system browser and return the access token."""
        if not self.friends.configured:
            raise AuthError("Сначала подключите Supabase во вкладке «Друзья».")
        server, port, holder, done = self._start_callback_server()
        state = str(holder.get("expected_state") or "")
        redirect = f"http://127.0.0.1:{port}/callback?state={urllib.parse.quote(state)}"
        url = (
            f"{self.config.supabase_url.rstrip('/')}/auth/v1/authorize"
            f"?provider=google&redirect_to={urllib.parse.quote(redirect, safe='')}"
            f"&scope={urllib.parse.quote(self.GOOGLE_SCOPE)}"
            "&prompt=select_account"
        )
        logger.info("Запуск Google OAuth, локальный callback порт %s", port)
        try:
            if not webbrowser.open(url, new=2):
                raise AuthError("Не удалось открыть браузер для входа через Google.")
            if not done.wait(self.CALLBACK_TIMEOUT):
                raise AuthError(
                    "Время ожидания входа через Google истекло. Проверьте, что в Supabase "
                    "→ Authentication → URL Configuration добавлен Redirect URL "
                    "http://127.0.0.1:43117/callback, и попробуйте снова."
                )
            if holder.get("error"):
                description = str(holder.get("error_description") or holder.get("error"))
                raise AuthError(f"Вход через Google отменён: {description}", code="oauth_cancelled")
            token = str(holder.get("access_token") or "")
            if not token:
                raise AuthError("Google не вернул токен входа. Попробуйте снова.")
            returned_state = str(holder.get("state") or "")
            if returned_state and state and returned_state != state:
                raise AuthError("Проверка безопасности входа не прошла. Повторите попытку.")
            return token
        finally:
            try:
                server.shutdown()
            except Exception:
                logger.debug("Callback-сервер не остановился", exc_info=True)
            try:
                server.server_close()
            except Exception:
                pass

    def user_from_token(self, token: str) -> dict[str, str]:
        data = self._get("/auth/v1/user", token)
        uid = str(data.get("id") or "").strip()
        if not uid:
            raise AuthError("Supabase не подтвердил вход. Попробуйте ещё раз.")
        return {"id": uid, "email": str(data.get("email") or "").strip()}

    # ------------------------------------------------------------------ email
    def send_email_code(self, email: str) -> None:
        email = (email or "").strip()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            raise AuthError("Введите корректный адрес e-mail.")
        try:
            self._post("/auth/v1/otp", {"email": email, "create_user": True})
        except AuthError as exc:
            raise AuthError(
                "Не удалось отправить код. Проверьте e-mail и настройки Supabase Auth."
                + (f" ({exc})" if str(exc) else "")
            ) from exc

    def verify_email_code(self, email: str, code: str) -> str:
        email = (email or "").strip()
        code = re.sub(r"\s+", "", code or "")
        if not re.fullmatch(r"\d{6,10}", code):
            raise AuthError("Код из письма состоит из 6 цифр.")
        data = self._post(
            "/auth/v1/verify",
            {"type": "email", "email": email, "token": code},
        )
        token = str(data.get("access_token") or "")
        if not token:
            raise AuthError("Supabase не принял код. Проверьте цифры и срок действия письма.")
        return token

    # ------------------------------------------------------- link / restore
    def _store_identity(
        self,
        profile_id: str,
        secret: str,
        code: str,
        auth_user_id: str,
        auth_email: str,
        recovery_saved: bool,
    ) -> None:
        identity = self.config.friend_identity
        nickname = str(self.config.nickname or "").strip()
        prev_id = str(identity.get("id") or "")
        # Before adopting a different profile, park the previous account's own
        # credentials under its nickname: switching back later must reuse them
        # instead of tripping over «никнейм уже занят».
        if nickname and prev_id and prev_id != profile_id:
            parked = dict(identity)
            parked["avatar"] = self.config.custom_avatar
            self.config.remember_account(nickname, parked)
        identity.update(
            {
                "id": profile_id,
                "secret": secret,
                "code": code,
                "auth_user_id": auth_user_id,
                "auth_email": auth_email,
                "recovery_saved": bool(recovery_saved),
            }
        )
        self.config.friend_identity = identity
        # Map nickname -> credentials only while the local nickname really
        # belongs to this profile; _adopt/create re-park under the new nickname.
        # Login/restore proved ownership, so it may refresh a stale mapping.
        if nickname and (not prev_id or prev_id == profile_id):
            self.config.remember_account(nickname, identity, force=True)
        self.config.save()

    # ------------------------------------------------- profile appearance
    def _apply_profile_prefs(self, profile: dict[str, Any], nickname: str) -> None:
        skin_id = str(profile.get("skin_id") or "").strip()[:120]
        if skin_id:
            self.config.applied_skin = {
                "id": skin_id,
                "name": str(profile.get("skin_name") or "")[:48],
                "nickname": (nickname or "")[:16],
                "model": "slim" if str(profile.get("skin_model") or "").lower() == "slim" else "classic",
            }
        theme = str(profile.get("theme") or "").strip().lower()
        if theme in ("dark", "light", "custom"):
            self.config.theme = theme
            colors = profile.get("custom_theme")
            if isinstance(colors, dict) and colors:
                self.config.custom_theme = {
                    key: value for key, value in colors.items() if isinstance(value, str)
                }

    @staticmethod
    def _profile_prefs_result(profile: dict[str, Any]) -> dict[str, Any]:
        colors = profile.get("custom_theme")
        return {
            "skin_id": str(profile.get("skin_id") or ""),
            "skin_name": str(profile.get("skin_name") or ""),
            "skin_model": str(profile.get("skin_model") or ""),
            "skin_base64": str(profile.get("skin_base64") or ""),
            "theme": str(profile.get("theme") or ""),
            "custom_theme": colors if isinstance(colors, dict) else {},
        }

    def save_appearance(
        self,
        applied: dict[str, Any],
        theme_name: str,
        colors: dict[str, str] | None,
        skin_base64: str = "",
    ) -> None:
        """Best-effort upload of the current skin/theme to nova_profiles."""
        if not self.friends.configured:
            return
        payload = {
            **self._identity_payload(),
            "p_skin_id": str(applied.get("id") or "")[:120],
            "p_skin_name": str(applied.get("name") or "")[:48],
            "p_skin_model": "slim" if str(applied.get("model") or "").lower() == "slim" else "classic",
            "p_skin_base64": skin_base64 if len(skin_base64) <= 400000 else "",
            "p_theme": theme_name if theme_name in ("dark", "light", "custom") else "dark",
            "p_custom_theme": colors if isinstance(colors, dict) else {},
        }
        self._rpc("nova_save_appearance", payload)

    def auth_profile(self, token: str) -> dict[str, Any] | None:
        """Profile linked to the verified Auth user, or None."""
        data = self._rpc("nova_auth_profile", {}, token=token)
        if data.get("ok") is False:
            raise AuthError(self._error_text(str(data.get("error") or "")))
        profile = data.get("profile")
        return profile if isinstance(profile, dict) else None

    @staticmethod
    def _taken_message(channel: str, nickname: str) -> str:
        label = "Google" if channel == "google" else "E-mail"
        target = f"аккаунту «{nickname}»" if nickname else "другому аккаунту"
        return (
            f"Этот {label} уже привязан к {target}. "
            "Используйте кнопку «Войти в аккаунт», чтобы войти в него."
        )

    def _local_result(self, user: dict[str, str], mode: str) -> dict[str, Any]:
        identity = self.config.friend_identity
        return {
            "mode": mode,
            "nickname": self.config.nickname,
            "code": identity.get("code", ""),
            "email": identity.get("auth_email") or user.get("email", ""),
            "profile_id": identity.get("id", ""),
        }

    def _adopt(
        self,
        profile: dict[str, Any],
        secret: str,
        auth_user_id: str,
        auth_email: str,
        mode: str = "restored",
    ) -> dict[str, Any]:
        profile_id = str(profile.get("id") or "").strip()
        if not profile_id:
            raise AuthError("Сервер не вернул профиль для восстановления.")
        nickname = str(profile.get("nickname") or "").strip()
        code = str(profile.get("friend_code") or "").strip()
        self._store_identity(
            profile_id,
            secret,
            code,
            auth_user_id,
            auth_email,
            bool(profile.get("has_recovery")),
        )
        if nickname and validate_nickname(nickname)[0]:
            self.config.nickname = nickname
            self.config.add_nickname(nickname)
            # Ownership proved through Supabase auth: refresh a stale mapping.
            self.config.remember_account(nickname, self.config.friend_identity, force=True)
        self._apply_profile_prefs(profile, self.config.nickname)
        self.config.save()
        logger.info("Профиль восстановлен: %s", nickname or profile_id)
        return {
            "mode": mode,
            "nickname": nickname or profile_id,
            "code": code,
            "email": auth_email,
            "profile_id": profile_id,
            **self._profile_prefs_result(profile),
        }

    def restore_by_auth(
        self,
        token: str,
        user: dict[str, str],
        channel: str = "google",
    ) -> dict[str, Any]:
        secret = secrets.token_urlsafe(36)
        data = self._rpc(
            "nova_restore_profile_by_auth",
            {"p_new_secret": secret, "p_email": user.get("email", "")},
            token=token,
        )
        if data.get("ok") is False:
            if str(data.get("error") or "") == "not_found":
                label = "Google" if channel == "google" else "E-mail"
                raise AuthError(
                    f"К этому {label} ещё не привязан аккаунт NOVA. "
                    "Создайте его кнопкой «Добавить аккаунт».",
                    code="not_found",
                )
            raise AuthError(self._error_text(str(data.get("error") or "")))
        profile = data.get("profile") if isinstance(data.get("profile"), dict) else {}
        return self._adopt(profile, secret, user["id"], user.get("email", ""))

    # -------------------------------------------------------- login / link
    def login_with_token(self, token: str, channel: str = "google") -> dict[str, Any]:
        """Sign in to an existing cloud account on this PC."""
        user = self.user_from_token(token)
        identity = self.config.friend_identity
        if identity.get("auth_user_id") == user["id"] and identity.get("id"):
            # This PC already owns the account: re-adopt through the JWT restore so
            # config.json always keeps a profile_secret the server just wrote. A
            # login on another machine rotates the cloud secret, and keeping the old
            # local one here is what produced the permanent «Секрет профиля не совпадает».
            try:
                result = self.restore_by_auth(token, user, channel)
                result["mode"] = "already"
                return result
            except AuthError:
                logger.info("Не удалось обновить секрет профиля, использую локальный", exc_info=True)
            result = self._local_result(user, "already")
            try:
                profile = self.auth_profile(token)
            except AuthError:
                profile = None
            if profile:
                nickname = str(profile.get("nickname") or self.config.nickname)
                if validate_nickname(nickname)[0]:
                    self.config.nickname = nickname
                    self.config.add_nickname(nickname)
                self._store_identity(
                    identity.get("id", ""),
                    identity.get("secret", ""),
                    str(profile.get("friend_code") or identity.get("code", "")),
                    user["id"],
                    user.get("email", ""),
                    bool(profile.get("has_recovery")),
                )
                self._apply_profile_prefs(profile, self.config.nickname)
                self.config.save()
                result.update(
                    nickname=self.config.nickname,
                    code=str(profile.get("friend_code") or identity.get("code", "")),
                    **self._profile_prefs_result(profile),
                )
            return result
        return self.restore_by_auth(token, user, channel)

    def link_with_token(self, token: str, channel: str = "google") -> dict[str, Any]:
        """Attach the verified Google/e-mail to the *current* profile."""
        user = self.user_from_token(token)
        identity = self.config.friend_identity
        if identity.get("auth_user_id") == user["id"]:
            if identity.get("id"):
                try:
                    result = self.restore_by_auth(token, user, channel)
                    result["mode"] = "already"
                    return result
                except AuthError:
                    logger.info("Повторная привязка: секрет не обновился", exc_info=True)
            return self._local_result(user, "already")
        # The current local profile must exist server-side before linking.
        try:
            self.friends.sync(self.config.nickname)
        except FriendsError as exc:
            if getattr(exc, "code", "") in ("bad_secret", "unauthorized"):
                label = "Google" if channel == "google" else "E-mail"
                raise AuthError(
                    "Секрет этого профиля уже обновлялся на другом ПК. Нажмите «Войти в аккаунт» "
                    f"и войдите через привязанный {label} — секрет обновится, после чего этот "
                    f"{label} можно будет привязать.",
                    code="bad_secret",
                ) from exc
            raise AuthError(f"Не удалось подготовить профиль: {exc}") from exc
        payload = {
            **self._identity_payload(),
            "p_auth_user_id": user["id"],
            "p_email": user.get("email", ""),
        }
        data = self._rpc("nova_link_auth_user", payload)
        if data.get("ok") is False:
            error = str(data.get("error") or "")
            if error == "auth_taken":
                try:
                    owner = self.auth_profile(token)
                except AuthError:
                    owner = None
                owner_nick = str((owner or {}).get("nickname") or "")
                raise AuthError(
                    self._taken_message(channel, owner_nick),
                    code="auth_taken",
                    nickname=owner_nick,
                )
            raise AuthError(self._error_text(error))
        profile = data.get("profile") if isinstance(data.get("profile"), dict) else {}
        profile_id = str(profile.get("id") or identity.get("id") or "").strip()
        self._store_identity(
            profile_id,
            identity.get("secret", ""),
            str(profile.get("friend_code") or identity.get("code", "")),
            user["id"],
            user.get("email", ""),
            bool(profile.get("has_recovery") or identity.get("recovery_saved")),
        )
        return {
            "mode": "linked",
            "nickname": str(profile.get("nickname") or self.config.nickname),
            "code": str(profile.get("friend_code") or identity.get("code", "")),
            "email": user.get("email", ""),
            "profile_id": profile_id,
        }

    def create_with_token(self, token: str, nickname: str, channel: str = "google") -> dict[str, Any]:
        """Create a brand-new account already linked to Google/e-mail."""
        valid, message = validate_nickname(nickname)
        if not valid:
            raise AuthError(message, code="invalid_nickname")
        nickname = nickname.strip()
        user = self.user_from_token(token)
        owner = self.auth_profile(token)
        if owner:
            owner_nick = str(owner.get("nickname") or "")
            raise AuthError(
                self._taken_message(channel, owner_nick),
                code="auth_taken",
                nickname=owner_nick,
            )

        identity = {
            "id": str(uuid.uuid4()),
            "secret": secrets.token_urlsafe(36),
            "code": self.friends._new_friend_code(),
        }
        profile: dict[str, Any] = {}
        for _ in range(5):
            payload = {
                "p_id": identity["id"],
                "p_friend_code": identity["code"],
                "p_nickname": nickname,
                "p_new_secret": identity["secret"],
                "p_email": user.get("email", ""),
            }
            data = self._rpc("nova_create_auth_profile", payload, token=token)
            if data.get("ok") is False:
                error = str(data.get("error") or "")
                if error == "code_taken":
                    identity["code"] = self.friends._new_friend_code()
                    continue
                if error == "auth_taken":
                    fresh = self.auth_profile(token)
                    owner_nick = str((fresh or {}).get("nickname") or "")
                    raise AuthError(
                        self._taken_message(channel, owner_nick),
                        code="auth_taken",
                        nickname=owner_nick,
                    )
                if error == "nickname_taken":
                    raise AuthError(
                        f"Ник «{nickname}» уже занят. Выберите другой и попробуйте снова.",
                        code="nickname_taken",
                    )
                raise AuthError(self._error_text(error))
            profile = data.get("profile") if isinstance(data.get("profile"), dict) else {}
            break
        else:
            raise AuthError("Не удалось подобрать свободный код друга. Повторите попытку.")

        profile_id = str(profile.get("id") or identity["id"])
        self._store_identity(
            profile_id,
            identity["secret"],
            str(profile.get("friend_code") or identity["code"]),
            user["id"],
            user.get("email", ""),
            bool(profile.get("has_recovery")),
        )
        self.config.nickname = nickname
        self.config.add_nickname(nickname)
        # The cloud just issued this nickname to the signed-in user: the mapping
        # under it (if any) is stale and may be replaced.
        self.config.remember_account(nickname, self.config.friend_identity, force=True)
        self.config.save()
        logger.info("Создан аккаунт с привязкой %s: %s", channel, nickname)
        return {
            "mode": "created",
            "nickname": nickname,
            "code": str(profile.get("friend_code") or identity["code"]),
            "email": user.get("email", ""),
            "profile_id": profile_id,
            **self._profile_prefs_result(profile),
        }

    # ---------------------------------------------------------- recovery key
    @classmethod
    def _new_recovery_key(cls) -> str:
        groups = [
            "".join(secrets.choice(cls.KEY_ALPHABET) for _ in range(4))
            for _ in range(4)
        ]
        return cls.KEY_PREFIX + "-".join(groups)

    @staticmethod
    def _normalize_key(key: str) -> str:
        return re.sub(r"[^A-Z0-9]", "", (key or "").upper())

    def create_recovery_key(self) -> str:
        if not self.friends.configured:
            raise AuthError("Сначала подключите Supabase во вкладке «Друзья».")
        try:
            self.friends.sync(self.config.nickname)
        except FriendsError:
            logger.debug("Не удалось синхронизировать профиль перед созданием ключа", exc_info=True)
        key = self._new_recovery_key()
        data = self._rpc(
            "nova_set_recovery_key",
            {**self._identity_payload(), "p_key": key},
        )
        if data.get("ok") is False:
            raise AuthError(self._error_text(str(data.get("error") or "")))
        identity = self.config.friend_identity
        identity["recovery_saved"] = True
        self.config.friend_identity = identity
        self.config.save()
        return key

    def restore_by_key(self, key: str) -> dict[str, Any]:
        normalized = self._normalize_key(key)
        if len(normalized) < 20 or not normalized.startswith("NOVAKEY"):
            raise AuthError("Ключ должен начинаться с NOVA-KEY- и содержать 16 символов.")
        secret = secrets.token_urlsafe(36)
        data = self._rpc(
            "nova_restore_by_key",
            {"p_key": key, "p_new_secret": secret},
        )
        if data.get("ok") is False:
            raise AuthError(self._error_text(str(data.get("error") or "bad_key")))
        profile = data.get("profile") if isinstance(data.get("profile"), dict) else {}
        result = self._adopt(
            profile,
            secret,
            str(profile.get("auth_user_id") or ""),
            str(profile.get("auth_email") or ""),
        )
        result["mode"] = "restored_key"
        return result

    @staticmethod
    def _error_text(code: str) -> str:
        return FriendsService._error_text(code)
