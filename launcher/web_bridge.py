"""Python <-> JavaScript bridge for the pywebview (Edge WebView2) UI.

The bridge owns the same services as the old Tk application (config, launcher
service, Supabase friends, server manager, skins) but exposes them as plain
JSON methods for ``window.pywebview.api``.  Long-running operations (install,
launch, server start) run in worker threads; the UI polls :meth:`get_status`
and reads the ``event`` field to show the result.
"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import io
import json
import logging
import os
import re
import shutil
import threading
import time
import urllib.parse
import uuid
import webbrowser
import zipfile
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
from minecraft_launcher_lib import mod_loader

from .minecraft import (
    IS_MACOS,
    IS_WINDOWS,
    current_platform,
    open_path as open_system_path,
)
from .config import (
    APP_NAME,
    APP_VERSION,
    CONFIG_FILE,
    Config,
    TEMP_DIR,
    default_game_dir,
    format_free_space,
    max_ram_mb,
    recommended_ram_mb,
    resource_path,
    safe_listdir,
    total_ram_mb,
    validate_nickname,
)
from .friends import (
    Friend,
    FriendsError,
    FriendsService,
    SupabaseAuth,
    UserSearchResult,
)
from .server_manager import (
    PLUGIN_CORES,
    SERVER_CORES,
    SERVER_CORE_LABELS,
    ServerManager,
    ServerState,
    normalize_core,
)
from . import mods as modpack_catalog
from . import optifine
from .builds import BuildStore, CONTENT_DIRS, CONTENT_SUFFIXES, LOADERS, LOADER_NAMES, base_loader
from .disks import (
    best_drive,
    copy_game_data,
    data_root_for_drive,
    local_disks,
    normalize_drive,
    remove_migrated,
)
from .service import (
    DownloadCancelled,
    InstalledProfile,
    JavaRuntime,
    LauncherService,
    ProgressReporter,
    VersionEntry,
    error_details,
    friendly_error,
)
from .skin_render import head_avatar, render_skin
from .skins import (
    CATALOG,
    CATEGORY_KEYWORDS,
    LEGACY_CATALOG_NICKS,
    SKINS_CACHE_DIR,
    Skin,
    SkinsService,
    authlib_prefetched_property,
    build_javaagent,
    cached_skin_by_id,
    catalog_entry_for,
    fetch_skin_by_nick,
    import_local_png,
    is_catalog_nick,
    kind_tags,
    skin_id_for_nick,
    store_cached_skin,
)


logger = logging.getLogger("nova.bridge")

# Interface languages offered in Settings (web/i18n.js holds the dictionaries).
LANGUAGES = ("ru", "en", "be", "kk")

CATEGORIES: tuple[tuple[str, str | None], ...] = (
    ("Все", None),
    ("Избранное", "favorites"),
    ("Популярные", "popular"),
    ("Ютуберы / Стримеры", "youtube"),
    ("PvP / Трайхарды", "pvp"),
    ("Аниме / Игровые", "anime"),
    ("Мобы / Фэнтези", "mob"),
    ("Мужские", "male"),
    ("Женские", "female"),
)

PAGE_SIZE = 24

MODRINTH_API = "https://api.modrinth.com/v2"
MODRINTH_UA = "NOVA-Launcher/1.0 (modrinth client)"
MAX_MOD_FILES = 24
MAX_PACK_FILES = 500
CONTENT_NAMES = {"mod": "мод", "shader": "шейдер", "resourcepack": "текстур-пак"}

_WIN32 = os.name == "nt"


def _tk_dialog(kind: str, title: str, initial: str, filetypes: list[tuple[str, str]]) -> str:
    """Cross-platform fallback dialog built on tkinter (Linux/macOS)."""
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        try:
            if kind == "folder":
                path = filedialog.askdirectory(title=title, initialdir=initial or None)
            else:
                path = filedialog.askopenfilename(
                    title=title, initialdir=initial or None, filetypes=filetypes
                )
        finally:
            root.destroy()
        return str(path or "")
    except Exception:
        logger.debug("tkinter-диалог недоступен (%s)", kind, exc_info=True)
        return ""


# ---------------------------------------------------------------------------
# Win32 helpers.  pywebview runs js_api calls on HTTP worker threads, where a
# WinForms ShowDialog would be a cross-thread call.  The plain comdlg32 /
# shell32 dialogs are thread safe and work in frozen builds as well.
# ---------------------------------------------------------------------------

if _WIN32:
    from ctypes import wintypes

    class OPENFILENAMEW(ctypes.Structure):
        _fields_ = [
            ("lStructSize", wintypes.DWORD),
            ("hwndOwner", wintypes.HWND),
            ("hInstance", wintypes.HINSTANCE),
            ("lpstrFilter", ctypes.c_void_p),
            ("lpstrCustomFilter", wintypes.LPWSTR),
            ("nMaxCustFilter", wintypes.DWORD),
            ("nFilterIndex", wintypes.DWORD),
            ("lpstrFile", wintypes.LPWSTR),
            ("nMaxFile", wintypes.DWORD),
            ("lpstrFileTitle", wintypes.LPWSTR),
            ("nMaxFileTitle", wintypes.DWORD),
            ("lpstrInitialDir", wintypes.LPCWSTR),
            ("lpstrTitle", wintypes.LPCWSTR),
            ("Flags", wintypes.DWORD),
            ("nFileOffset", wintypes.WORD),
            ("nFileExtension", wintypes.WORD),
            ("lpstrDefExt", wintypes.LPCWSTR),
            ("lCustData", wintypes.LPARAM),
            ("lpfnHook", ctypes.c_void_p),
            ("lpTemplateName", wintypes.LPCWSTR),
            ("pvReserved", ctypes.c_void_p),
            ("dwReserved", wintypes.DWORD),
            ("FlagsEx", wintypes.DWORD),
        ]

    class BROWSEINFOW(ctypes.Structure):
        _fields_ = [
            ("hwndOwner", wintypes.HWND),
            ("pidlRoot", ctypes.c_void_p),
            ("pszDisplayName", wintypes.LPWSTR),
            ("lpszTitle", wintypes.LPCWSTR),
            ("ulFlags", wintypes.UINT),
            ("lpfn", ctypes.c_void_p),
            ("lParam", wintypes.LPARAM),
            ("iImage", ctypes.c_int),
        ]

    OFN_FILEMUSTEXIST = 0x00001000
    OFN_PATHMUSTEXIST = 0x00000800
    OFN_NOCHANGEDIR = 0x00000008
    OFN_EXPLORER = 0x00080000
    BIF_RETURNONLYFSDIRS = 0x00000001
    BIF_NEWDIALOGSTYLE = 0x00000040

    try:
        ctypes.windll.comdlg32.GetOpenFileNameW.argtypes = [ctypes.POINTER(OPENFILENAMEW)]
        ctypes.windll.comdlg32.GetOpenFileNameW.restype = wintypes.BOOL
        ctypes.windll.shell32.SHBrowseForFolderW.argtypes = [ctypes.POINTER(BROWSEINFOW)]
        ctypes.windll.shell32.SHBrowseForFolderW.restype = ctypes.c_void_p
        ctypes.windll.shell32.SHGetPathFromIDListW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
        ctypes.windll.shell32.SHGetPathFromIDListW.restype = wintypes.BOOL
        ctypes.windll.ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        ctypes.windll.user32.OpenClipboard.argtypes = [wintypes.HWND]
        ctypes.windll.user32.OpenClipboard.restype = wintypes.BOOL
        ctypes.windll.user32.EmptyClipboard.restype = wintypes.BOOL
        ctypes.windll.user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
        ctypes.windll.user32.SetClipboardData.restype = wintypes.HANDLE
        ctypes.windll.user32.CloseClipboard.restype = wintypes.BOOL
        ctypes.windll.kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
        ctypes.windll.kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
        ctypes.windll.kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
        ctypes.windll.kernel32.GlobalLock.restype = ctypes.c_void_p
        ctypes.windll.kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
        ctypes.windll.kernel32.GlobalUnlock.restype = wintypes.BOOL
        ctypes.windll.kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
        ctypes.windll.kernel32.GlobalFree.restype = wintypes.HGLOBAL
    except Exception:
        logger.debug("Не удалось настроить сигнатуры Win32", exc_info=True)


def _open_file_dialog(
    title: str,
    filters: tuple[tuple[str, str], ...] = (("PNG", "*.png"),),
    initial: str = "",
) -> str:
    if not _WIN32:
        # Native Win32 dialog on Windows, tkinter everywhere else.
        return _tk_dialog("open", title, initial, list(filters))
    try:
        filter_text = "".join(f"{name}\0{pattern}\0" for name, pattern in filters) + "\0"
        filter_buf = ctypes.create_unicode_buffer(filter_text)
        file_buf = ctypes.create_unicode_buffer(32768)
        ofn = OPENFILENAMEW()
        ofn.lStructSize = ctypes.sizeof(OPENFILENAMEW)
        ofn.lpstrFilter = ctypes.addressof(filter_buf)
        ofn.nFilterIndex = 1
        ofn.lpstrFile = ctypes.cast(file_buf, ctypes.c_wchar_p)
        ofn.nMaxFile = len(file_buf)
        ofn.lpstrTitle = title
        if initial and os.path.isdir(initial):
            ofn.lpstrInitialDir = initial
        ofn.Flags = OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR | OFN_EXPLORER
        if ctypes.windll.comdlg32.GetOpenFileNameW(ctypes.byref(ofn)):
            return file_buf.value
    except Exception:
        logger.debug("Диалог выбора файла не удался", exc_info=True)
    return ""


def _folder_dialog(title: str, initial: str = "") -> str:
    if not _WIN32:
        return _tk_dialog("folder", title, initial, [])
    try:
        browse = BROWSEINFOW()
        browse.hwndOwner = None
        browse.lpszTitle = title
        browse.ulFlags = BIF_RETURNONLYFSDIRS | BIF_NEWDIALOGSTYLE
        pidl = ctypes.windll.shell32.SHBrowseForFolderW(ctypes.byref(browse))
        if not pidl:
            return ""
        try:
            path_buf = ctypes.create_unicode_buffer(1024)
            if ctypes.windll.shell32.SHGetPathFromIDListW(pidl, path_buf):
                return path_buf.value
            return ""
        finally:
            ctypes.windll.ole32.CoTaskMemFree(pidl)
    except Exception:
        logger.debug("Диалог выбора папки не удался", exc_info=True)
    return ""


def _posix_clipboard(text: str) -> None:
    """pbcopy on macOS, wl-copy/xclip/xsel on Linux; silently best effort."""
    import shutil as _shutil
    import subprocess as _sp

    for cmd in (
        ["pbcopy"] if IS_MACOS else [],
        ["wl-copy"] if not IS_MACOS else [],
        ["xclip", "-selection", "clipboard"] if not IS_MACOS else [],
        ["xsel", "--clipboard", "--input"] if not IS_MACOS else [],
    ):
        if not _shutil.which(cmd[0]):
            continue
        try:
            _sp.run(cmd, input=text.encode("utf-8"), timeout=5, check=False)
            return
        except Exception:
            logger.debug("clipboard %s не сработал", cmd[0], exc_info=True)


def _set_clipboard(text: str) -> None:
    if not _WIN32:
        _posix_clipboard(text)
        return
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        data = text.encode("utf-16-le") + b"\x00\x00"
        user32.OpenClipboard(None)
        try:
            user32.EmptyClipboard()
            handle = kernel32.GlobalAlloc(0x0002, len(data))
            if not handle:
                return
            pointer = kernel32.GlobalLock(handle)
            if not pointer:
                kernel32.GlobalFree(handle)
                return
            ctypes.memmove(pointer, data, len(data))
            kernel32.GlobalUnlock(handle)
            user32.SetClipboardData(13, handle)  # CF_UNICODETEXT
        finally:
            user32.CloseClipboard()
    except Exception:
        logger.debug("Не удалось скопировать текст в буфер обмена", exc_info=True)


# ---------------------------------------------------------------------------
# Bridge
# ---------------------------------------------------------------------------


class NovaBridge:
    """JSON API consumed by the WebView front-end."""

    def __init__(self) -> None:
        self.config = Config.load()
        self.service = LauncherService(self.config)
        self.friends = FriendsService(self.config)
        self.auth = SupabaseAuth(self.friends)
        self.server = ServerManager(self.service)
        self.builds = BuildStore(self.config, self.service)
        self.skins_service = SkinsService(self.config, self.friends)
        # Paper/Purpur/Spigot servers publish these skins through SkinsRestorer.
        self.server.skin_provider = self.skins_service.pull_skins
        self.reporter = ProgressReporter()

        self._window: Any = None
        self._lock = threading.RLock()
        self._game_lock = threading.Lock()
        self._skin_lock = threading.RLock()
        self._save_lock = threading.Lock()

        self._busy = False
        self._task = ""
        self._task_thread: threading.Thread | None = None
        self._game_running = False
        self._game_process: Any = None
        self._game_log_path: Path | None = None
        self._latest_game_line = ""
        self._last_launch_server = ""
        self._play_session: dict[str, Any] | None = None
        self._appearance_timer: threading.Timer | None = None

        self._selected_profile: InstalledProfile | None = None
        self._profiles: list[InstalledProfile] = []
        self._versions_loading = False

        self._status_title = "Готов к запуску"
        self._status_detail = "Выберите версию и нажмите «Играть»."
        self._status_kind = "idle"

        self._event_seq = 0
        self._last_event: dict[str, Any] | None = None

        # Live download queue shown in the «Загрузки» tab.
        self._downloads: list[dict[str, Any]] = []
        self._download_seq = 0
        self._download_lock = threading.Lock()
        self._content_cancel = threading.Event()

        self._friends_snapshot: Any = None
        self._friends_error = ""
        self._friends_refreshing = False
        self._friend_search: list[dict[str, Any]] = []
        self._friend_search_error = ""

        self._server_signature: tuple = ()
        self._server_was_running = False
        self._server_public_synced = ""
        self._server_tick = 0

        self._catalog: list[Skin] = [
            Skin(
                id=skin_id_for_nick(entry.nickname),
                name=entry.nickname,
                nickname=entry.nickname,
                tags=entry.tags,
            )
            for entry in CATALOG
        ]
        self._added: list[Skin] = []
        self._broken_skins: set[str] = set()
        self._head_cache: dict[tuple, str] = {}

        self._friend_heads: dict[str, str] = {}
        self._friend_heads_at = 0.0
        self._mods_busy = False
        self._pack_index_cache: dict[str, Any] = {}
        self._mod_version_cache: dict[str, Any] = {}
        self._combined_support: dict[str, list[str]] | None = None
        self._friends_synced_at = 0.0
        self._covers_warming = False
        self._covers_warming_lock = threading.Lock()
        self._starter_lock = threading.Lock()

        self._closing = False
        self._threads: list[threading.Thread] = []

        # Startup repair: a stale junction left by a copied install must never
        # abort the launch (WinError 448 on another computer).
        self.builds.ensure_content_dirs()
        self._refresh_profiles()
        self._selected_profile = self._initial_profile()
        self.builds.migrate(self._selected_profile)
        # migrate() может сменить активную сборку — перечитать выбранный профиль.
        self._selected_profile = self._initial_profile()
        self._load_added_skins()
        self._warm_builds_background()

        if self.service.catalog.is_stale:
            self.refresh_versions()
        self._start_background_threads()
        logger.info(
            "Мост WebView запущен. config=%s, game_dir=%s, профилей=%s",
            CONFIG_FILE,
            self.config.game_dir,
            len(self._profiles),
        )

    # --------------------------------------------------------------- lifecycle

    def attach(self, window: Any) -> None:
        self._window = window

    def _start_background_threads(self) -> None:
        thread = threading.Thread(target=self._tick_loop, name="nova-tick", daemon=True)
        thread.start()
        self._threads.append(thread)

    def _warm_builds_background(self) -> None:
        """Junction mods активной сборки + фоновая загрузка key-артов Mojang."""

        def worker() -> None:
            try:
                active = self.builds.active()
                if active:
                    self.builds.activate_content(str(active.get("id") or ""))
            except Exception:
                logger.debug("Не удалось активировать mods активной сборки", exc_info=True)
            emitted = False
            for build in self.builds.list():
                try:
                    if not self.builds.cached_cover_url(build):
                        self.builds.ensure_cover(build)
                        if self.builds.cached_cover_url(build):
                            emitted = True
                except Exception:
                    logger.debug("Обложка сборки не загружена", exc_info=True)
            if emitted:
                self._emit("builds", True, "", {})

        threading.Thread(target=worker, name="nova-builds-warm", daemon=True).start()

    def _tick_loop(self) -> None:
        while not self._closing:
            time.sleep(2.0)
            try:
                self._poll_server()
                self._poll_friends()
            except Exception:
                logger.exception("Ошибка фонового цикла")

    def _poll_server(self) -> None:
        try:
            state = self.server.state()
        except Exception:
            return
        signature = (
            state.running,
            state.starting,
            state.version,
            state.core,
            state.local_port,
            state.public_host,
            state.public_port,
            state.tunnel,
            state.tunnel_label,
            state.playit_claim_url,
            state.playit_linked,
            state.message,
            state.error,
            state.log_tail[-400:],
        )
        if state.running:
            # Skins synced after the server started still have to reach
            # SkinsRestorer, otherwise a friend joins as Steve.  The manager
            # throttles the write and ignores cores without a plugins folder.
            try:
                self.server.refresh_custom_skins()
            except Exception:
                logger.debug("Не удалось обновить скины на сервере", exc_info=True)
        with self._lock:
            changed = signature != self._server_signature
            self._server_signature = signature
            was_running = self._server_was_running
            self._server_was_running = state.running
        if changed and was_running != state.running:
            self._refresh_friends_async(force=True)
            if state.running and not self._busy:
                self._set_status(
                    "Сервер готов",
                    state.public_address or state.message,
                    "success",
                )
            elif not state.running and not self._busy:
                self._set_status(
                    "Сервер остановлен",
                    "Публичный адрес больше неактивен.",
                    "idle",
                )
        # A reconnect hands out a new host:port, so friends must re-sync even
        # though the Java server never stopped.
        public = state.public_address if state.running else ""
        if public != self._server_public_synced:
            self._server_public_synced = public
            self._refresh_friends_async(force=True)
            if state.running:
                self._emit("server", True, "Адрес сервера обновлён", {"public": public})
                if public and state.tunnel in ("playit", "pinggy"):
                    self._share_server_address_async(public)

    def _share_server_address_async(self, address: str) -> None:
        """Send a fresh public server address to every friend in their DM."""
        def worker() -> None:
            snapshot = self._friends_snapshot
            friends = list(snapshot.friends) if snapshot is not None else []
            if not friends or not self.friends.configured:
                return
            body = f"Играем в Minecraft! Адрес сервера: {address}"
            for friend in friends:
                try:
                    result = self.send_chat_message(f"dm:{friend.id}", body)
                    if not result.get("ok"):
                        logger.debug(
                            "Адрес сервера не отправлен %s: %s",
                            friend.id,
                            result.get("message"),
                        )
                except Exception:
                    logger.debug("Не удалось отправить адрес другу %s", friend.id, exc_info=True)

        threading.Thread(target=worker, name="server-addr-share", daemon=True).start()

    def _poll_friends(self) -> None:
        if not self.friends.configured:
            return
        with self._lock:
            self._server_tick += 1
            tick = self._server_tick
        if tick % 5 == 0:  # every ~10 seconds
            self._refresh_friends_async()

    def shutdown(self) -> None:
        if self._closing:
            return
        self._closing = True
        try:
            self._finish_play_session()
        except Exception:
            logger.exception("Не удалось учесть время игры при закрытии")
        with self._lock:
            timer = self._appearance_timer
            self._appearance_timer = None
        if timer is not None:
            try:
                timer.cancel()
            except Exception:
                pass
        try:
            self._save()
        except Exception:
            logger.exception("Не удалось сохранить конфиг при закрытии")
        if self.friends.configured:
            threading.Thread(
                target=self.friends.set_offline, name="nova-friends-offline", daemon=True
            ).start()
        try:
            state = self.server.state()
            if state.running or state.starting:
                self.server.stop(graceful=False)
        except Exception:
            logger.exception("Не удалось остановить сервер при закрытии")
        if getattr(self, "_skin_server", None) is not None:
            try:
                self._skin_server.stop()
            except Exception:
                logger.debug("Не удалось остановить скин-сервер", exc_info=True)
            self._skin_server = None
        logger.info("Мост WebView остановлен")

    # ------------------------------------------------------------------ utils

    def _ok(self, **data: Any) -> dict[str, Any]:
        data["ok"] = True
        return data

    def _fail(self, message: str, **data: Any) -> dict[str, Any]:
        data["ok"] = False
        data["message"] = message
        return data

    def _save(self) -> None:
        with self._save_lock:
            try:
                self.config.save()
            except OSError:
                logger.exception("Не удалось сохранить config.json")

    def _set_status(self, title: str, detail: str = "", kind: str = "idle") -> None:
        with self._lock:
            self._status_title = title
            self._status_detail = detail
            self._status_kind = kind

    def _emit(self, kind: str, ok: bool, message: str, data: dict | None = None) -> None:
        with self._lock:
            self._event_seq += 1
            self._last_event = {
                "id": self._event_seq,
                "kind": kind,
                "ok": bool(ok),
                "message": message,
                "data": data or {},
            }

    def _busy_message(self) -> str:
        if self._game_running:
            return "Minecraft уже запущен. Дождитесь завершения игры."
        if self._busy or self._mods_busy:
            entry = self._download_active()
            if entry is not None:
                stage, percent, _, maximum = self.reporter.snapshot()
                part = f" {int(round(percent * 100))}%" if maximum > 0 else ""
                label = str(entry.get("label") or "").strip()
                if label:
                    return (
                        f"Скачивание «{label}»{part}. Дождитесь завершения "
                        "или отмените загрузку во вкладке «Загрузки»."
                    )
            return "Подождите, сейчас выполняется другая задача."
        return ""

    # --------------------------------------------------------------- profiles

    def _refresh_profiles(self) -> None:
        try:
            self._profiles = self.service.installed_profiles()
        except Exception:
            logger.exception("Не удалось прочитать установленные профили")
            self._profiles = []

    def _initial_profile(self) -> InstalledProfile | None:
        profile = InstalledProfile.from_dict(self.config.selected_profile)
        if profile.installed_id:
            for installed in self._profiles:
                if installed.installed_id == profile.installed_id:
                    return installed
        if not profile.installed_id and not profile.mc_version:
            vanilla = [p for p in self._profiles if p.loader == "vanilla"]
            if vanilla:
                return vanilla[0]
            if self._profiles:
                return self._profiles[0]
            latest = self.service.catalog.latest_release()
            if latest:
                return InstalledProfile(
                    installed_id=latest.id,
                    mc_version=latest.id,
                    loader="vanilla",
                    label=latest.id,
                )
            return None
        if not profile.label:
            profile.label = profile.mc_version or profile.installed_id
        if not profile.mc_version:
            profile.mc_version = profile.installed_id
        return profile

    def _activate_build_for_profile(
        self, profile: InstalledProfile | None, preferred_build_id: str = ""
    ) -> None:
        if profile is None:
            return
        identity = profile.installed_id or profile.mc_version or ""
        build = self.builds.get(preferred_build_id) if preferred_build_id else None
        if build is None:
            matches = [
                item for item in self.builds.list()
                if str(item.get("installed_id") or item.get("mc_version") or "") == identity
                and str(item.get("loader") or "vanilla").lower() == str(profile.loader or "vanilla").lower()
            ]
            active_id = self.config.active_build_id
            build = next((item for item in matches if item.get("id") == active_id), None)
            if build is None and matches:
                build = matches[-1]
        if build is None and identity:
            build = self.builds.create(
                profile.label or identity,
                profile.mc_version or identity,
                profile.loader or "vanilla",
                profile.loader_version or "",
                identity,
            )
        if build is not None:
            self.builds.set_active(str(build["id"]))
            if not self.builds.activate_content(str(build["id"])):
                logger.warning("Не удалось изолировать контент сборки %s", build["id"])

    def _set_profile(
        self, profile: InstalledProfile | None, save: bool = True, preferred_build_id: str = ""
    ) -> None:
        self._selected_profile = profile
        self._activate_build_for_profile(profile, preferred_build_id)
        if save and profile is not None:
            self.config.selected_profile = profile.to_dict()
            self._save()

    def _profile_dict(self, profile: InstalledProfile | None) -> dict[str, Any] | None:
        if profile is None:
            return None
        installed = bool(profile.installed_id) and self.service.is_installed(profile.installed_id)
        return {
            "installed_id": profile.installed_id,
            "mc_version": profile.mc_version,
            "loader": profile.loader,
            "loader_version": profile.loader_version,
            "label": profile.label,
            "installed": installed,
        }

    def _version_dict(self, entry: VersionEntry, installed_ids: set[str] | None = None) -> dict[str, Any]:
        if installed_ids is None:
            installed_ids = {p.installed_id for p in self._profiles}
        return {
            "id": entry.id,
            "type": entry.type,
            "release_time": entry.release_time,
            "date_label": entry.date_label,
            "installed": entry.id in installed_ids,
        }

    def _installed_ids(self) -> set[str]:
        return {p.installed_id for p in self._profiles}

    # ---------------------------------------------------------------- system

    def _system_dict(self) -> dict[str, Any]:
        java = self._installed_java()
        try:
            free = format_free_space(self.config.game_dir)
        except Exception:
            free = "неизвестно"
        return {
            "ram_mb": int(self.config.ram_mb),
            "max_ram_mb": max_ram_mb(),
            "recommended_ram_mb": recommended_ram_mb(),
            "total_ram_mb": total_ram_mb(),
            "game_dir": str(self.config.game_dir),
            "drive": self._game_disk_label(),
            "platform": current_platform(),
            "free_space": free,
            "disks": self._disks_payload(),
            "java": {"component": java.component, "path": java.path} if java else None,
            "minimize_on_launch": bool(self.config.minimize_on_launch),
            "skins_enabled": bool(self.config.skins_enabled),
            "app_version": APP_VERSION,
        }

    def _game_disk_label(self) -> str:
        """Label of the disk hosting game_dir: ``D:`` on Windows, ``~`` or a
        mount point (``/mnt/Games``, ``/Volumes/SSD``) on Linux/macOS."""
        if IS_WINDOWS:
            return (self.config.game_dir.drive or "").upper()
        label = ""
        matched_root = ""
        for disk in local_disks():
            root = str(disk.get("root") or "")
            try:
                self.config.game_dir.relative_to(root)
            except (ValueError, OSError):
                continue
            if len(root) >= len(matched_root):
                matched_root, label = root, str(disk["drive"])
        return label

    def _disks_payload(self) -> list[dict[str, Any]]:
        """Local fixed disks with the marker the UI needs (current/recommended)."""
        disks = local_disks()
        current = self._game_disk_label()
        recommended = best_drive(disks)
        result: list[dict[str, Any]] = []
        for disk in disks:
            item = dict(disk)
            item["current"] = item["drive"] == current
            item["recommended"] = bool(recommended) and item["drive"] == recommended
            item["target_root"] = str(data_root_for_drive(item["drive"]))
            result.append(item)
        return result

    def _installed_java(self) -> JavaRuntime | None:
        try:
            return self.service.installed_java()
        except Exception:
            return None

    # --------------------------------------------------------------- account

    def save_nickname(self, value: str) -> dict[str, Any]:
        valid, message = validate_nickname(value)
        if not valid:
            return self._fail(message)
        name = value.strip()
        with self._lock:
            old = str(self.config.nickname or "").strip()
            if old and old.lower() != name.lower():
                self._park_current_account_locked()
                saved = self.config.account_identity(name)
                current = self.config.friend_identity
                if saved.get("id") and saved["id"] != current.get("id"):
                    # A previously used account: switch to its own credentials,
                    # otherwise nova_sync would rename the current profile and
                    # the cloud would answer «никнейм уже занят».
                    self.config.friend_identity = saved
                    self.config.custom_avatar = str(saved.get("avatar") or "")
            self.config.nickname = name
            self.config.add_nickname(name)
        self._save()
        self._push_appearance_async()
        self._refresh_friends_async(force=True)
        self._set_status("Аккаунт сохранён", f"Оффлайн-ник: {name}", "success")
        return self._ok(
            nickname=name,
            history=self.config.nickname_history,
            avatar=self._avatar_data_url(),
        )

    def _park_current_account_locked(self) -> bool:
        """Store the active profile's credentials (and avatar) under its nickname.

        Returns True when the saved mapping actually changed."""
        nickname = str(self.config.nickname or "").strip()
        identity = self.config.friend_identity
        if not nickname or not identity.get("id"):
            return False
        identity = dict(identity)
        identity["avatar"] = self.config.custom_avatar
        if self.config.account_identity(nickname) == identity:
            return False
        self.config.remember_account(nickname, identity)
        return True

    def _avatar_data_url(self) -> str:
        custom = self.config.custom_avatar
        if custom:
            return custom
        try:
            own = self.skins_service.own_skin()
            if not (own and own.png):
                applied = self.config.applied_skin
                if applied.get("id"):
                    own = cached_skin_by_id(str(applied["id"]))
                    if own is None and str(applied["id"]).startswith("nick_"):
                        own = fetch_skin_by_nick(str(applied["id"])[5:])
            if own and own.png:
                # 8px face scaled 16x keeps every CSS avatar size an integer
                # downscale (chip 32, sidebar 40, compact hero 34, hero 44).
                head = head_avatar(own.png, 8 * 5 * 13)
                buffer = io.BytesIO()
                head.save(buffer, format="PNG")
                return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
        except Exception:
            logger.debug("Не удалось собрать аватар скина", exc_info=True)
        return ""

    def set_avatar(self, value: str) -> dict[str, Any]:
        """Save the user's own picture (a compact data URL) and share it."""
        with self._lock:
            self.config.custom_avatar = str(value or "").strip()
            if not self.config.custom_avatar:
                return self._fail("Подойдёт изображение PNG, JPG или WEBP.")
        self._save()
        return self._publish_avatar()

    def reset_avatar(self) -> dict[str, Any]:
        """Drop the custom picture and go back to the skin head."""
        with self._lock:
            self.config.custom_avatar = ""
        self._save()
        return self._publish_avatar(head=True)

    def _publish_avatar(self, head: bool = False) -> dict[str, Any]:
        """Push the picture into nova_profiles so friends see it right away."""
        avatar = "" if head else self.config.custom_avatar
        cloud_error = ""
        if self.friends.configured:
            try:
                self.friends.set_avatar(avatar)
            except FriendsError as exc:
                cloud_error = str(exc)
                logger.warning("Аватарка не отправлена в облако: %s", cloud_error)
            except Exception as exc:
                cloud_error = friendly_error(exc)
                logger.warning("Аватарка не отправлена в облако", exc_info=True)
        self._refresh_friends_async(force=True)
        if head:
            self._set_status(
                "Вернули голову скина", "Профиль снова показывается по скину.", "success"
            )
            return self._ok(avatar=self._avatar_data_url(), custom=False, cloud_error=cloud_error)
        self._set_status(
            "Аватарка обновлена", "Друзья увидят её в списке и в чате.", "success"
        )
        return self._ok(avatar=avatar, custom=True, cloud_error=cloud_error)

    # -------------------------------------------------------------- bootstrap

    def bootstrap(self) -> dict[str, Any]:
        with self._lock:
            friends = self._friends_dict_locked()
            status = self._status_dict_locked()
        installed_ids = self._installed_ids()
        return self._ok(
            app={"name": APP_NAME, "version": APP_VERSION},
            account={
                "nickname": self.config.nickname,
                "history": self.config.nickname_history,
                "bound": self.config.account_nicknames,
                "avatar": self._avatar_data_url(),
                "custom_avatar": self.config.custom_avatar,
            },
            profile=self._profile_dict(self._selected_profile),
            active_build_id=self.config.active_build_id,
            profiles=[self._profile_dict(p) for p in self._profiles],
            versions=[self._version_dict(entry, installed_ids) for entry in self.service.catalog.versions],
            version_filter=self.config.version_filter,
            version_favorites=self.config.version_favorites,
            settings={
                "ram_mb": int(self.config.ram_mb),
                "game_dir": str(self.config.game_dir),
                "minimize_on_launch": bool(self.config.minimize_on_launch),
                "skins_enabled": bool(self.config.skins_enabled),
                "show_snapshots": bool(self.config.show_snapshots),
                "language": self.config.language,
            },
            system=self._system_dict(),
            friends=friends,
            server=self._server_dict(),
            server_versions=self.service.catalog.release_ids()[:80],
            skin_categories=[{"label": label, "tag": tag} for label, tag in CATEGORIES],
            skin_catalog_count=len(CATALOG),
            skin_favorites=self.config.skin_favorites,
            applied_skin=self._applied_skin_dict(),
            theme=self._theme_payload(),
            status=status,
        )

    # ---------------------------------------------------------------- status

    def _status_dict_locked(self) -> dict[str, Any]:
        status, percent, current, maximum = self.reporter.snapshot()
        self._download_sync()
        with self._game_lock:
            game_line = self._latest_game_line
        return {
            "busy": bool(self._busy),
            "task": self._task,
            "cancellable": bool(
                (
                    self._busy
                    and self._task in self.CANCELLABLE_TASKS
                    or self._mods_busy
                )
                and not self.reporter.cancel_requested
            ),
            "status": status,
            "percent": percent,
            "current": current,
            "maximum": maximum,
            "game_running": bool(self._game_running),
            "game_line": game_line,
            "status_title": self._status_title,
            "status_detail": self._status_detail,
            "status_kind": self._status_kind,
            "event": dict(self._last_event) if self._last_event else None,
            "downloads": self._downloads_payload(),
        }

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            status = self._status_dict_locked()
        status["server"] = self._server_dict()
        status["friends"] = self._friends_summary()
        return self._ok(**status)

    def _friends_summary(self) -> dict[str, Any]:
        with self._lock:
            return {
                "configured": self.friends.configured,
                "refreshing": bool(self._friends_refreshing),
                "error": self._friends_error,
            }

    # --------------------------------------------------------------- versions

    def get_versions(self) -> dict[str, Any]:
        installed_ids = self._installed_ids()
        return self._ok(
            versions=[self._version_dict(entry, installed_ids) for entry in self.service.catalog.versions],
            profiles=[self._profile_dict(p) for p in self._profiles],
            selected=self._profile_dict(self._selected_profile),
            active_id=self.config.active_build_id,
            favorites=self.config.version_favorites,
            filter=self.config.version_filter,
        )

    def refresh_versions(self) -> dict[str, Any]:
        with self._lock:
            if self._versions_loading:
                return self._fail("Список версий уже обновляется.")
            self._versions_loading = True

        def worker() -> None:
            try:
                entries = self.service.refresh_versions()
            except Exception as exc:
                with self._lock:
                    self._versions_loading = False
                message = friendly_error(exc)
                self._set_status("Ошибка", message, "error")
                self._emit("versions", False, message, {"details": error_details(exc)})
            else:
                with self._lock:
                    self._versions_loading = False
                self._emit(
                    "versions",
                    True,
                    "Список версий обновлён",
                    {"versions": [self._version_dict(entry) for entry in entries]},
                )

        threading.Thread(target=worker, name="nova-versions", daemon=True).start()
        return self._ok(started=True)

    def set_version_filter(self, value: str) -> dict[str, Any]:
        if value not in ("Релизы", "Снапшоты", "Все", "Установленные"):
            value = "Релизы"
        with self._lock:
            self.config.version_filter = value
        self._save()
        return self._ok(filter=value)

    def toggle_version_favorite(self, key: str) -> dict[str, Any]:
        key = (key or "").strip()
        if not key:
            return self._fail("Некорректный ключ избранного.")
        with self._lock:
            active = self.config.toggle_version_favorite(key)
        self._save()
        return self._ok(active=active, favorites=self.config.version_favorites)

    def select_version(self, version_id: str) -> dict[str, Any]:
        if self._busy or self._game_running:
            return self._fail(self._busy_message())
        version_id = (version_id or "").strip()
        if not version_id:
            return self._fail("Версия не выбрана.")
        if not self.service.is_installed(version_id):
            return self._fail(
                f"Minecraft {version_id} ещё не установлена. Нажмите «Установить»."
            )
        try:
            profile = self.service.profile_from_installed(version_id, fallback_base=version_id)
        except Exception as exc:
            return self._fail(friendly_error(exc))
        self._set_profile(profile)
        self._set_status("Сборка выбрана", profile.label or profile.installed_id, "success")
        return self._ok(profile=self._profile_dict(profile), active_id=self.config.active_build_id)

    def install_vanilla(self, version_id: str) -> dict[str, Any]:
        if self._busy or self._game_running:
            return self._fail(self._busy_message())
        version_id = (version_id or "").strip()
        if not version_id:
            return self._fail("Версия не выбрана.")
        if self.service.is_installed(version_id):
            return self.select_version(version_id)

        def job() -> str:
            return self.service.install_vanilla(version_id, self.reporter)

        return self._run_task("install", f"Minecraft {version_id}", job)

    def select_profile(self, installed_id: str) -> dict[str, Any]:
        if self._busy or self._game_running:
            return self._fail(self._busy_message())
        profile = None
        for item in self._profiles:
            if item.installed_id == installed_id:
                profile = item
                break
        if profile is None:
            return self._fail("Профиль не найден.")
        self._set_profile(profile)
        self._set_status("Сборка выбрана", profile.label or profile.installed_id, "success")
        return self._ok(profile=self._profile_dict(profile), active_id=self.config.active_build_id)

    # ------------------------------------------------------------ loader install

    def get_loader_versions(self, loader: str, base: str) -> dict[str, Any]:
        loader = (loader or "").strip().lower()
        base = (base or "").strip()
        if loader not in LOADERS or loader == "vanilla":
            return self._fail("Неизвестный мод-лоадер.")
        try:
            versions = self.service.available_loader_versions(loader, base)
        except Exception as exc:
            return self._fail(friendly_error(exc))
        return self._ok(versions=list(versions))

    def get_optifine_versions(self, base: str, force: bool = False) -> dict[str, Any]:
        base = (base or "").strip()
        if not base:
            return self._fail("Выберите базовую версию Minecraft.")
        try:
            versions = self.service.optifine_versions(base, force=bool(force))
        except Exception as exc:
            return self._fail(friendly_error(exc))
        return self._ok(versions=list(versions))

    def get_combined_support(self) -> dict[str, Any]:
        """Versions where OptiFine combos can really be installed.

        * ``optifine`` / ``forgeoptifine``: only versions with a *stable*
          OptiFine build (date-based 26.x releases have previews only).
        * ``fabricoptifine``: 1.20.5+ needs real Modrinth releases of
          fabric-api + sodium + iris; older versions need OptiFabric plus a
          stable OptiFine.  Results are cached, so the modal opens instantly.
        """
        try:
            entries = optifine.refresh()
        except Exception as exc:
            logger.info("Список OptiFine для связок недоступен: %s", exc)
            return self._fail(friendly_error(exc))
        stable = {
            str(item.get("mc_version") or "").strip()
            for item in entries
            if str(item.get("mc_version") or "").strip()
            and not item.get("preview")
            and not self._dated_release(str(item.get("mc_version") or ""))
        }
        forge_ok = {
            mc for mc in stable if self._loader_supports("forge", mc)
        }
        try:
            sets = self._fabric_mc_sets()
        except Exception as exc:
            logger.warning("Список Modrinth для Fabric + OptiFine недоступен: %s", exc)
            sets = {}
        modern = (
            sets.get("fabric-api", set())
            & sets.get("sodium", set())
            & sets.get("iris", set())
        )
        legacy = sets.get("optifabric", set()) & stable
        fabric_ok = {
            mc
            for mc in (modern | legacy)
            if not self._dated_release(mc) and self._loader_supports("fabric", mc)
        }
        return self._ok(
            optifine=sorted(stable),
            forgeoptifine=sorted(forge_ok),
            fabricoptifine=sorted(fabric_ok),
        )

    @staticmethod
    def _dated_release(mc_version: str) -> bool:
        """True for date-based releases (26.x) that have no stable OptiFine."""
        match = re.match(r"^(\d{1,2})\.", (mc_version or "").strip())
        return bool(match) and int(match.group(1)) > 1

    @staticmethod
    def _loader_supports(loader: str, mc_version: str) -> bool:
        try:
            return bool(
                mod_loader.get_mod_loader(loader).is_minecraft_version_supported(mc_version)
            )
        except Exception:
            return False

    def _modrinth_loader_versions(self, slug: str) -> set[str]:
        """Minecraft versions that have at least one Fabric build of *slug*."""
        versions = self._modrinth_get(f"/project/{slug}/version", {})
        result: set[str] = set()
        for version in versions or []:
            loaders = {str(item).lower() for item in version.get("loaders") or []}
            if "fabric" not in loaders:
                continue
            result.update(str(game) for game in version.get("game_versions") or [])
        return result

    def _fabric_mc_sets(self) -> dict[str, set[str]]:
        cache_file = TEMP_DIR / "combined_support_cache.json"
        cached: dict[str, Any] = {}
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cached = {}
        fetched_at = float(cached.get("fetched_at") or 0.0)
        slugs = ("fabric-api", "sodium", "iris", "optifabric")
        if cached and time.time() - fetched_at < 12 * 3600:
            return {
                slug: {str(mc) for mc in cached.get(slug) or []}
                for slug in slugs
            }
        try:
            sets = {slug: self._modrinth_loader_versions(slug) for slug in slugs}
        except Exception:
            if cached:
                logger.warning("Modrinth недоступен, использую кэш связок Fabric")
                return {
                    slug: {str(mc) for mc in cached.get(slug) or []}
                    for slug in slugs
                }
            raise
        payload = {"fetched_at": time.time()}
        payload.update({slug: sorted(sets[slug]) for slug in slugs})
        try:
            TEMP_DIR.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(
                json.dumps(payload, ensure_ascii=False), encoding="utf-8"
            )
        except OSError:
            logger.debug("Кэш связок Fabric не сохранён", exc_info=True)
        return sets

    def install_loader(self, loader: str, base: str, loader_version: str = "") -> dict[str, Any]:
        if self._busy or self._game_running:
            return self._fail(self._busy_message())
        loader = (loader or "").strip().lower()
        base = (base or "").strip()
        loader_version = (loader_version or "").strip()
        if loader not in LOADERS or loader == "vanilla":
            return self._fail("Неизвестный мод-лоадер.")
        if not base:
            return self._fail("Выберите базовую версию Minecraft.")
        version = None if loader_version.startswith("Последняя") or not loader_version else loader_version

        def job() -> tuple[str, str, str]:
            installed_id = self.service.install_loader(loader, base, version, self.reporter)
            return installed_id, loader, base

        name = LOADER_NAMES.get(loader, loader.title())
        return self._run_task("loader", f"{name} · Minecraft {base}", job)

    # ------------------------------------------------------------------- builds

    def get_builds(self) -> dict[str, Any]:
        """Список всех сборок с состоянием, обложками и временем в игре."""
        builds = self.builds.with_state()
        self._warm_covers_async()
        total_playtime = max(
            self.config.total_playtime_seconds,
            sum(int(b.get("playtime") or 0) for b in builds),
        )
        return self._ok(
            builds=builds,
            active_id=self.config.active_build_id,
            total=len(builds),
            total_playtime=total_playtime,
        )

    def _warm_covers_async(self) -> None:
        with self._covers_warming_lock:
            if self._covers_warming:
                return
            self._covers_warming = True

        def worker() -> None:
            try:
                emitted = False
                for item in self.builds.list():
                    try:
                        if not self.builds.cached_cover_url(item):
                            self.builds.ensure_cover(item)
                            if self.builds.cached_cover_url(item):
                                emitted = True
                    except Exception:
                        logger.debug("Обложка сборки не загружена", exc_info=True)
                if emitted:
                    self._emit("builds", True, "", {})
            finally:
                with self._covers_warming_lock:
                    self._covers_warming = False

        threading.Thread(target=worker, name="nova-covers-warm", daemon=True).start()

    def create_build(
        self,
        name: str,
        mc_version: str,
        loader: str,
        loader_version: str = "",
        data_disk: str = "",
    ) -> dict[str, Any]:
        name = (name or "").strip() or None
        mc_version = (mc_version or "").strip()
        loader = (loader or "vanilla").strip().lower()
        loader_version = (loader_version or "").strip()
        if not mc_version:
            return self._fail("Укажите версию Minecraft.")
        if loader not in LOADERS:
            return self._fail("Неизвестное ядро/лоадер.")
        if self._busy or self._game_running:
            return self._fail(self._busy_message())
        data_root = ""
        disk = (data_disk or "").strip()
        if disk:
            try:
                drive = normalize_drive(disk)
            except ValueError as exc:
                return self._fail(str(exc))
            if drive not in {item["drive"] for item in local_disks()}:
                return self._fail(f"Диск {drive} недоступен.")
            data_root = str(data_root_for_drive(drive))
        combined = loader in ("forgeoptifine", "fabricoptifine")
        if not combined and (loader == "vanilla" or self.service.is_installed(mc_version)):
            try:
                build = self.builds.create(
                    name, mc_version, loader, loader_version, data_root=data_root
                )
            except Exception as exc:
                return self._fail(friendly_error(exc))
            if not self.builds.activate_content(str(build["id"])):
                # Content isolation is best effort (junction, then copy): a
                # problem here must never throw the whole build away.
                logger.warning("Не удалось изолировать контент сборки %s", build["id"])
            profile = self.builds.installed_profile(build)
            if profile:
                self._set_profile(profile, preferred_build_id=str(build["id"]))
            else:
                self._selected_profile = InstalledProfile.from_dict(self.config.selected_profile)
                self._save()
            self._set_status("Сборка создана", build["name"], "success")
            self._emit("builds", True, f"Сборка «{build['name']}» создана", {})
            return self._ok(
                build=build,
                active_id=self.config.active_build_id,
                profile=self._profile_dict(self._selected_profile),
            )
        # Ядро ставится в фоне (вместе с ваниллой под ним), хелперы — в mods сборки.
        def job() -> dict[str, Any]:
            if combined:
                reason = self._combined_supported(loader, mc_version)
                if reason:
                    raise RuntimeError(reason)
            if loader == "fabric" and not loader_version:
                loader_version = modpack_catalog.latest_stable_fabric_loader(mc_version)
            found = self.builds.find_installed(mc_version, loader)
            if found is not None:
                installed_id = found.installed_id
                if not loader_version:
                    loader_version = found.loader_version
            else:
                installed_id = self.service.install_loader(
                    loader, mc_version, loader_version or None, self.reporter
                )
            build = self.builds.create(
                name, mc_version, loader, loader_version, installed_id, data_root=data_root
            )
            if combined:
                helpers = self._install_combined_helpers(
                    loader, mc_version, str(build["id"]), self.reporter
                )
                for warning in helpers.get("warnings") or []:
                    logger.warning("Хелпер сборки %s: %s", build["id"], warning)
                if helpers.get("installed"):
                    build = dict(build, helpers=list(helpers["installed"]))
            return build

        return self._run_task(
            "build", f"Создание сборки · {mc_version}", job
        )

    def _combined_supported(self, loader: str, mc_version: str) -> str:
        """Empty string when the combo can be installed, otherwise the reason."""
        if loader not in ("forgeoptifine", "fabricoptifine"):
            return ""
        base = base_loader(loader)
        try:
            if not mod_loader.get_mod_loader(base).is_minecraft_version_supported(mc_version):
                return f"{LOADER_NAMES.get(base, base)} не поддерживает Minecraft {mc_version}."
        except Exception:
            return f"Не удалось проверить список {LOADER_NAMES.get(base, base)}."
        needs_optifine = loader == "forgeoptifine" or not self._version_at_least(
            mc_version, (1, 20, 5)
        )
        if needs_optifine:
            try:
                stable = [
                    entry for entry in optifine.versions_for(mc_version)
                    if not entry.get("preview")
                ]
            except Exception:
                return "Не удалось проверить список OptiFine."
            if not stable:
                return f"Стабильный OptiFine для Minecraft {mc_version} ещё не вышел."
        return ""

    def _install_combined_helpers(
        self, loader: str, mc_version: str, build_id: str, reporter: ProgressReporter
    ) -> dict[str, Any]:
        """Drop the OptiFine-side helper mods into a combined build's mods dir."""
        installed: list[str] = []
        warnings: list[str] = []
        if loader == "forgeoptifine":
            reporter.set_status("OptiFine: подбор сборки…")
            entry = optifine.resolve(mc_version)
            reporter.set_status(f"OptiFine {entry.get('label') or entry.get('id')}: скачивание…")
            path = optifine.download_installer(
                entry, self.builds.mods_dir(build_id, "mod")
            )
            installed.append(path.name)
            reporter.set_status(f"Forge + OptiFine: добавлен {path.name}")
            return {"installed": installed, "warnings": warnings}

        # Fabric + OptiFine: on 1.20.5+ Sodium + Iris replace OptiFine; older
        # versions load OptiFine through OptiFabric, and Sodium/Iris conflict
        # with OptiFine there, so they must stay out of that profile.
        legacy = not self._version_at_least(mc_version, (1, 20, 5))
        if legacy:
            slugs = ["fabric-api", "optifabric"]
            required = {"fabric-api", "optifabric"}
        else:
            slugs = ["fabric-api", "sodium", "iris", "zoomify"]
            required = {"fabric-api"}
        for slug in slugs:
            try:
                reporter.set_status(f"Хелпер {slug}: поиск версии…")
                picked = self._pick_modrinth_version(slug, "fabric", mc_version, "mod")
                if picked is None:
                    if slug in required:
                        warnings.append(f"{slug}: нет сборки для {mc_version}")
                    continue
                file = picked["file"]
                reporter.set_status(f"Хелпер {slug}: скачивание…")
                name = self._download_mod_file(
                    build_id, "mod", str(file.get("url")), str(file.get("filename"))
                )
                installed.append(name)
            except Exception as exc:
                logger.warning("Хелпер %s не установлен: %s", slug, exc)
                if slug in required:
                    warnings.append(f"{slug}: {exc}")
        if legacy:
            try:
                entry = optifine.resolve(mc_version)
                reporter.set_status(f"OptiFine {entry.get('label') or entry.get('id')}: скачивание…")
                path = optifine.download_installer(
                    entry, self.builds.mods_dir(build_id, "mod")
                )
                installed.append(path.name)
            except Exception as exc:
                logger.warning("OptiFine для %s не скачан: %s", mc_version, exc)
                warnings.append(f"optifine: {exc}")
        summary = ", ".join(installed[:4]) if installed else "нет файлов"
        reporter.set_status(f"Fabric + OptiFine: добавлено {len(installed)} — {summary}")
        return {"installed": installed, "warnings": warnings}

    @staticmethod
    def _version_at_least(mc_version: str, reference: tuple[int, int, int]) -> bool:
        parts: list[int] = []
        for chunk in re.split(r"[.\-+]+", (mc_version or "").strip()):
            if chunk.isdigit():
                parts.append(int(chunk))
            else:
                break
        while len(parts) < 3:
            parts.append(0)
        return tuple(parts[:3]) >= reference

    def set_active_build(self, build_id: str) -> dict[str, Any]:
        build_id = (build_id or "").strip()
        if not build_id:
            return self._fail("Не указан ID сборки.")
        build = self.builds.get(build_id)
        if not build:
            return self._fail("Сборка не найдена.")
        if not self.builds.activate_content(build_id):
            # Junctions need no elevation any more and the copy fallback is
            # best effort: switching builds must stay possible regardless.
            logger.warning("Контент сборки %s опубликован частично", build_id)
        self.builds.set_active(build_id)
        profile = self.builds.installed_profile(build)
        if profile:
            self._set_profile(profile, preferred_build_id=build_id)
        else:
            self._selected_profile = InstalledProfile.from_dict(self.config.selected_profile)
            self._save()
        self._set_status("Сборка выбрана", build["name"], "success")
        return self._ok(build=build, active_id=build_id, profile=self._profile_dict(self._selected_profile))

    def delete_build(self, build_id: str, remove_version: bool = False) -> dict[str, Any]:
        build_id = (build_id or "").strip()
        if not build_id:
            return self._fail("Не указан ID сборки.")
        build = self.builds.get(build_id)
        if not build:
            return self._fail("Сборка не найдена.")
        installed_id = str(build.get("installed_id") or "")
        if remove_version and (self._busy or self._game_running):
            return self._fail(self._busy_message())
        was_active = self.config.active_build_id == build_id
        if not self.builds.delete(build_id):
            return self._fail("Сборка не найдена.")
        self._repair_active_build(was_active)
        version_removed = ""
        version_note = ""
        if remove_version and installed_id:
            if self.builds_using(installed_id):
                version_note = "Версия используется другими сборками и осталась на диске."
            else:
                result = self.uninstall_version(installed_id, remove_builds=False)
                if result.get("ok"):
                    version_removed = str(result.get("removed_version") or "")
                else:
                    version_note = str(result.get("message") or "")
        self._emit("builds", True, "", {})
        return self._ok(
            active_id=self.config.active_build_id,
            profile=self._profile_dict(self._selected_profile),
            removed_version=version_removed,
            version_note=version_note,
        )

    def builds_using(self, installed_id: str) -> list[dict[str, Any]]:
        return self.builds.builds_using(installed_id)

    def _repair_active_build(self, was_active: bool) -> None:
        if not was_active:
            return
        active = self.builds.active()
        if not active:
            return
        self.config.active_build_id = active["id"]
        self.builds.sync_selected(active)
        self._save()
        self.builds.activate_content(str(active["id"]))
        profile = self.builds.installed_profile(active)
        if profile:
            self._set_profile(profile)

    def _version_plan(self, installed_id: str) -> dict[str, Any]:
        """Everything that a version delete would take away, for the confirm dialog."""
        profile = None
        try:
            profile = self.service.profile_from_installed(installed_id)
        except Exception:
            logger.debug("Профиль %s не читается", installed_id, exc_info=True)
        mc_version = str(getattr(profile, "mc_version", "") or "")
        base_version = str(getattr(profile, "base_version", "") or "")
        loader = str(getattr(profile, "loader", "") or "vanilla")
        builds = self.builds.builds_using(installed_id, mc_version, loader)
        dependents = [
            other for other in self.service.dependent_versions(installed_id)
        ]
        base_orphan = False
        if base_version and base_version != installed_id:
            still_used = any(
                (item.base_version or "") == base_version and item.installed_id != installed_id
                for item in self.service.installed_profiles()
            )
            base_orphan = not still_used and not self.builds.builds_using(
                base_version, base_version, "vanilla"
            )
        return {
            "installed_id": installed_id,
            "label": str(getattr(profile, "label", "") or installed_id),
            "mc_version": mc_version,
            "loader": loader,
            "loader_name": LOADER_NAMES.get(loader, loader.title()),
            "base_version": base_version,
            "base_orphan": base_orphan,
            "builds": builds,
            "dependents": dependents,
        }

    def preview_version_removal(self, installed_id: str) -> dict[str, Any]:
        installed_id = (installed_id or "").strip()
        if not installed_id:
            return self._fail("Не указана версия.")
        if not self.service.is_installed(installed_id):
            return self._fail(f"Версия {installed_id} не установлена.")
        return self._ok(**self._version_plan(installed_id))

    def uninstall_version(self, installed_id: str, remove_builds: bool = False) -> dict[str, Any]:
        installed_id = (installed_id or "").strip()
        if not installed_id:
            return self._fail("Не указана версия.")
        if self._busy or self._game_running:
            return self._fail(self._busy_message())
        if not self.service.is_installed(installed_id):
            return self._fail(f"Версия {installed_id} не установлена.")
        plan = self._version_plan(installed_id)
        blocked = [str(item.get("name") or "") for item in plan["builds"]]
        blocked += [str(item) for item in plan["dependents"]]
        if blocked and not remove_builds:
            return self._fail(
                "С этой версией связаны: " + ", ".join(blocked) + ". Подтвердите их удаление."
            )
        removed_builds: list[str] = []
        was_active = any(
            str(item.get("id") or "") == self.config.active_build_id
            for item in plan["builds"]
        )
        for item in plan["builds"]:
            if self.builds.delete(str(item.get("id") or "")):
                removed_builds.append(str(item.get("name") or ""))
        if plan["builds"]:
            self._repair_active_build(was_active)
        try:
            for dependent in plan["dependents"]:
                self.service.uninstall_version(dependent)
            self.service.uninstall_version(installed_id)
        except Exception as exc:
            return self._fail(friendly_error(exc))
        removed = [*plan["dependents"], installed_id]
        if plan["base_orphan"]:
            try:
                self.service.uninstall_version(plan["base_version"])
                removed.append(plan["base_version"])
            except Exception:
                logger.warning("Базовая версия %s не удалена", plan["base_version"])
        self._refresh_profiles()
        remaining = self.builds.active()
        if remaining:
            profile = self.builds.installed_profile(remaining)
            if profile:
                self._set_profile(profile)
        self._emit("versions", True, "", {})
        self._emit("builds", True, "", {})
        return self._ok(
            removed_version=installed_id,
            removed=removed,
            removed_builds=removed_builds,
            active_id=self.config.active_build_id,
            profile=self._profile_dict(self._selected_profile),
        )

    def update_build(
        self,
        build_id: str,
        name: str = "",
        mc_version: str = "",
        loader: str = "",
        loader_version: str = "",
    ) -> dict[str, Any]:
        build_id = (build_id or "").strip()
        build = self.builds.get(build_id)
        if not build:
            return self._fail("Сборка не найдена.")
        loader = (loader or "").strip().lower()
        fields: dict[str, Any] = {}
        if (name or "").strip():
            fields["name"] = name
        if (mc_version or "").strip():
            fields["mc_version"] = mc_version.strip()
        if loader:
            if loader not in LOADERS:
                return self._fail("Неизвестное ядро.")
            fields["loader"] = loader
        if (loader_version or "").strip():
            fields["loader_version"] = loader_version.strip()
        if not fields:
            return self._fail("Нет изменений для сборки.")
        updated = self.builds.update(build_id, **fields)
        if not updated:
            return self._fail("Сборка не найдена.")
        profile = self.builds.installed_profile(updated)
        if self.config.active_build_id == build_id:
            self.builds.sync_selected(updated)
            if profile:
                self._set_profile(profile, preferred_build_id=build_id)
            else:
                self._selected_profile = InstalledProfile.from_dict(self.config.selected_profile)
                self._save()
        self._set_status("Сборка обновлена", updated["name"], "success")
        self._emit("builds", True, f"Сборка «{updated['name']}» обновлена", {})
        # Новое ядро/версия не установлены — ставим в фоне.
        if (
            profile is None
            and not self._busy
            and not self._game_running
        ):
            loader = updated.get("loader", "vanilla")
            base = str(updated.get("mc_version") or "")
            wanted = str(updated.get("loader_version") or "").strip() or None
            if loader == "vanilla":
                self._run_task(
                    "install", f"Minecraft {base}",
                    lambda: self.service.install_vanilla(base, self.reporter),
                )
            elif loader in LOADERS and loader != "vanilla":
                combined = base_loader(loader) != loader

                def job() -> tuple[str, str, str]:
                    if combined:
                        reason = self._combined_supported(loader, base)
                        if reason:
                            raise RuntimeError(reason)
                    installed_id = self.service.install_loader(loader, base, wanted, self.reporter)
                    if combined:
                        self._install_combined_helpers(
                            loader, base, str(updated.get("id") or ""), self.reporter
                        )
                    return installed_id, base_loader(loader), base

                self._run_task(
                    "loader", f"{LOADER_NAMES.get(loader, loader.title())} · Minecraft {base}", job
                )
        updated["installed"] = profile is not None
        return self._ok(
            build=updated,
            active_id=self.config.active_build_id,
            profile=self._profile_dict(self._selected_profile),
        )

    def set_build_cover(self, build_id: str) -> dict[str, Any]:
        build_id = (build_id or "").strip()
        build = self.builds.get(build_id)
        if not build:
            return self._fail("Сборка не найдена.")
        path = _open_file_dialog(
            "Выберите обложку сборки",
            (("Изображения", "*.png;*.jpg;*.jpeg;*.webp"), ("Все файлы", "*.*")),
        )
        if not path:
            return self._fail("Обложка не выбрана.")
        cover_url = self.builds.set_cover(build_id, path)
        if not cover_url:
            return self._fail("Не удалось установить обложку.")
        self._emit("builds", True, "Обложка обновлена", {})
        return self._ok(cover=cover_url)

    def activate_mods(self, build_id: str) -> dict[str, Any]:
        build_id = (build_id or "").strip()
        if not build_id:
            return self._fail("Не указан ID сборки.")
        if self.builds.get(build_id) is None:
            return self._fail("Сборка не найдена.")
        if self.config.active_build_id != build_id:
            return self._fail("Сначала выберите эту сборку.")
        ok = self.builds.activate_content(build_id)
        if not ok:
            logger.warning("Контент сборки %s опубликован частично", build_id)
        return self._ok(
            mods_dir=str(self.builds.mods_dir(build_id)),
            partial=not ok,
        )

    def get_build_content_summary(self, build_id: str) -> dict[str, Any]:
        """Точные счётчики контента сборки в её изолированных папках."""
        build_id = (build_id or "").strip()
        if not build_id:
            return self._fail("Не указан ID сборки.")
        if self.builds.get(build_id) is None:
            return self._fail("Сборка не найдена.")
        summary: dict[str, Any] = {}
        for content_type, folder in CONTENT_DIRS.items():
            directory = self.builds.mods_dir(build_id, content_type)
            total = enabled = disabled = 0
            size = 0
            try:
                entries = sorted(directory.iterdir(), key=lambda p: p.name.lower())
            except OSError:
                entries = []
            for path in entries:
                if not path.is_file():
                    continue
                lower = path.name.lower()
                is_disabled = lower.endswith(".disabled")
                if is_disabled:
                    lower = lower[: -len(".disabled")]
                if not lower.endswith(CONTENT_SUFFIXES[content_type]):
                    continue
                total += 1
                size += path.stat().st_size
                if is_disabled:
                    disabled += 1
                else:
                    enabled += 1
            summary[content_type] = {
                "total": total,
                "enabled": enabled,
                "disabled": disabled,
                "size": size,
                "path": f"profiles\\{build_id}\\{folder}",
            }
        return self._ok(
            build_id=build_id,
            summary=summary,
            is_active=self.config.active_build_id == build_id,
        )

    def get_home_stats(self) -> dict[str, Any]:
        builds = self.builds.with_state()
        total_playtime = max(
            self.config.total_playtime_seconds,
            sum(int(b.get("playtime") or 0) for b in builds),
        )
        return self._ok(total_builds=len(builds), total_playtime=total_playtime)

    # ------------------------------------------------------------------- play

    def _launch_blocked(self) -> str:
        """Busy message, except when the running task is a cancelable download."""
        if self._game_running:
            return self._busy_message()
        if self._busy and self._task not in self.CANCELLABLE_TASKS:
            return self._busy_message()
        return ""

    def play(self) -> dict[str, Any]:
        blocked = self._launch_blocked()
        if blocked:
            return self._fail(blocked)
        profile = self._selected_profile
        if not profile or (not profile.installed_id and not profile.mc_version):
            return self._fail("Сначала выберите версию Minecraft на странице «Версии».")
        nickname = self.config.nickname
        valid, message = validate_nickname(nickname)
        if not valid:
            return self._fail(message)
        self._last_launch_server = ""
        label = f"Запуск Minecraft {profile.mc_version or profile.installed_id}"
        return self._run_task("launch", label, lambda: self._launch_job(profile, nickname, "", None))

    def connect_friend(self, friend_id: str) -> dict[str, Any]:
        blocked = self._launch_blocked()
        if blocked:
            return self._fail(blocked)
        snapshot = self._friends_snapshot
        friend = None
        if snapshot:
            for item in snapshot.friends:
                if item.id == friend_id:
                    friend = item
                    break
        if friend is None:
            return self._fail("Друг не найден. Обновите список.")
        if not friend.can_join:
            return self._fail(
                f"{friend.nickname} сейчас не создал сервер или туннель уже закрыт."
            )
        version = friend.join_version
        if not version:
            return self._fail("Не удалось определить версию сервера друга.")
        if self.service.is_installed(version):
            profile = self.service.profile_from_installed(version)
        else:
            profile = InstalledProfile(
                installed_id=version,
                mc_version=version,
                loader="vanilla",
                label=version,
            )
        nickname = self.config.nickname
        valid, message = validate_nickname(nickname)
        if not valid:
            return self._fail(message)
        self._last_launch_server = f"{friend.server_address}:{friend.server_port}"
        label = f"Подключение к {friend.server_address}:{friend.server_port}"
        return self._run_task(
            "launch",
            label,
            lambda: self._launch_job(
                profile, nickname, friend.server_address, friend.server_port
            ),
        )

    def _launch_job(
        self,
        profile: InstalledProfile,
        nickname: str,
        server_host: str,
        server_port: int | None,
    ) -> tuple[InstalledProfile, Any, Path]:
        active = self.builds.active()
        if active is not None and not self.builds.activate_content(str(active["id"])):
            # Publishing content is best effort (junction or plain copy): a
            # problem here must never stop the game from starting.
            logger.warning("Контент сборки %s опубликован частично", active["id"])
        upgraded_from = (profile.loader_version or "", profile.installed_id)
        prepared = self.service.prepare_profile(profile, self.reporter)
        if active is not None and (prepared.loader_version, prepared.installed_id) != upgraded_from:
            try:
                self.builds.update(
                    str(active["id"]),
                    loader_version=prepared.loader_version,
                    installed_id=prepared.installed_id,
                )
                logger.info(
                    "Сборка %s: Fabric Loader обновлён до %s",
                    active["id"],
                    prepared.loader_version,
                )
            except Exception:
                logger.warning("Не удалось сохранить обновлённый Fabric Loader", exc_info=True)
        java = self.service.ensure_java(
            prepared.mc_version or prepared.installed_id, self.reporter
        )
        agent = ""
        prefetched = ""
        if self.config.skins_enabled:
            if getattr(self, "_skin_server", None) is not None:
                try:
                    self._skin_server.stop()
                except Exception:
                    logger.debug("Не удалось остановить старый скин-сервер", exc_info=True)
                self._skin_server = None
            agent, self._skin_server = build_javaagent(
                self.config, self.friends, self.skins_service
            )
            prefetched = authlib_prefetched_property(self._skin_server)
            if agent:
                logger.info("Скины в игре: javaagent готов%s", " (prefetched)" if prefetched else "")
            else:
                logger.warning("Скины в игре отключены: не удалось поднять Yggdrasil-сервер")
        command = self.service.build_command(
            prepared,
            nickname,
            self.config.ram_mb,
            java,
            server=server_host,
            server_port=server_port,
            javaagent=agent,
            extra_jvm=[prefetched] if prefetched else None,
        )
        process, log_path = self.service.spawn_game(
            command, self._on_game_output, self._on_game_exit
        )
        return prepared, process, log_path

    def _on_game_output(self, line: str) -> None:
        with self._game_lock:
            self._latest_game_line = line

    def _on_game_exit(self, code: int) -> None:
        try:
            with self._lock:
                self._game_running = False
                self._game_process = None
            with self._game_lock:
                self._latest_game_line = ""
            if code == 0:
                self._set_status("Игра завершена", "Minecraft закрылся штатно.", "success")
                self._emit("game_exit", True, "Minecraft закрылся", {"code": code})
            else:
                self._set_status(
                    "Игра завершилась с ошибкой",
                    f"Код выхода: {code}. Откройте лог в настройках.",
                    "error",
                )
                self._emit("game_exit", False, f"Код выхода: {code}", {"code": code})
            self._refresh_friends_async(force=True)
            if self._window is not None and not self._closing:
                try:
                    self._window.restore()
                except Exception:
                    logger.debug("Не удалось восстановить окно", exc_info=True)
        finally:
            # Credit the session even if the UI side above failed.
            try:
                self._finish_play_session()
            except Exception:
                logger.exception("Не удалось учесть время игры")

    # ------------------------------------------------------- playtime sessions

    def _begin_play_session(self) -> None:
        active = self.builds.active()
        build_id = str(active.get("id") or "") if active else ""
        now = time.monotonic()
        session: dict[str, Any] = {
            "start": now,
            "mark": now,
            "credited": 0,
            "build_id": build_id,
            "name": str(active.get("name") or "") if active else "",
            "stop": threading.Event(),
        }
        with self._lock:
            self._play_session = session
        logger.info("Сессия игры начата: сборка %s", build_id or "—")

        def ticker() -> None:
            stop = session["stop"]
            while not stop.wait(20):
                with self._lock:
                    current = self._play_session
                if current is not session:
                    return
                elapsed = time.monotonic() - float(session["mark"])
                if elapsed >= 60:
                    whole = int(elapsed // 60) * 60
                    session["mark"] = float(session["mark"]) + whole
                    self._credit_playtime(session, whole, final=False)

        threading.Thread(target=ticker, name="nova-playtime", daemon=True).start()

    def _credit_playtime(self, session: dict[str, Any], seconds: int, final: bool) -> None:
        seconds = int(seconds)
        if seconds <= 0:
            return
        session["credited"] = int(session.get("credited") or 0) + seconds
        build_id = str(session.get("build_id") or "")
        if build_id:
            self.builds.add_playtime(build_id, seconds)
        self.config.total_playtime_seconds = self.config.total_playtime_seconds + seconds
        self._save()
        build = self.builds.get(build_id) if build_id else None
        total = max(
            self.config.total_playtime_seconds,
            sum(int(item.get("playtime") or 0) for item in self.builds.list()),
        )
        minutes = int(session.get("credited") or 0) // 60
        message = ""
        if final and int(session.get("credited") or 0) >= 60:
            message = f"Наиграно {minutes} мин"
        self._emit(
            "playtime",
            True,
            message,
            {
                "final": bool(final),
                "build_id": build_id,
                "build_playtime": int(build.get("playtime") or 0) if build else 0,
                "total_playtime": total,
                "session_seconds": int(session.get("credited") or 0),
            },
        )

    def _finish_play_session(self) -> None:
        with self._lock:
            session = self._play_session
            self._play_session = None
        if not session:
            return
        session["stop"].set()
        elapsed = int(time.monotonic() - float(session["start"]))
        if elapsed > 20:
            # Round a real session up to at least one full minute.
            target = max(60, elapsed)
            extra = target - int(session.get("credited") or 0)
            if extra > 0:
                self._credit_playtime(session, extra, final=True)
            else:
                self._emit(
                    "playtime",
                    True,
                    "",
                    {
                        "final": True,
                        "build_id": str(session.get("build_id") or ""),
                        "total_playtime": self.config.total_playtime_seconds,
                        "session_seconds": int(session.get("credited") or 0),
                    },
                )
        logger.info(
            "Сессия игры завершена: %s с, зачтено %s с",
            elapsed,
            int(session.get("credited") or 0),
        )

    def install_java(self) -> dict[str, Any]:
        if self._busy or self._game_running:
            return self._fail(self._busy_message())
        profile = self._selected_profile
        base = profile.mc_version if profile else ""
        if not base and self.service.catalog.latest_release():
            base = self.service.catalog.latest_release().id
        if not base:
            return self._fail("Сначала выберите версию Minecraft.")
        if not self.service.is_installed(base):
            return self._fail(
                f"Minecraft {base} ещё не установлена. Java скачается автоматически при первом запуске."
            )
        return self._run_task(
            "java", f"Java для Minecraft {base}", lambda: self.service.ensure_java(base, self.reporter)
        )

    # ---------------------------------------------------------------- tasks

    # Tasks that download something and can therefore be interrupted.
    CANCELLABLE_TASKS = ("install", "loader", "java", "build", "modpack", "server_start")

    # Tasks shown in the «Загрузки» tab of the Mods page.
    DOWNLOAD_TASK_KINDS = ("install", "loader", "java", "build", "modpack", "content")
    MAX_DOWNLOAD_ENTRIES = 24

    def _download_begin(self, kind: str, label: str) -> dict[str, Any]:
        self._download_seq += 1
        entry: dict[str, Any] = {
            "id": self._download_seq,
            "kind": kind,
            "label": label,
            "stage": "Подготовка…",
            "percent": 0.0,
            "current": 0,
            "maximum": 0,
            "state": "active",
            "message": "",
            "started_at": time.time(),
            "finished_at": 0.0,
        }
        with self._download_lock:
            self._downloads.insert(0, entry)
            del self._downloads[self.MAX_DOWNLOAD_ENTRIES:]
        return entry

    def _download_active(self) -> dict[str, Any] | None:
        with self._download_lock:
            for entry in self._downloads:
                if entry.get("state") == "active":
                    return entry
        return None

    def _download_sync(self) -> None:
        """Mirror the shared reporter into the download that is running now."""
        if self._download_active() is None:
            return
        stage, percent, current, maximum = self.reporter.snapshot()
        entry = self._download_active()
        if entry is None:
            return
        with self._download_lock:
            entry["stage"] = stage
            entry["percent"] = percent
            entry["current"] = current
            entry["maximum"] = maximum

    def _download_finish(self, state: str, message: str = "") -> None:
        self._download_sync()
        entry = self._download_active()
        if entry is None:
            return
        with self._download_lock:
            entry["state"] = state
            entry["message"] = message
            entry["finished_at"] = time.time()
            if state == "done":
                entry["percent"] = 1.0

    def _downloads_payload(self) -> list[dict[str, Any]]:
        with self._download_lock:
            return [dict(entry) for entry in self._downloads]

    def _run_task(
        self, kind: str, label: str, job: Callable[[], Any], track: bool = True
    ) -> dict[str, Any]:
        with self._lock:
            previous: threading.Thread | None = None
            supersede = (
                self._busy
                and (kind in self.CANCELLABLE_TASKS or kind == "play")
                and self._task in self.CANCELLABLE_TASKS
            )
            if self._busy and not supersede:
                return self._fail(self._busy_message())
            if supersede:
                previous = self._task_thread
                self.reporter.request_cancel()
            self._busy = True
            self._task = kind
        if track and kind in self.DOWNLOAD_TASK_KINDS:
            self._download_begin(kind, label)
        if supersede:
            # Starting another version abandons the download in progress.
            self._set_status("Отмена предыдущей задачи…", label, "busy")
            if previous is not None:
                previous.join(15)
        self.reporter.reset(label)
        self._set_status("Выполняется задача…", label, "busy")

        def worker() -> None:
            try:
                result = job()
            except BaseException as exc:
                logger.exception("Задача %s завершилась ошибкой", kind)
                with self._lock:
                    self._busy = False
                    self._task = ""
                cancelled = isinstance(exc, DownloadCancelled)
                self._download_finish(
                    "cancelled" if cancelled else "error",
                    "Загрузка отменена." if cancelled else friendly_error(exc),
                )
                self._on_task_error(kind, exc)
            else:
                with self._lock:
                    self._busy = False
                    self._task = ""
                self._download_finish("done")
                self._on_task_ok(kind, result)

        thread = threading.Thread(target=worker, name=f"nova-task-{kind}", daemon=True)
        with self._lock:
            self._task_thread = thread
        thread.start()
        return self._ok(started=True)

    def cancel_download(self) -> dict[str, Any]:
        """Abort the running download and release the busy flags at once.

        The flags are cleared here instead of waiting for the worker thread to
        notice: the UI hides the progress bar on the same click, and a late
        worker only reports the already-cancelled download.
        """
        with self._lock:
            content_only = bool(self._mods_busy) and not self._busy
            kind = self._task
            busy = bool(self._busy)
        if not busy and not content_only:
            return self._fail("Сейчас ничего не загружается.")
        if busy and kind not in self.CANCELLABLE_TASKS:
            return self._fail("Эту задачу нельзя отменить.")
        self._content_cancel.set()
        self.reporter.request_cancel()
        if content_only:
            with self._lock:
                self._mods_busy = False
        else:
            with self._lock:
                self._busy = False
                self._task = ""
        self._download_finish("cancelled", "Загрузка отменена.")
        self._set_status("Загрузка отменена", "Можно запустить или установить что-нибудь снова.", "idle")
        self._emit(kind or "content", True, "Загрузка отменена", {"cancelled": True})
        return self._ok(cancel_requested=True, cancelled=True)

    def _on_task_ok(self, kind: str, result: Any) -> None:
        if kind == "install":
            version_id = str(result)
            try:
                profile = self.service.profile_from_installed(version_id)
            except Exception:
                profile = InstalledProfile(
                    installed_id=version_id, mc_version=version_id, loader="vanilla", label=version_id
                )
            self._refresh_profiles()
            self._set_profile(profile)
            self._set_status("Версия установлена", f"Minecraft {version_id} готова к запуску.", "success")
            self._emit("install", True, f"Minecraft {version_id} установлена", {"version": version_id})
            return

        if kind == "loader":
            installed_id, loader, base = result
            try:
                profile = self.service.profile_from_installed(
                    str(installed_id), fallback_base=str(base)
                )
            except Exception:
                profile = InstalledProfile(
                    installed_id=str(installed_id),
                    mc_version=str(base),
                    loader=str(loader),
                    label=str(installed_id),
                )
            self._refresh_profiles()
            self._set_profile(profile)
            self._set_status(
                "Мод-лоадер установлен",
                f"{profile.label or installed_id} готова к запуску.",
                "success",
            )
            self._emit(
                "loader",
                True,
                f"{LOADER_NAMES.get(loader, str(loader).title())} установлен для Minecraft {base}",
                {"installed_id": str(installed_id)},
            )
            return

        if kind == "java":
            path = str(result)
            self._set_status("Java готова", path, "success")
            self._emit("java", True, "Java готова", {"path": path})
            return

        if kind == "modpack":
            payload = result if isinstance(result, dict) else {}
            build = payload.get("build") if isinstance(payload.get("build"), dict) else {}
            build_id = str(build.get("id") or "")
            self._refresh_profiles()
            profile = self.builds.installed_profile(build) if build else None
            if profile:
                self._set_profile(profile)
            if build_id:
                self.builds.set_active(build_id)
                self.builds.activate_content(build_id)
            with self._lock:
                self._mods_busy = False
            title = str(payload.get("title") or build.get("name") or "сборка")
            files = int(payload.get("files") or 0)
            self._set_status(
                "Сборка установлена",
                f"{title}: скачано файлов {files}.",
                "success",
            )
            self._emit(
                "builds",
                True,
                f"Сборка «{title}» установлена",
                {"build_id": build_id, "files": files, "pack": True},
            )
            return

        if kind == "build":
            build = result if isinstance(result, dict) else {}
            self._refresh_profiles()
            profile = self.builds.installed_profile(build)
            if profile:
                self._set_profile(profile)
            self.builds.set_active(str(build.get("id") or ""))
            self.builds.activate_content(str(build.get("id") or ""))
            name = str(build.get("name") or "сборка")
            helpers = [str(item) for item in build.get("helpers") or [] if str(item)]
            if helpers:
                self._set_status(
                    "Сборка создана",
                    f"{name} · добавлено: {', '.join(helpers[:4])}",
                    "success",
                )
            else:
                self._set_status("Сборка создана", name, "success")
            self._emit("builds", True, f"Сборка «{name}» создана", {})
            return

        if kind == "disk":
            payload = result if isinstance(result, dict) else {}
            self._refresh_profiles()
            self._set_profile(self._initial_profile(), save=True)
            drive = str(payload.get("drive") or "")
            files = int(payload.get("files") or 0)
            warnings = [str(item) for item in payload.get("warnings") or []]
            detail = f"Перенесено файлов: {files}. Данные теперь на {payload.get('target') or drive}."
            if warnings:
                detail += " Часть старых файлов занята и оставлена на прежнем диске."
            self._set_status("Данные перенесены", detail, "success")
            self._emit(
                "disk",
                True,
                f"Данные перенесены на диск {drive}",
                {"system": self._system_dict(), "warnings": warnings},
            )
            return

        if kind == "launch":
            profile, process, log_path = result
            self._game_process = process
            self._game_log_path = Path(log_path)
            with self._lock:
                self._game_running = True
            with self._game_lock:
                self._latest_game_line = ""
            self._set_profile(profile)
            self._begin_play_session()
            detail = "Игра работает. Лог можно открыть в разделе «Настройки»."
            if self._last_launch_server:
                detail = (
                    f"Подключение к {self._last_launch_server}. "
                    "Если сервер ещё не готов, Minecraft подождёт в меню."
                )
            self._set_status("Minecraft запущен", detail, "game")
            self._refresh_profiles()
            self._refresh_friends_async(force=True)
            self._emit("launch", True, "Minecraft запущен", {"pid": getattr(process, "pid", 0)})
            if self.config.minimize_on_launch and self._window is not None:
                timer = threading.Timer(1.4, self._minimize_window)
                timer.daemon = True
                timer.start()
            logger.info("Игра запущена. PID=%s, лог=%s", getattr(process, "pid", 0), log_path)
            return

        if kind == "server_start":
            state = result if isinstance(result, ServerState) else self.server.state()
            self._set_status(
                "Сервер готов",
                f"Minecraft {state.version} · {state.public_address}"
                if state.public_address
                else state.message,
                "success",
            )
            self._refresh_friends_async(force=True)
            self._emit("server_start", True, "Сервер готов", {"server": self._server_dict()})
            return

        if kind == "server_stop":
            self._set_status("Сервер остановлен", "Друзья больше не видят публичный адрес.", "idle")
            self._refresh_friends_async(force=True)
            self._emit("server_stop", True, "Сервер остановлен", {"server": self._server_dict()})
            return

    def _on_task_error(self, kind: str, exc: BaseException) -> None:
        if kind == "modpack":
            with self._lock:
                self._mods_busy = False
        if isinstance(exc, DownloadCancelled):
            with self._lock:
                self._task_thread = None
            self._set_status("Отменено", "Загрузка отменена.", "idle")
            self._emit(kind, True, "Загрузка отменена", {"cancelled": True})
            return
        message = friendly_error(exc)
        self._set_status("Ошибка", message, "error")
        if kind in ("server_start", "server_stop"):
            try:
                self.server.stop(graceful=False)
            except Exception:
                logger.exception("Не удалось остановить сервер после ошибки")
            self._refresh_friends_async(force=True)
        self._emit(kind, False, message, {"details": error_details(exc)})

    def _minimize_window(self) -> None:
        if self._closing or self._window is None:
            return
        try:
            self._window.minimize()
        except Exception:
            logger.debug("Не удалось свернуть окно", exc_info=True)

    # ---------------------------------------------------------------- friends

    def _friend_dict(self, friend: Friend) -> dict[str, Any]:
        return {
            "id": friend.id,
            "nickname": friend.nickname,
            "status": friend.status,
            "status_label": friend.status_label,
            "is_online": friend.is_online,
            "can_join": friend.can_join,
            "game_version": friend.game_version,
            "server_address": friend.server_address,
            "server_port": friend.server_port,
            "server_version": friend.server_version,
            "friend_code": friend.friend_code,
            "avatar_url": friend.avatar_url,
            "last_seen": friend.last_seen,
        }

    def _user_dict(self, user: UserSearchResult) -> dict[str, Any]:
        return {
            "id": user.id,
            "nickname": user.nickname,
            "friend_code": user.friend_code,
            "status": user.status,
            "is_friend": user.is_friend,
            "request_sent": user.request_sent,
            "request_incoming": user.request_incoming,
        }

    def _friends_dict_locked(self) -> dict[str, Any]:
        friends: list[dict[str, Any]] = []
        requests: list[dict[str, Any]] = []
        if self._friends_snapshot is not None:
            friends = [self._friend_dict(item) for item in self._friends_snapshot.friends]
            requests = [
                {
                    "id": item.id,
                    "nickname": item.nickname,
                    "friend_code": item.friend_code,
                    "created_at": item.created_at,
                }
                for item in self._friends_snapshot.requests
            ]
        return {
            "configured": self.friends.configured,
            "nickname": self.config.nickname,
            "code": self.friends.friend_code,
            "friends": friends,
            "requests": requests,
            "error": self._friends_error,
            "refreshing": bool(self._friends_refreshing),
            "search": list(self._friend_search),
            "search_error": self._friend_search_error,
            "identity": {
                "url": self.config.supabase_url,
                "key": self.config.supabase_anon_key,
            },
            "security": self._security_dict_locked(),
        }

    def _security_dict_locked(self) -> dict[str, Any]:
        identity = self.friends.identity
        return {
            "linked": bool(identity.get("auth_user_id")),
            "email": str(identity.get("auth_email") or ""),
            "recovery_saved": bool(identity.get("recovery_saved")),
            "nickname": self.config.nickname,
            "code": self.friends.friend_code,
            "configured": self.friends.configured,
        }

    def get_account_security(self) -> dict[str, Any]:
        with self._lock:
            return self._ok(**self._security_dict_locked())

    def _identity_dict(self) -> dict[str, Any]:
        identity = self.friends.identity
        return {
            "profile_id": str(identity.get("id") or ""),
            "has_secret": bool(identity.get("secret")),
            "linked": bool(identity.get("auth_user_id")),
            "recovery_saved": bool(identity.get("recovery_saved")),
            "code": self.friends.friend_code,
        }

    def _auth_fail(self, exc: FriendsError) -> dict[str, Any]:
        data: dict[str, Any] = {}
        code = str(getattr(exc, "code", "") or "")
        nickname = str(getattr(exc, "nickname", "") or "")
        if code:
            data["error_code"] = code
        if nickname:
            data["nickname"] = nickname
        return self._fail(str(exc), **data)

    # Cloud appearance is uploaded debounced from skin/theme changes.
    def _push_appearance_sync(self) -> None:
        if not self.friends.configured:
            return
        try:
            with self._lock:
                applied = dict(self.config.applied_skin)
                theme = self._theme_payload()
            skin_base64 = ""
            own = self.skins_service.own_skin()
            if own and own.png:
                skin_base64 = base64.b64encode(own.png).decode("ascii")
            self.auth.save_appearance(
                applied,
                str(theme.get("name") or "dark"),
                theme.get("colors") if isinstance(theme.get("colors"), dict) else {},
                skin_base64,
            )
        except Exception:
            logger.debug("Не удалось сохранить скин и тему в облаке", exc_info=True)

    def _push_appearance_async(self) -> None:
        if not self.friends.configured:
            return
        with self._lock:
            if self._appearance_timer is not None:
                try:
                    self._appearance_timer.cancel()
                except Exception:
                    pass
            timer = threading.Timer(2.5, self._push_appearance_sync)
            timer.daemon = True
            self._appearance_timer = timer
        timer.start()

    def _apply_cloud_appearance(self, result: dict[str, Any]) -> None:
        cloud_avatar = str(result.get("avatar_url") or "").strip()
        if cloud_avatar and cloud_avatar != self.config.custom_avatar:
            with self._lock:
                self.config.custom_avatar = cloud_avatar
            self._save()
        skin_id = str(result.get("skin_id") or "").strip()
        encoded = str(result.get("skin_base64") or "")
        if not skin_id or not encoded:
            return
        nickname = self.config.nickname
        model = "slim" if str(result.get("skin_model") or "").lower() == "slim" else "classic"
        try:
            png = base64.b64decode(encoded)
        except Exception:
            logger.debug("Облачный скин повреждён", exc_info=True)
            return
        restored = store_cached_skin(skin_id, nickname, model, png)
        own = self.skins_service.restore_own(nickname, png, model)
        if not restored and not own:
            return
        with self._lock:
            applied = dict(self.config.applied_skin)
            applied["id"] = restored.id if restored else skin_id
            applied["name"] = str(result.get("skin_name") or applied.get("name") or nickname)
            applied["nickname"] = nickname
            applied["model"] = model
            self.config.applied_skin = applied
            if restored and restored.id.lower().startswith("local_"):
                self.config.add_skin_to_general(restored.id)
        self._save()

    def _after_account_change(self, message: str, result: dict[str, Any]) -> dict[str, Any]:
        self._apply_cloud_appearance(result)
        with self._lock:
            self._friends_snapshot = None
            self._friends_error = ""
        self._refresh_friends_async(force=True)
        self._push_appearance_async()
        mode = str(result.get("mode") or "")
        payload = {
            "nickname": self.config.nickname,
            "history": self.config.nickname_history,
            "bound": self.config.account_nicknames,
            "avatar": self._avatar_data_url(),
            "code": result.get("code") or self.friends.friend_code,
            "email": result.get("email") or "",
            "mode": mode,
            "profile_id": str(result.get("profile_id") or self.config.friend_identity.get("id", "")),
            "identity": self._identity_dict(),
            "theme": self._theme_payload(),
            "applied_skin": self._applied_skin_dict(),
            "friends_error": "",
        }
        if mode in ("restored", "restored_key", "already"):
            title = "Вы вошли в аккаунт"
        elif mode == "created":
            title = "Аккаунт создан"
        elif mode == "deleted":
            title = "Аккаунт удалён"
        else:
            title = "Аккаунт привязан"
        self._set_status(title, message, "success")
        self._emit("account", True, message, payload)
        return self._ok(message=message, **payload)

    # ---------------------------------------------------------------- login
    def login_account_google(self) -> dict[str, Any]:
        try:
            token = self.auth.start_google()
            result = self.auth.login_with_token(token, "google")
        except FriendsError as exc:
            return self._auth_fail(exc)
        except Exception as exc:
            logger.exception("Вход через Google не удался")
            return self._fail(friendly_error(exc))
        return self._after_account_change(
            f"Вы вошли как {result.get('nickname') or self.config.nickname}.", result
        )

    def login_email_code(self, email: str, code: str) -> dict[str, Any]:
        try:
            token = self.auth.verify_email_code(email, code)
            result = self.auth.login_with_token(token, "email")
        except FriendsError as exc:
            return self._auth_fail(exc)
        except Exception as exc:
            logger.exception("Вход по e-mail не удался")
            return self._fail(friendly_error(exc))
        return self._after_account_change(
            f"Вы вошли как {result.get('nickname') or self.config.nickname}.", result
        )

    def login_with_recovery_key(self, key: str) -> dict[str, Any]:
        try:
            result = self.auth.restore_by_key(key)
        except FriendsError as exc:
            return self._auth_fail(exc)
        except Exception as exc:
            logger.exception("Вход по резервному ключу не удался")
            return self._fail(friendly_error(exc))
        return self._after_account_change(
            f"Вы вошли как {result.get('nickname') or self.config.nickname}.", result
        )

    # ---------------------------------------------------------------- link
    def send_email_code(self, email: str) -> dict[str, Any]:
        try:
            self.auth.send_email_code(email)
        except FriendsError as exc:
            return self._fail(str(exc))
        except Exception as exc:
            logger.exception("Отправка e-mail кода не удалась")
            return self._fail(friendly_error(exc))
        return self._ok(message="Код отправлен на e-mail. Введите 6 цифр из письма.")

    def link_account_google(self) -> dict[str, Any]:
        try:
            self._push_appearance_sync()
            token = self.auth.start_google()
            result = self.auth.link_with_token(token, "google")
        except FriendsError as exc:
            return self._auth_fail(exc)
        except Exception as exc:
            logger.exception("Привязка Google не удалась")
            return self._fail(friendly_error(exc))
        if str(result.get("mode") or "") == "already":
            message = "Этот Google уже привязан к текущему аккаунту."
        else:
            message = f"Google привязан к аккаунту {result.get('nickname') or self.config.nickname}."
        return self._after_account_change(message, result)

    def link_email_code(self, email: str, code: str) -> dict[str, Any]:
        try:
            self._push_appearance_sync()
            token = self.auth.verify_email_code(email, code)
            result = self.auth.link_with_token(token, "email")
        except FriendsError as exc:
            return self._auth_fail(exc)
        except Exception as exc:
            logger.exception("Привязка e-mail не удалась")
            return self._fail(friendly_error(exc))
        if str(result.get("mode") or "") == "already":
            message = "Этот E-mail уже привязан к текущему аккаунту."
        else:
            message = f"E-mail привязан к аккаунту {result.get('nickname') or self.config.nickname}."
        self._push_appearance_sync()
        return self._after_account_change(message, result)

    # --------------------------------------------------------------- create
    def create_account_simple(self, nickname: str) -> dict[str, Any]:
        try:
            result = self.friends.create_profile(nickname)
        except FriendsError as exc:
            return self._fail(str(exc))
        except Exception as exc:
            logger.exception("Создание аккаунта не удалось")
            return self._fail(friendly_error(exc))
        self._push_appearance_sync()
        return self._after_account_change(
            f"Аккаунт «{result.get('nickname')}» создан. Друзья увидят новый код.", result
        )

    def create_account_google(self, nickname: str) -> dict[str, Any]:
        try:
            token = self.auth.start_google()
            result = self.auth.create_with_token(token, nickname, "google")
        except FriendsError as exc:
            return self._auth_fail(exc)
        except Exception as exc:
            logger.exception("Создание аккаунта через Google не удалось")
            return self._fail(friendly_error(exc))
        self._push_appearance_sync()
        return self._after_account_change(
            f"Аккаунт «{result.get('nickname')}» создан через Google.", result
        )

    def create_account_email(self, nickname: str, email: str, code: str) -> dict[str, Any]:
        try:
            token = self.auth.verify_email_code(email, code)
            result = self.auth.create_with_token(token, nickname, "email")
        except FriendsError as exc:
            return self._auth_fail(exc)
        except Exception as exc:
            logger.exception("Создание аккаунта через e-mail не удалось")
            return self._fail(friendly_error(exc))
        self._push_appearance_sync()
        return self._after_account_change(
            f"Аккаунт «{result.get('nickname')}» создан через E-mail.", result
        )

    def create_recovery_key(self) -> dict[str, Any]:
        try:
            key = self.auth.create_recovery_key()
        except FriendsError as exc:
            return self._fail(str(exc))
        except Exception as exc:
            logger.exception("Создание резервного ключа не удалось")
            return self._fail(friendly_error(exc))
        return self._ok(
            key=key,
            recovery_saved=True,
            message="Резервный ключ создан. Сохраните его в надёжном месте — он показывается один раз.",
        )

    def delete_account(self, nickname: str) -> dict[str, Any]:
        """Remove a saved account and, for the active one, free its nickname in the cloud."""
        name = (nickname or "").strip()
        if not name:
            return self._fail("Не указан аккаунт для удаления.")
        if self._busy or self._game_running:
            return self._fail(self._busy_message())
        current = str(self.config.nickname or "").strip()
        is_current = name.lower() == current.lower()
        binding = dict(self.config.friend_identity) if is_current else self.config.account_identity(name)
        cloud_deleted = False
        cloud_note = ""
        if not binding.get("id"):
            cloud_note = (
                "Лаунчер не хранит облачный профиль этого ника, поэтому он останется занятым."
                if not is_current else ""
            )
        elif self.friends.configured:
            try:
                cloud_deleted = self.friends.delete_profile(name, binding)
            except FriendsError as exc:
                # The cloud row (and therefore the nickname) is still there, so
                # the account must stay in the list for a retry.
                return self._auth_fail(exc)
            except Exception as exc:
                logger.exception("Удаление облачного профиля не удалось")
                return self._fail(friendly_error(exc))
        else:
            cloud_note = "Нет связи с Supabase: ник освободится после подключения."
        with self._lock:
            self.config.remove_nickname(name)
            self.config.forget_account(name)
            next_name = ""
            if is_current:
                rest = [n for n in self.config.nickname_history if n.strip()]
                next_name = rest[0] if rest else "Player"
                self.config.nickname = next_name
                self.config.add_nickname(next_name)
                stored = self.config.account_identity(next_name)
                if stored.get("id"):
                    self.config.friend_identity = stored
                else:
                    # A brand new local identity: no left-over secret means the
                    # «Секрет профиля не совпадает» banner cannot come back.
                    self.config.friend_identity = {}
                    # Reading .identity fills the empty slot with a new uuid,
                    # secret and friend code.
                    self.config.friend_identity = self.friends.identity
                self.config.remember_account(next_name, self.config.friend_identity)
                self.config.applied_skin = {}
        self._save()
        if not is_current:
            message = (
                f"Аккаунт «{name}» удалён, его ник освобождён в облаке."
                if cloud_deleted
                else f"Аккаунт «{name}» убран из списка на этом ПК."
            )
            self._set_status("Аккаунт удалён", message, "success")
            payload = {
                "nickname": self.config.nickname,
                "history": self.config.nickname_history,
                "bound": self.config.account_nicknames,
                "avatar": self._avatar_data_url(),
                "mode": "deleted",
                "current": False,
                "cloud_deleted": cloud_deleted,
                "cloud_note": cloud_note,
                "identity": self._identity_dict(),
                "theme": self._theme_payload(),
                "applied_skin": self._applied_skin_dict(),
                "friends_error": "",
            }
            self._emit("account", True, message, payload)
            return self._ok(message=message, **payload)
        result = {
            "mode": "deleted",
            "cloud_deleted": cloud_deleted,
            "cloud_note": cloud_note,
            "switched_to": next_name,
        }
        message = (
            f"Аккаунт «{name}» удалён, ник освобождён."
            if cloud_deleted
            else f"Аккаунт «{name}» удалён из лаунчера."
        )
        if next_name and next_name.lower() != name.lower():
            message = f"{message} Активен аккаунт «{next_name}»."
        elif next_name:
            message = f"{message} Создан чистый «{next_name}»."
        return self._after_account_change(message, result)

    def get_friends(self) -> dict[str, Any]:
        with self._lock:
            return self._ok(friends=self._friends_dict_locked())

    def refresh_friends(self) -> dict[str, Any]:
        if not self.friends.configured:
            return self._fail("Сначала подключите Supabase.")
        self._refresh_friends_async(force=True)
        return self._ok(started=True)

    def _friends_presence(self) -> tuple[str, str, str, int | None, str]:
        state = self.server.state()
        game_version = ""
        if self._game_running and self._selected_profile:
            game_version = self._selected_profile.mc_version or self._selected_profile.installed_id
        if state.running and state.public_address:
            return (
                "hosting",
                state.version or game_version,
                state.public_host,
                state.public_port,
                state.version,
            )
        if self._game_running:
            return ("playing", game_version, "", None, "")
        return ("online", game_version, "", None, "")

    def _refresh_friends_async(self, force: bool = False) -> None:
        if not self.friends.configured:
            return
        with self._lock:
            if self._friends_refreshing:
                return
            self._friends_refreshing = True
        status, game_version, address, port, server_version = self._friends_presence()

        def worker() -> None:
            try:
                snapshot = self.friends.sync(
                    self.config.nickname, status, game_version, address, port, server_version
                )
            except Exception as exc:
                message = str(exc) if isinstance(exc, FriendsError) else friendly_error(exc)
                with self._lock:
                    # The banner only appears after NET_WARN_AFTER consecutive
                    # misses; a short drop should not kick anyone off the list.
                    hidden = self.friends.net_failure and (
                        self.friends.net_failures < FriendsService.NET_WARN_AFTER
                    )
                    self._friends_error = "" if hidden else message
                    self._friends_refreshing = False
                logger.warning("Синхронизация друзей не удалась: %s", message)
            else:
                parked = False
                with self._lock:
                    self._friends_snapshot = snapshot
                    self._friends_error = ""
                    self._friends_synced_at = time.time()
                    self._friends_refreshing = False
                    # Every successful sync proves this PC owns the account:
                    # keep its nickname -> credentials mapping for later switching.
                    parked = self._park_current_account_locked()
                    if parked:
                        try:
                            self.config.save()
                        except OSError:
                            logger.debug("Не удалось сохранить привязку аккаунта", exc_info=True)

        threading.Thread(target=worker, name="nova-friends-sync", daemon=True).start()

    def configure_friends(self, url: str, anon_key: str) -> dict[str, Any]:
        try:
            self.friends.set_credentials(url, anon_key)
        except (FriendsError, OSError) as exc:
            return self._fail(str(exc))
        with self._lock:
            self._friends_error = ""
            self._friends_refreshing = False
        self._refresh_friends_async(force=True)
        return self._ok(message="Supabase подключён.")

    def search_friends(self, query: str) -> dict[str, Any]:
        if not self.friends.configured:
            return self._fail("Сначала подключите Supabase.")
        try:
            users = self.friends.search(query)
        except Exception as exc:
            message = str(exc) if isinstance(exc, FriendsError) else friendly_error(exc)
            with self._lock:
                self._friend_search = []
                self._friend_search_error = message
            return self._fail(message)
        with self._lock:
            self._friend_search = [self._user_dict(user) for user in users]
            self._friend_search_error = ""
        return self._ok(users=list(self._friend_search))

    def send_friend_request(self, user_id: str) -> dict[str, Any]:
        if not self.friends.configured:
            return self._fail("Сначала подключите Supabase.")
        nickname = ""
        for user in self._friend_search:
            if user["id"] == user_id:
                nickname = str(user["nickname"])
                break
        try:
            self.friends.send_request(user_id)
        except Exception as exc:
            message = str(exc) if isinstance(exc, FriendsError) else friendly_error(exc)
            return self._fail(message)
        self._refresh_friends_async(force=True)
        return self._ok(message=f"Заявка для {nickname or 'друга'} отправлена.")

    def respond_friend_request(self, request_id: str, accept: bool) -> dict[str, Any]:
        if not self.friends.configured:
            return self._fail("Сначала подключите Supabase.")
        nickname = ""
        if self._friends_snapshot is not None:
            for item in self._friends_snapshot.requests:
                if item.id == request_id:
                    nickname = item.nickname
                    break
        try:
            self.friends.respond_request(request_id, bool(accept))
        except Exception as exc:
            message = str(exc) if isinstance(exc, FriendsError) else friendly_error(exc)
            return self._fail(message)
        self._refresh_friends_async(force=True)
        if accept:
            return self._ok(message=f"{nickname or 'Друг'} добавлен в друзья.")
        return self._ok(message=f"Заявка от {nickname or 'друга'} отклонена.")

    def remove_friend(self, friend_id: str) -> dict[str, Any]:
        if not self.friends.configured:
            return self._fail("Сначала подключите Supabase.")
        nickname = ""
        if self._friends_snapshot is not None:
            for item in self._friends_snapshot.friends:
                if item.id == friend_id:
                    nickname = item.nickname
                    break
        try:
            self.friends.remove_friend(friend_id)
        except Exception as exc:
            message = str(exc) if isinstance(exc, FriendsError) else friendly_error(exc)
            return self._fail(message)
        self._refresh_friends_async(force=True)
        return self._ok(message=f"{nickname or 'Друг'} удалён из друзей.")

    # ----------------------------------------------------------------- server

    def _server_dict(self) -> dict[str, Any]:
        state = self.server.state()
        settings = dict(self.config.server_settings)
        try:
            lan = [
                {"ip": ip, "label": label}
                for ip, label in self.server.lan_addresses()
            ]
        except Exception:
            lan = []
        return {
            "running": state.running,
            "starting": state.starting,
            "version": state.version,
            "core": state.core,
            "core_label": SERVER_CORE_LABELS.get(state.core, state.core),
            "local_port": state.local_port,
            "public_host": state.public_host,
            "public_port": state.public_port,
            "public_address": state.public_address,
            "message": state.message,
            "error": state.error,
            "log_tail": state.log_tail,
            "directory": state.directory,
            "tunnel": state.tunnel,
            "tunnel_label": state.tunnel_label,
            "playit_claim_url": state.playit_claim_url,
            "playit_linked": state.playit_linked,
            "lan_addresses": lan,
            "settings": settings,
            "cores": [
                {"id": core_id, "label": SERVER_CORE_LABELS[core_id]}
                for core_id in SERVER_CORES
            ],
            "skins_plugin": normalize_core(state.core) in PLUGIN_CORES,
        }

    def get_server_state(self) -> dict[str, Any]:
        return self._ok(server=self._server_dict())

    def get_server_versions(self) -> dict[str, Any]:
        return self._ok(versions=self.service.catalog.release_ids()[:80])

    def set_server_settings(
        self, version: str = "", core: str = "", ram_mb: int = 0, eula: bool | None = None
    ) -> dict[str, Any]:
        values: dict[str, Any] = {}
        if version:
            values["version"] = str(version)
        if core:
            values["core"] = normalize_core(core)
        try:
            if ram_mb:
                values["ram_mb"] = int(ram_mb)
        except (TypeError, ValueError):
            pass
        if eula is not None:
            values["eula"] = bool(eula)
        if values:
            with self._lock:
                self.config.update_server_settings(**values)
            self._save()
        return self._ok(settings=dict(self.config.server_settings))

    def set_server_tuning(
        self, view_distance: int = 0, tunnel_provider: str = ""
    ) -> dict[str, Any]:
        values: dict[str, Any] = {}
        try:
            if view_distance:
                values["view_distance"] = max(5, min(12, int(view_distance)))
        except (TypeError, ValueError):
            pass
        provider = str(tunnel_provider or "").strip().lower()
        if provider in ("auto", "playit", "pinggy", "lan"):
            values["tunnel_provider"] = provider
        if values:
            with self._lock:
                self.config.update_server_settings(**values)
            self._save()
        return self._ok(settings=dict(self.config.server_settings), server=self._server_dict())

    def open_playit_claim(self) -> dict[str, Any]:
        url = self.server.state().playit_claim_url
        if not url:
            return self._fail("Ссылка подтверждения Playit.gg ещё не готова.")
        try:
            webbrowser.open(url)
        except Exception as exc:
            return self._fail(friendly_error(exc))
        return self._ok(url=url)

    def start_server(self, version: str, core: str, ram_mb: int, eula: bool) -> dict[str, Any]:
        if self._busy:
            return self._fail(self._busy_message())
        version = (version or "").strip()
        core = normalize_core(core)
        if not version:
            return self._fail("Выберите версию Minecraft для сервера.")
        if not eula:
            return self._fail("Подтвердите принятие EULA Minecraft.")
        try:
            ram = max(1024, int(ram_mb))
        except (TypeError, ValueError):
            ram = 2048
        with self._lock:
            self.config.update_server_settings(
                version=version, core=core, ram_mb=ram, eula=True
            )
        self._save()
        if self.server.is_running or self.server.state().starting:
            return self._fail("Сервер уже запущен.")
        label = f"Сервер {SERVER_CORE_LABELS.get(core, core)} {version}"
        return self._run_task(
            "server_start", label, lambda: self.server.start(version, core, ram, True, self.reporter)
        )

    def stop_server(self) -> dict[str, Any]:
        if self._busy:
            return self._fail(self._busy_message())
        if not self.server.is_running and not self.server.state().starting:
            return self._fail("Сервер не запущен.")
        return self._run_task(
            "server_stop", "Остановка сервера", lambda: self.server.stop(graceful=True)
        )

    def restart_server_tunnel(self) -> dict[str, Any]:
        """Re-publish a running server on a fresh tunnel address."""
        if self._busy:
            return self._fail(self._busy_message())
        if not self.server.is_running:
            return self._fail("Сервер не запущен.")
        return self._run_task(
            "server_tunnel", "Перезапуск туннеля", lambda: self.server.restart_tunnel()
        )

    def open_server_folder(self) -> dict[str, Any]:
        try:
            self.server.open_directory()
        except Exception as exc:
            return self._fail(friendly_error(exc))
        return self._ok()

    def open_server_mods(self) -> dict[str, Any]:
        settings = self.config.server_settings
        version = str(settings.get("version") or "")
        core = normalize_core(str(settings.get("core") or "vanilla"))
        if not version:
            state = self.server.state()
            version = state.version
        if not version:
            return self._fail("Сначала запустите сервер — папка модов появится после этого.")
        try:
            self.server.open_mods(version, core)
        except Exception as exc:
            return self._fail(friendly_error(exc))
        return self._ok()

    # ------------------------------------------------------------------ skins

    def _load_added_skins(self) -> None:
        added: list[Skin] = []
        for skin_id in reversed(self.config.skin_added):
            skin = self._find_skin(skin_id)
            if skin is not None and all(item.id.lower() != skin.id.lower() for item in added):
                added.append(skin)
        self._added = list(reversed(added))

    def _find_skin(self, skin_id: str) -> Skin | None:
        skin_id = (skin_id or "").strip()
        if not skin_id:
            return None
        for skin in [*self._added, *self._catalog]:
            if skin.id.lower() == skin_id.lower():
                return skin
        cached = cached_skin_by_id(skin_id)
        if cached is not None:
            return cached
        lower = skin_id.lower()
        if lower.startswith("nick_"):
            nickname = skin_id[5:]
            if is_catalog_nick(nickname):
                entry = catalog_entry_for(nickname)
                return Skin(
                    id=skin_id_for_nick(nickname),
                    name=entry.nickname if entry else nickname,
                    nickname=nickname,
                    tags=kind_tags(entry.tags, entry.nickname.lower() in LEGACY_CATALOG_NICKS, entry.nickname) if entry else (),
                )
        if lower.startswith("local_"):
            return Skin(id=skin_id, name="Мой скин", source="local")
        return None

    def _all_items(self) -> list[Skin]:
        result: list[Skin] = []
        seen: set[str] = set()
        for skin in [*self._added, *self._catalog]:
            key = skin.id.lower()
            if key in seen or key in self._broken_skins:
                continue
            if skin.nickname and not is_catalog_nick(skin.nickname):
                continue
            seen.add(key)
            result.append(skin)
        return result

    def _favorite_items(self) -> list[Skin]:
        items: list[Skin] = []
        seen: set[str] = set()
        for skin_id in self.config.skin_favorites:
            skin = self._find_skin(skin_id)
            if skin is None or skin.id.lower() in seen:
                continue
            seen.add(skin.id.lower())
            items.append(skin)
        return items

    def _items_for_category(self, category: str, query: str) -> list[Skin]:
        query = (query or "").strip().lower()
        if category == "Избранное":
            items = self._favorite_items()
        else:
            items = self._all_items()
            tag = dict(CATEGORIES).get(category)
            if tag:
                items = [skin for skin in items if tag in skin.tags]
        if query:
            items = [skin for skin in items if self._matches_query(skin, query)]
        return items

    @staticmethod
    def _matches_query(skin: Skin, query: str) -> bool:
        values = [skin.name.lower(), skin.nickname.lower(), *skin.tags]
        for tag in skin.tags:
            values.extend(CATEGORY_KEYWORDS.get(tag, ()))
        return any(query in value for value in values)

    def _head(self, skin: Skin, size: int = 64, kind: str = "head") -> str:
        if not skin.png:
            return ""
        digest = hashlib.sha1(skin.png).hexdigest()[:16]
        key = (skin.id, kind, size, digest)
        with self._skin_lock:
            cached = self._head_cache.get(key)
        if cached is not None:
            return cached
        # "v3" = полный второй слой + NEAREST-гранцы; менять при правках рендера,
        # иначе каталог переиспользует старые плоские превью.
        cache_name = f"{size}-{digest}" if kind == "head" else f"{kind}-{size}-v3-{digest}"
        cache_path = (
            SKINS_CACHE_DIR
            / "heads"
            / f"{hashlib.sha1(skin.id.encode('utf-8')).hexdigest()[:20]}-{cache_name}.png"
        )
        try:
            data = cache_path.read_bytes()
            if data.startswith(b"\x89PNG\r\n\x1a\n") and 64 <= len(data) <= 1024 * 1024:
                url = "data:image/png;base64," + base64.b64encode(data).decode("ascii")
                with self._skin_lock:
                    self._head_cache[key] = url
                return url
        except OSError:
            pass
        try:
            if kind == "full":
                image = render_skin(
                    skin.png,
                    "slim" if skin.model == "slim" else "classic",
                    0.42,
                    size,
                    int(size * 1.3),
                )
            else:
                image = head_avatar(skin.png, size)
            buffer = io.BytesIO()
            image.save(buffer, format="PNG")
            data = buffer.getvalue()
            url = "data:image/png;base64," + base64.b64encode(data).decode("ascii")
            try:
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                tmp = cache_path.with_suffix(".tmp")
                tmp.write_bytes(data)
                tmp.replace(cache_path)
            except OSError:
                logger.debug("Не удалось сохранить голову скина %s", skin.id, exc_info=True)
        except Exception:
            logger.debug("Не удалось создать голову скина %s", skin.id, exc_info=True)
            url = ""
        with self._skin_lock:
            if len(self._head_cache) > 600:
                self._head_cache.clear()
            self._head_cache[key] = url
        return url

    def _skin_dict(self, skin: Skin, include_png: bool = False, include_head: bool = True) -> dict[str, Any]:
        return {
            "id": skin.id,
            "name": skin.name,
            "nickname": skin.nickname,
            "model": "slim" if skin.model == "slim" else "classic",
            "tags": list(skin.tags),
            "legacy": bool(skin.legacy),
            "source": skin.source,
            "favorite": self.config.is_skin_favorite(skin.id),
            "head": self._head(skin) if include_head else "",
            "png": base64.b64encode(skin.png).decode("ascii") if include_png and skin.png else "",
        }

    def get_skin_categories(self) -> dict[str, Any]:
        return self._ok(categories=[{"label": label, "tag": tag} for label, tag in CATEGORIES])

    def get_skin_catalog(
        self,
        category: str = "Все",
        query: str = "",
        offset: int = 0,
        limit: int = PAGE_SIZE,
    ) -> dict[str, Any]:
        with self._skin_lock:
            items = self._items_for_category(category, query)
            total = len(items)
            catalog_total = len(self._items_for_category("Все", ""))
            # The whole category is rendered at once (the grid scrolls);
            # heads are loaded lazily via get_skin_head + IntersectionObserver.
            page = items
            payload = [self._skin_dict(skin, include_head=False) for skin in page]
        return self._ok(
            items=payload,
            total=total,
            catalog_total=catalog_total,
            offset=0,
            limit=total,
            favorites=self.config.skin_favorites,
        )

    def get_skin_head(self, skin_id: str, kind: str = "full") -> dict[str, Any]:
        """Load one visible card preview (full skin render) from the disk cache."""
        skin = self._find_skin((skin_id or "").strip())
        if skin is None:
            return self._fail("Скин не найден.")
        if skin.id.lower() in self._broken_skins:
            return self._fail("Текстура скина недоступна.")
        if not skin.png and skin.nickname:
            try:
                loaded = fetch_skin_by_nick(skin.nickname)
            except Exception as exc:
                with self._skin_lock:
                    self._broken_skins.add(skin.id.lower())
                return self._fail(friendly_error(exc))
            with self._skin_lock:
                skin.png = loaded.png
                skin.model = loaded.model
                skin.legacy = loaded.legacy
                skin.source = loaded.source
                skin.tags = loaded.tags
        preview_kind = "head" if (kind or "").strip() == "head" else "full"
        head = self._head(skin, 64 if preview_kind == "head" else 236, kind=preview_kind)
        if not head:
            return self._fail("Не удалось создать превью скина.")
        return self._ok(id=skin.id, head=head)

    def get_skin(self, skin_id: str) -> dict[str, Any]:
        skin = self._find_skin(skin_id)
        if skin is None:
            return self._fail("Скин не найден.")
        if not skin.png and skin.nickname:
            try:
                loaded = fetch_skin_by_nick(skin.nickname)
            except Exception as exc:
                return self._fail(friendly_error(exc))
            with self._skin_lock:
                skin.png = loaded.png
                skin.model = loaded.model
                skin.legacy = loaded.legacy
                skin.source = loaded.source
                skin.tags = loaded.tags
        if not skin.png:
            return self._fail("Текстура скина недоступна.")
        return self._ok(skin=self._skin_dict(skin, include_png=True))

    def fetch_skin(self, nickname: str) -> dict[str, Any]:
        nickname = (nickname or "").strip()
        valid, message = validate_nickname(nickname)
        if not valid:
            return self._fail(message)
        try:
            loaded = fetch_skin_by_nick(nickname)
        except Exception as exc:
            return self._fail(friendly_error(exc))
        entry = catalog_entry_for(nickname)
        if entry is not None:
            target = None
            for skin in self._catalog:
                if skin.id.lower() == loaded.id.lower():
                    target = skin
                    break
            if target is not None:
                with self._skin_lock:
                    target.png = loaded.png
                    target.model = loaded.model
                    target.legacy = loaded.legacy
                    target.source = loaded.source
                    target.tags = loaded.tags
                loaded = target
        else:
            with self._skin_lock:
                self._added = [
                    item for item in self._added if item.id.lower() != loaded.id.lower()
                ]
                self._added.insert(0, loaded)
            if self.config.add_skin_to_general(loaded.id):
                self._save()
        return self._ok(skin=self._skin_dict(loaded, include_png=True))

    def upload_skin(self) -> dict[str, Any]:
        path = _open_file_dialog(
            "Выберите скин PNG",
            (("Minecraft skin", "*.png"), ("All files", "*.*")),
            str(self.config.game_dir),
        )
        if not path:
            return self._fail("Файл не выбран.")
        try:
            skin = import_local_png(Path(path))
        except Exception as exc:
            return self._fail(str(exc))
        with self._skin_lock:
            self._added = [item for item in self._added if item.id.lower() != skin.id.lower()]
            self._added.insert(0, skin)
        if self.config.add_skin_to_general(skin.id):
            self._save()
        return self._ok(
            skin=self._skin_dict(skin, include_png=True),
            message=f"Свой скин «{skin.name}» добавлен в общий список.",
        )

    def toggle_skin_favorite(self, skin_id: str) -> dict[str, Any]:
        skin_id = (skin_id or "").strip()
        if not skin_id:
            return self._fail("Скин не выбран.")
        with self._lock:
            active = self.config.toggle_skin_favorite(skin_id)
        self._save()
        return self._ok(active=active, favorites=self.config.skin_favorites)

    def _applied_skin_dict(self) -> dict[str, Any] | None:
        applied = self.config.applied_skin
        if not applied.get("id"):
            return None
        skin = self._find_skin(str(applied["id"]))
        if skin is None:
            return None
        if not skin.png and skin.nickname:
            try:
                loaded = fetch_skin_by_nick(skin.nickname)
                with self._skin_lock:
                    skin.png = loaded.png
                    skin.model = loaded.model
                    skin.legacy = loaded.legacy
                    skin.tags = loaded.tags
            except Exception:
                logger.debug("Не удалось восстановить применённый скин", exc_info=True)
        skin.model = "slim" if applied.get("model") == "slim" else skin.model
        data = self._skin_dict(skin, include_png=True)
        data["name"] = str(applied.get("name") or skin.name)
        return data

    def apply_skin(self, skin_id: str) -> dict[str, Any]:
        skin = self._find_skin(skin_id)
        if skin is None:
            return self._fail("Скин не найден.")
        if not skin.png and skin.nickname:
            try:
                loaded = fetch_skin_by_nick(skin.nickname)
                with self._skin_lock:
                    skin.png = loaded.png
                    skin.model = loaded.model
                    skin.legacy = loaded.legacy
                    skin.tags = loaded.tags
            except Exception as exc:
                return self._fail(friendly_error(exc))
        if not skin.png:
            return self._fail("Текстура скина ещё загружается. Попробуйте ещё раз.")
        nickname = self.config.nickname
        try:
            self.skins_service.push_skin(nickname, skin)
        except Exception as exc:
            logger.warning("Не удалось отправить скин друзьям: %s", exc)
        with self._lock:
            self.config.applied_skin = {
                "id": skin.id,
                "name": skin.name,
                "nickname": skin.nickname,
                "model": skin.model,
            }
        self._save()
        self._push_appearance_async()
        self._emit("skin_applied", True, f"Скин «{skin.name}» применён")
        return self._ok(
            skin=self._skin_dict(skin, include_png=True),
            avatar=self._avatar_data_url(),
            message=f"Скин «{skin.name}» применён",
        )

    # --------------------------------------------------------------- settings

    def get_system(self) -> dict[str, Any]:
        return self._ok(system=self._system_dict())

    def set_ram(self, value: int) -> dict[str, Any]:
        try:
            ram = int(value)
        except (TypeError, ValueError):
            return self._fail("Некорректное значение памяти.")
        with self._lock:
            self.config.ram_mb = ram
        self._save()
        return self._ok(ram_mb=self.config.ram_mb, system=self._system_dict())

    def set_setting(self, key: str, value: Any) -> dict[str, Any]:
        if key == "minimize_on_launch":
            with self._lock:
                self.config.minimize_on_launch = bool(value)
        elif key == "skins_enabled":
            with self._lock:
                self.config.skins_enabled = bool(value)
        elif key == "show_snapshots":
            with self._lock:
                self.config.show_snapshots = bool(value)
        elif key == "language":
            language = str(value or "ru").strip().lower()
            if language not in LANGUAGES:
                return self._fail("Неизвестный язык.")
            with self._lock:
                self.config.language = language
            self._save()
            return self._ok(key=key, value=language)
        else:
            return self._fail("Неизвестная настройка.")
        self._save()
        return self._ok(key=key, value=bool(value))

    def browse_game_dir(self) -> dict[str, Any]:
        path = _folder_dialog(
            "Выберите папку .minecraft", str(self.config.game_dir)
        )
        if not path:
            return self._fail("Папка не выбрана.")
        return self._ok(path=path)

    # ------------------------------------------------------------------ disks

    def get_disks(self) -> dict[str, Any]:
        """Local fixed disks: free space, current marker and the target root."""
        return self._ok(
            disks=self._disks_payload(),
            current=self._game_disk_label(),
            game_dir=str(self.config.game_dir),
        )

    def set_data_disk(self, drive: str, mode: str = "switch") -> dict[str, Any]:
        """Switch the data root to ``<drive>:\\NOVA-Minecraft``.

        ``mode='move'`` copies and verifies every build/version first, updates
        ``config.json`` (and each build's paths) and only then deletes the old
        files.  ``mode='switch'`` keeps existing data where it is and only
        points new installations at the new disk.
        """
        mode = (mode or "switch").strip().lower()
        if mode not in ("move", "switch"):
            return self._fail("Неизвестный способ переключения диска.")
        try:
            drive = normalize_drive(drive)
        except ValueError as exc:
            return self._fail(str(exc))
        if drive not in {item["drive"] for item in local_disks()}:
            return self._fail(f"Диск {drive} недоступен.")
        if self._busy or self._game_running:
            return self._fail(self._busy_message())
        target = data_root_for_drive(drive)
        try:
            same = target.resolve() == self.config.game_dir.resolve()
        except OSError:
            same = False
        if same:
            return self._ok(started=False, moved=False, path=str(target))

        if mode == "move":
            def job() -> dict[str, Any]:
                old = self.config.game_dir
                self.reporter.set_status(f"Проверяю место на диске {drive}…")
                plan = copy_game_data(old, target, self.reporter.set_status)
                builds: list[dict[str, Any]] = []
                for item in self.config.builds:
                    build = dict(item)
                    old_profile = self.builds.profile_dir(str(build["id"]))
                    new_profile = target / "profiles" / str(build["id"])
                    if not self._path_within(old_profile, old) and old_profile.is_dir():
                        sub = copy_game_data(old_profile, new_profile, self.reporter.set_status)
                        remove_migrated(old_profile, sub)
                    build["game_dir"] = str(target)
                    build["profile_dir"] = str(new_profile)
                    cover = str(build.get("cover") or "")
                    if cover:
                        build["cover"] = self._rewrite_prefix(cover, old_profile, new_profile)
                    builds.append(build)
                with self._lock:
                    self.config.game_dir = str(target)
                    self.config.builds = builds
                self._save()
                warnings = remove_migrated(old, plan)
                self.service.ensure_game_dir()
                self._refresh_profiles()
                self._set_profile(self._initial_profile(), save=True)
                active = self.builds.active()
                if active:
                    self.builds.activate_content(str(active["id"]))
                return {
                    "drive": drive,
                    "target": str(target),
                    "files": int(plan.get("files") or 0),
                    "warnings": warnings,
                }

            return self._run_task("disk", f"Перенос данных на диск {drive}", job)

        # switch: keep every existing profile where it is, only new installs move
        frozen: list[dict[str, Any]] = []
        for item in self.config.builds:
            build = dict(item)
            if not str(build.get("profile_dir") or "").strip():
                current_profile = self.builds.profile_dir(str(build["id"]))
                build["profile_dir"] = str(current_profile)
                build["game_dir"] = str(current_profile.parent.parent)
            frozen.append(build)
        try:
            self.service.set_game_dir(target)
            with self._lock:
                self.config.game_dir = str(target)
                self.config.builds = frozen
            self._save()
            self.service.ensure_game_dir()
        except OSError as exc:
            return self._fail(f"Не удалось создать папку на диске {drive}: {exc}")
        self._refresh_profiles()
        self._set_profile(self._initial_profile(), save=True)
        active = self.builds.active()
        if active:
            self.builds.activate_content(str(active["id"]))
        self._set_status(
            "Диск данных изменён",
            f"Новые установки пойдут на {target}, старые сборки остались на месте.",
            "success",
        )
        return self._ok(
            started=False,
            moved=False,
            path=str(target),
            system=self._system_dict(),
            profile=self._profile_dict(self._selected_profile),
            active_id=self.config.active_build_id,
        )

    @staticmethod
    def _path_within(path: Path, root: Path) -> bool:
        try:
            Path(path).resolve().relative_to(Path(root).resolve())
            return True
        except (OSError, ValueError):
            return False

    @staticmethod
    def _rewrite_prefix(value: str, old_root: Path, new_root: Path) -> str:
        try:
            relative = Path(value).relative_to(Path(old_root))
        except (OSError, ValueError):
            return value
        return str(Path(new_root) / relative)

    def set_game_dir(self, path: str) -> dict[str, Any]:
        text = (path or "").strip()
        if not text:
            return self._fail("Укажите или выберите папку.")
        try:
            target = Path(text).expanduser().resolve()
        except (OSError, ValueError):
            return self._fail("Некорректный путь.")
        if target.is_file():
            return self._fail("Это файл, а не папка.")
        if self._busy or self._game_running:
            return self._fail("Дождитесь завершения текущей задачи или игры.")
        try:
            self.service.set_game_dir(target)
            with self._lock:
                self.config.game_dir = target
            self._save()
        except OSError as exc:
            return self._fail(f"Не удалось создать папку: {exc}")
        self._refresh_profiles()
        self._set_profile(self._initial_profile(), save=True)
        active = self.builds.active()
        if active:
            self.builds.activate_content(str(active["id"]))
        self._set_status("Папка игры изменена", str(self.config.game_dir), "success")
        return self._ok(
            path=str(self.config.game_dir),
            system=self._system_dict(),
            profile=self._profile_dict(self._selected_profile),
            profiles=[self._profile_dict(p) for p in self._profiles],
            active_id=self.config.active_build_id,
        )

    def reset_game_dir(self) -> dict[str, Any]:
        return self.set_game_dir(str(default_game_dir()))

    def open_game_dir(self) -> dict[str, Any]:
        try:
            self.service.open_path(self.config.game_dir)
        except OSError as exc:
            return self._fail(friendly_error(exc))
        return self._ok()

    def open_mods(self, content_type: str = "mod") -> dict[str, Any]:
        try:
            target = self._mods_dir(content_type)
            self.service.open_path(target)
        except (ValueError, RuntimeError, OSError) as exc:
            return self._fail(friendly_error(exc))
        return self._ok(path=str(target), content_type=content_type)

    def open_build_dir(self, build_id: str) -> dict[str, Any]:
        build_id = (build_id or "").strip()
        if not build_id:
            return self._fail("Не указан ID сборки.")
        target = self.builds.profile_dir(build_id)
        try:
            self.service.open_path(target)
        except OSError as exc:
            return self._fail(friendly_error(exc))
        return self._ok(path=str(target))

    def open_build_mods(self, build_id: str, content_type: str = "mod") -> dict[str, Any]:
        build_id = (build_id or "").strip()
        if not build_id:
            return self._fail("Не указан ID сборки.")
        if self.builds.get(build_id) is None:
            return self._fail("Сборка не найдена.")
        try:
            content_type = self._content_type(content_type)
            target = self.builds.mods_dir(build_id, content_type)
            self.service.open_path(target)
        except (ValueError, RuntimeError, OSError) as exc:
            return self._fail(friendly_error(exc))
        return self._ok(path=str(target), content_type=content_type)

    def open_logs(self) -> dict[str, Any]:
        try:
            self.service.open_latest_log()
        except OSError as exc:
            return self._fail(friendly_error(exc))
        return self._ok()

    def open_config(self) -> dict[str, Any]:
        self._save()
        try:
            open_system_path(CONFIG_FILE)
        except OSError as exc:
            return self._fail(friendly_error(exc))
        return self._ok()

    def open_sql_file(self) -> dict[str, Any]:
        try:
            path = resource_path("supabase_schema.sql")
            open_system_path(path)
        except OSError as exc:
            return self._fail(friendly_error(exc))
        return self._ok(path=str(path))

    def copy_text(self, text: str) -> dict[str, Any]:
        _set_clipboard(str(text))
        return self._ok()

    def minimize_window(self) -> dict[str, Any]:
        self._minimize_window()
        return self._ok()

    def restore_window(self) -> dict[str, Any]:
        if self._window is not None:
            try:
                self._window.restore()
            except Exception:
                logger.debug("Не удалось восстановить окно", exc_info=True)
        return self._ok()

    def quit_app(self) -> dict[str, Any]:
        if self._window is not None:
            try:
                self._window.destroy()
            except Exception:
                logger.debug("Не удалось закрыть окно", exc_info=True)
        return self._ok()

    # ------------------------------------------------------------------ theme

    def _theme_payload(self) -> dict[str, Any]:
        return {
            "name": self.config.theme,
            "colors": self.config.custom_theme,
            "palette": self.config.palette,
        }

    def get_theme(self) -> dict[str, Any]:
        return self._ok(theme=self._theme_payload())

    def set_theme(self, name: str, colors: dict[str, str] | None = None, palette: str | None = None) -> dict[str, Any]:
        name = (name or "dark").strip().lower()
        if name not in ("dark", "light", "custom"):
            return self._fail("Неизвестная тема.")
        with self._lock:
            self.config.theme = name
            if colors and isinstance(colors, dict):
                self.config.custom_theme = colors
            if palette is not None:
                self.config.palette = palette
        self._save()
        self._push_appearance_async()
        return self._ok(theme=self._theme_payload())

    # ------------------------------------------------------------- mods tab

    def _active_build(self) -> dict[str, Any] | None:
        return self.builds.active()

    def _content_type(self, value: str) -> str:
        content_type = str(value or "mod").lower()
        # The modpack tab browses Modrinth packs but still points folder
        # actions at the build's mods/ directory.
        if content_type == "modpack":
            return "mod"
        if content_type not in CONTENT_DIRS:
            raise ValueError("Неизвестный тип контента.")
        return content_type

    def _ensure_starter_build(self) -> dict[str, Any] | None:
        """First run has no builds at all: make one so the catalog works."""
        if self.builds.list():
            return self.builds.active()
        with self._starter_lock:
            # Home, Mods and Friends all ask for a build at once on a clean
            # install; without the second look each caller creates its own.
            if self.builds.list():
                return self.builds.active()
            profile = InstalledProfile.from_dict(self.config.selected_profile)
            version = (profile.mc_version if profile else "") or ""
            loader = (profile.loader if profile else "") or "vanilla"
            installed_id = (profile.installed_id if profile else "") or ""
            if not version:
                installed = self.service.installed_profiles()
                preferred = next(
                    (p for p in installed if str(p.loader or "").lower() in ("fabric", "forge")),
                    installed[0] if installed else None,
                )
                if preferred is not None:
                    version = preferred.mc_version
                    loader = preferred.loader or "vanilla"
                    installed_id = preferred.installed_id
            if not version:
                version = "1.21.1"
                loader = "vanilla"
            try:
                build = self.builds.create(
                    f"{LOADER_NAMES.get(loader, 'Vanilla')} {version}",
                    version,
                    loader,
                    "",
                    installed_id or (version if loader == "vanilla" else ""),
                )
            except Exception:
                logger.exception("Стартовая сборка не создана")
                return None
            self.builds.set_active(str(build["id"]))
            self._emit("builds", True, "", {})
            logger.info("Создана стартовая сборка %s (%s)", build["name"], version)
            return self.builds.get(str(build["id"]))

    def _content_build(self, expected_build_id: str = "") -> dict[str, Any]:
        build = self._active_build()
        if build is None:
            build = self._ensure_starter_build()
        if build is None:
            raise RuntimeError("Сначала создайте или выберите сборку.")
        build_id = str(build["id"])
        if expected_build_id and build_id != str(expected_build_id):
            # The user switched builds while the catalog was open: answer for
            # the new one, the front-end reloads from build_id in the reply.
            logger.info("Сборка сменилась %s -> %s", expected_build_id, build_id)
        return build

    def _mods_dir(self, content_type: str = "mod", expected_build_id: str = "") -> Path:
        content_type = self._content_type(content_type)
        build = self._content_build(expected_build_id)
        return self.builds.mods_dir(str(build["id"]), content_type)

    def _modrinth_get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        # Modrinth regularly stalls for a few seconds; a single timeout used to
        # drop a required helper jar out of a fresh build, so retry briefly.
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                response = requests.get(
                    f"{MODRINTH_API}{path}",
                    params=params,
                    headers={"User-Agent": MODRINTH_UA},
                    timeout=(10, 30),
                )
                response.raise_for_status()
                return response.json()
            except (requests.RequestException, ValueError) as exc:
                last_error = exc
                if attempt < 2:
                    time.sleep(0.8 * (attempt + 1))
        assert last_error is not None
        raise last_error

    def _installed_content(self, build_id: str, content_type: str) -> tuple[dict[str, str], list[tuple[str, str]]]:
        """(project_id -> file, [(file, name stem)]) for content really on disk."""
        index = self._installed_index(build_id, content_type)
        try:
            names = [
                path.name
                for path in self.builds.mods_dir(build_id, content_type).iterdir()
                if path.is_file()
            ]
        except OSError:
            names = []
        suffixes = CONTENT_SUFFIXES[content_type]
        stems: list[tuple[str, str]] = []
        for name in names:
            lower = name.lower()
            if lower.endswith(".disabled"):
                lower = lower[: -len(".disabled")]
            for suffix in suffixes:
                if lower.endswith(suffix):
                    lower = lower[: -len(suffix)]
                    break
            stems.append((name, lower))
        return {pid: file for file, pid in index.items()}, stems

    def _mark_installed_hits(
        self, hits: list[dict[str, Any]], build_id: str, content_type: str
    ) -> list[str]:
        by_project, stems = self._installed_content(build_id, content_type)
        for hit in hits:
            project_id = str(hit.get("project_id") or "")
            filename = by_project.get(project_id, "")
            if not filename:
                slug = str(hit.get("slug") or "").lower()
                title = re.sub(r"\s+", "-", str(hit.get("title") or "").lower())
                for name, stem in stems:
                    for key in (slug, title):
                        if not key:
                            continue
                        if stem == key or stem.startswith((key + "-", key + "_", key + ".")):
                            filename = name
                            break
                    if filename:
                        break
            hit["installed"] = bool(filename)
            hit["installed_file"] = filename
        return sorted(name for name, _ in stems)

    def search_mods(
        self,
        query: str,
        loader: str,
        game_version: str,
        offset: int = 0,
        limit: int = 20,
        content_type: str = "mod",
        category: str = "all",
        expected_build_id: str = "",
        engine: str = "",
    ) -> dict[str, Any]:
        if str(content_type or "").strip().lower() == "modpack":
            return self.search_modpacks(
                query, loader, game_version, offset, limit, category
            )
        try:
            content_type = self._content_type(content_type)
            build = self._content_build(expected_build_id)
            self.builds.mods_dir(str(build["id"]), content_type)
        except (ValueError, RuntimeError) as exc:
            return self._fail(str(exc))
        build_id = str(build["id"])
        loader = (loader or "").strip().lower()
        game_version = (game_version or "").strip()
        facets: list[list[str]] = [[f"project_type:{content_type}"]]
        if content_type == "mod" and loader:
            facets.append([f"categories:{loader}"])
        # Шейдеры делятся по движку, текстур-паки — по «универсальности»:
        # OptiFine и Iris помечены отдельными категориями Modrinth, а
        # «любое ядро» — это категория vanilla (universal ничего не отдаёт).
        engine = (engine or "").strip().lower()
        if content_type == "shader" and engine in ("optifine", "iris"):
            facets.append([f"categories:{engine}"])
        elif content_type == "resourcepack" and engine == "universal":
            facets.append(["categories:vanilla"])
        # Категория — один slug или несколько через запятую: внутри группы Modrinth
        # объединяет их по «ИЛИ», поэтому кнопка никогда не пустует из-за одного slug.
        category_slugs = [
            slug.strip()
            for slug in str(category or "").split(",")
            if slug.strip() and slug.strip().lower() not in ("all", "все")
        ][:6]
        if category_slugs:
            facets.append([f"categories:{slug}" for slug in category_slugs])
        if game_version:
            facets.append([f"versions:{game_version}"])
        try:
            data = self._modrinth_get(
                "/search",
                {
                    "query": (query or "").strip(),
                    "limit": max(1, min(40, int(limit))),
                    "offset": max(0, int(offset)),
                    "facets": json.dumps(facets),
                },
            )
        except Exception as exc:
            logger.warning("Поиск Modrinth не удался: %s", exc)
            return self._fail("Нет связи с Modrinth. Проверьте интернет.")
        hits = []
        for item in data.get("hits") or []:
            hits.append(
                {
                    "project_id": str(item.get("project_id") or ""),
                    "slug": str(item.get("slug") or ""),
                    "title": str(item.get("title") or item.get("slug") or ""),
                    "description": str(item.get("description") or "")[:220],
                    "icon_url": str(item.get("icon_url") or ""),
                    "downloads": int(item.get("downloads") or 0),
                    "author": str(item.get("author") or ""),
                    "follows": int(item.get("follows") or 0),
                }
            )
        disk_files = self._mark_installed_hits(hits, build_id, content_type)
        return self._ok(
            items=hits,
            total=int(data.get("total_hits") or 0),
            offset=max(0, int(offset)),
            content_type=content_type,
            build_id=build_id,
            installed_files=disk_files,
        )

    # -------------------------------------------------------------- modpacks

    def _installed_packs(self) -> dict[str, dict[str, Any]]:
        """Modrinth pack id -> build, kept only while the build exists on disk."""
        index: dict[str, dict[str, Any]] = {}
        for build in self.builds.with_state():
            project_id = str(build.get("pack_project") or "")
            if not project_id:
                continue
            build_id = str(build.get("id") or "")
            on_disk = bool(build.get("installed")) and self.builds.profile_dir(build_id).is_dir()
            entry = {
                "build_id": build_id,
                "build_name": str(build.get("name") or ""),
                "installed": on_disk,
            }
            if on_disk or project_id not in index:
                index[project_id] = entry
        return index

    def _pack_card(
        self,
        project: dict[str, Any],
        meta: dict[str, Any],
        installed_packs: dict[str, dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        loaders = [
            slug
            for slug in project.get("loaders") or []
            if slug in modpack_catalog.SUPPORTED_PACK_LOADERS
        ]
        versions = [str(item) for item in project.get("game_versions") or []]
        project_id = str(project.get("id") or "")
        pack = (installed_packs or {}).get(project_id) or {}
        return {
            "project_id": project_id,
            "installed": bool(pack.get("installed")),
            "build_id": str(pack.get("build_id") or ""),
            "build_name": str(pack.get("build_name") or ""),
            "slug": str(project.get("slug") or ""),
            "title": str(project.get("title") or project.get("slug") or ""),
            "description": str(project.get("description") or "")[:260],
            "icon_url": str(project.get("icon_url") or ""),
            "downloads": int(project.get("downloads") or 0),
            "author": str(project.get("author") or ""),
            "loaders": loaders,
            "loader": loaders[0] if loaders else "",
            "game_versions": versions[:12],
            "version": versions[0] if versions else "",
            "tag": meta["tag"],
            "tag_ru": meta["tag_ru"],
            "tag_en": meta["tag_en"],
            "ram": meta["ram"],
            "ram_ru": meta["ram_ru"],
            "ram_en": meta["ram_en"],
            "description_ru": meta["description_ru"],
            "description_en": meta["description_en"],
            "curated": meta["curated"],
        }

    def _curated_pack_cards(
        self,
        loader: str,
        game_version: str,
        category: str,
        installed_packs: dict[str, dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        slugs = [pack.slug for pack in modpack_catalog.CURATED_PACKS]
        if not slugs:
            return []
        try:
            projects = self._modrinth_get("/projects", {"ids": json.dumps(slugs)})
        except Exception as exc:
            logger.debug("Подборка сборок Modrinth недоступна: %s", exc)
            return []
        category = (category or "").strip().lower()
        cards: list[dict[str, Any]] = []
        for project in projects or []:
            if str(project.get("project_type") or "") != "modpack":
                continue
            loaders = [str(item) for item in project.get("loaders") or []]
            if loader and loader not in loaders:
                continue
            if game_version and game_version not in (project.get("game_versions") or []):
                continue
            meta = modpack_catalog.card_meta(project)
            if category and category not in ("all", "все") and meta["tag"] != category:
                continue
            cards.append(self._pack_card(project, meta, installed_packs))
        return cards

    def search_modpacks(
        self,
        query: str = "",
        loader: str = "",
        game_version: str = "",
        offset: int = 0,
        limit: int = 20,
        category: str = "all",
    ) -> dict[str, Any]:
        loader = (loader or "").strip().lower()
        game_version = (game_version or "").strip()
        offset = max(0, int(offset))
        facets: list[list[str]] = [["project_type:modpack"]]
        if loader in modpack_catalog.SUPPORTED_PACK_LOADERS:
            facets.append([f"categories:{loader}"])
        category_slugs = modpack_catalog.PACK_CATEGORY_FACETS.get(
            (category or "").strip().lower()
        )
        if category_slugs:
            facets.append([f"categories:{slug}" for slug in category_slugs])
        if game_version:
            facets.append([f"versions:{game_version}"])
        try:
            data = self._modrinth_get(
                "/search",
                {
                    "query": (query or "").strip(),
                    "limit": max(1, min(40, int(limit))),
                    "offset": offset,
                    "index": "relevance" if (query or "").strip() else "downloads",
                    "facets": json.dumps(facets),
                },
            )
        except Exception as exc:
            logger.warning("Поиск сборок Modrinth не удался: %s", exc)
            return self._fail("Нет связи с Modrinth. Проверьте интернет.")
        items: list[dict[str, Any]] = []
        seen: set[str] = set()
        installed_packs = self._installed_packs()
        curated = (
            self._curated_pack_cards(loader, game_version, category, installed_packs)
            if offset == 0
            else []
        )
        for card in curated:
            if card["project_id"] and card["project_id"] not in seen:
                seen.add(card["project_id"])
                items.append(card)
        for hit in data.get("hits") or []:
            project_id = str(hit.get("project_id") or "")
            if not project_id or project_id in seen:
                continue
            seen.add(project_id)
            categories = [str(item) for item in hit.get("categories") or []]
            project = {
                "id": project_id,
                "slug": hit.get("slug"),
                "title": hit.get("title"),
                "description": hit.get("description"),
                "icon_url": hit.get("icon_url"),
                "downloads": hit.get("downloads"),
                "author": hit.get("author"),
                "loaders": [
                    item
                    for item in modpack_catalog.SUPPORTED_PACK_LOADERS
                    if item in categories
                ],
                "game_versions": hit.get("versions") or [],
                "project_type": "modpack",
            }
            meta = modpack_catalog.card_meta(
                {"slug": project["slug"], "categories": categories, "description": project["description"]}
            )
            items.append(self._pack_card(project, meta, installed_packs))
        total = int(data.get("total_hits") or 0) + len(curated)
        return self._ok(
            items=items,
            total=total,
            offset=offset,
            content_type="modpack",
        )

    def _pick_pack_version(
        self, project_id: str, loader: str, game_version: str
    ) -> tuple[dict[str, Any], dict[str, Any]] | None:
        params: dict[str, Any] = {}
        if game_version:
            params["game_versions"] = json.dumps([game_version])
        if loader in modpack_catalog.SUPPORTED_PACK_LOADERS:
            params["loaders"] = json.dumps([loader])
        try:
            versions = self._modrinth_get(f"/project/{project_id}/version", params)
        except Exception as exc:
            logger.warning("Версии сборки %s не получены: %s", project_id, exc)
            raise
        for version in versions or []:
            files = [
                item
                for item in version.get("files") or []
                if str(item.get("filename") or "").lower().endswith(".mrpack")
            ]
            primary = next((item for item in files if item.get("primary")), None) or (
                files[0] if files else None
            )
            if primary:
                return version, primary
        if game_version or loader:
            # Fall back to any version of the pack rather than showing nothing.
            params.pop("game_versions", None)
            params.pop("loaders", None)
            try:
                versions = self._modrinth_get(f"/project/{project_id}/version", params)
            except Exception:
                return None
            for version in versions or []:
                files = [
                    item
                    for item in version.get("files") or []
                    if str(item.get("filename") or "").lower().endswith(".mrpack")
                ]
                primary = next(
                    (item for item in files if item.get("primary")), None
                ) or (files[0] if files else None)
                if primary:
                    return version, primary
        return None

    def install_modpack(
        self,
        project_id: str,
        game_version: str = "",
        loader: str = "",
        target_build_id: str = "",
    ) -> dict[str, Any]:
        busy = self._busy_message()
        if busy:
            return self._fail(busy)
        project_id = (project_id or "").strip()
        if not project_id:
            return self._fail("Не указан модпак.")
        loader = (loader or "").strip().lower()
        game_version = (game_version or "").strip()
        try:
            project = self._modrinth_get(f"/project/{project_id}")
        except Exception as exc:
            logger.warning("Модпак %s не найден: %s", project_id, exc)
            return self._fail("Нет связи с Modrinth. Проверьте интернет.")
        if str(project.get("project_type") or "") != "modpack":
            return self._fail("Этот проект Modrinth не является сборкой модов.")
        title = str(project.get("title") or "Сборка")
        try:
            picked = self._pick_pack_version(project_id, loader, game_version)
        except Exception:
            return self._fail("Не удалось получить версию сборки с Modrinth.")
        if picked is None:
            return self._fail(
                "У этой сборки нет .mrpack для выбранной версии игры. Смените версию или ядро."
            )
        version, file = picked
        url = str(file.get("url") or "")
        parsed = urllib.parse.urlparse(url)
        host = parsed.hostname or ""
        if parsed.scheme != "https" or not (
            host == "modrinth.com" or host.endswith(".modrinth.com")
        ):
            return self._fail("Modrinth вернул недопустимый адрес файла сборки.")
        target_build_id = (target_build_id or "").strip()
        target = self.builds.get(target_build_id) if target_build_id else None
        if target_build_id and target is None:
            return self._fail("Целевая сборка не найдена.")
        archive = TEMP_DIR / f"pack-{uuid.uuid4().hex[:8]}.mrpack"
        self._mods_busy = True
        started = False
        try:
            TEMP_DIR.mkdir(parents=True, exist_ok=True)
            self._download_begin("modpack", title)
            self.reporter.reset(f"Скачивание {title}…")
            try:
                with requests.get(
                    url, headers={"User-Agent": MODRINTH_UA}, stream=True, timeout=(10, 600)
                ) as response:
                    response.raise_for_status()
                    total = int(response.headers.get("Content-Length") or 0)
                    self.reporter.set_max(total if total > 0 else 1)
                    written = 0
                    with open(archive, "wb") as handle:
                        for chunk in response.iter_content(chunk_size=512 * 1024):
                            if not chunk:
                                continue
                            handle.write(chunk)
                            written += len(chunk)
                            self.reporter.set_progress(written if total > 0 else 1)
            except requests.RequestException as exc:
                logger.warning("Файл сборки %s не скачан: %s", title, exc)
                self._download_finish("error", "Не удалось скачать сборку Modrinth.")
                return self._fail("Не удалось скачать сборку Modrinth. Проверьте интернет.")
            except DownloadCancelled:
                self._download_finish("cancelled", "Загрузка отменена.")
                return self._fail("Загрузка отменена.")
            self._download_finish("done", "Архив сборки скачан.")
            try:
                index = modpack_catalog.read_mrpack_index(archive)
            except ValueError as exc:
                return self._fail(str(exc))
            pack_loader, loader_version, mc_version = modpack_catalog.loader_from_dependencies(
                index.get("dependencies") or {}
            )
            if pack_loader == "fabric" and mc_version:
                # Packs pin the loader they were authored with; Fabric keeps
                # shipping builds for 1.21.1 and fresh mods need them.
                loader_version = modpack_catalog.latest_stable_fabric_loader(mc_version) or loader_version
            if not mc_version:
                return self._fail("В сборке не указана версия Minecraft.")
            if pack_loader not in modpack_catalog.SUPPORTED_PACK_LOADERS:
                return self._fail(f"Ядро «{pack_loader}» этой сборки не поддерживается.")
            if target is not None:
                if str(target.get("mc_version") or "") != mc_version:
                    return self._fail(
                        f"Сборка работает на Minecraft {mc_version}, а выбранная сборка — "
                        f"{target.get('mc_version') or '—'}."
                    )
                if base_loader(str(target.get("loader") or "")) != base_loader(pack_loader):
                    return self._fail(
                        "Ядро выбранной сборки не совпадает с ядром модпака."
                    )
            label = str(version.get("version_number") or version.get("name") or "").strip()
            name = f"{title} {label}".strip()[:80]

            def job() -> dict[str, Any]:
                return self._install_pack_job(
                    archive,
                    index,
                    title,
                    name,
                    pack_loader,
                    loader_version,
                    mc_version,
                    str(target["id"]) if target is not None else "",
                    project_id,
                )

            result = self._run_task("modpack", f"Модпак · {title}", job)
            started = bool(result.get("ok"))
            if not started:
                return result
            return self._ok(
                started=True,
                message=f"Установка сборки «{title}» началась.",
                pack=title,
            )
        finally:
            if not started:
                self._mods_busy = False
                try:
                    archive.unlink()
                except OSError:
                    pass

    def _download_pack_file(self, item: dict[str, Any], profile: Path) -> None:
        url = str(item.get("url") or "")
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme != "https" or not (parsed.hostname or ""):
            raise ValueError("Недопустимый адрес файла сборки.")
        rel = modpack_catalog.safe_member_path(str(item.get("path") or ""))
        if not rel:
            raise ValueError("Недопустимый путь файла сборки.")
        dest = profile / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".part")
        try:
            with requests.get(
                url, headers={"User-Agent": MODRINTH_UA}, stream=True, timeout=(8, 300)
            ) as response:
                response.raise_for_status()
                with open(tmp, "wb") as handle:
                    for chunk in response.iter_content(chunk_size=256 * 1024):
                        if chunk:
                            handle.write(chunk)
            os.replace(tmp, dest)
        finally:
            tmp.unlink(missing_ok=True)

    def _extract_pack_overrides(self, archive: Path, profile: Path) -> int:
        extracted = 0
        with zipfile.ZipFile(archive) as zf:
            for member in zf.namelist():
                if member.endswith("/"):
                    continue
                for prefix in ("overrides/", "client-overrides/"):
                    if member.startswith(prefix):
                        break
                else:
                    continue
                rel = modpack_catalog.safe_member_path(member[len(prefix):])
                if not rel:
                    continue
                dest = profile / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member) as source, open(dest, "wb") as sink:
                    shutil.copyfileobj(source, sink)
                extracted += 1
        return extracted

    def _install_pack_job(
        self,
        archive: Path,
        index: dict[str, Any],
        title: str,
        name: str,
        loader: str,
        loader_version: str,
        mc_version: str,
        target_build_id: str,
        pack_project: str = "",
    ) -> dict[str, Any]:
        reporter = self.reporter
        try:
            files = modpack_catalog.pack_files(index)
            build = self.builds.get(target_build_id) if target_build_id else None
            if build is None:
                reporter.set_status("Сборка: установка ядра…")
                found = self.builds.find_installed(mc_version, loader)
                if found is not None and (
                    not loader_version or found.loader_version == loader_version
                ):
                    installed_id = found.installed_id
                else:
                    installed_id = self.service.install_loader(
                        loader, mc_version, loader_version or None, reporter
                    )
                build = self.builds.create(
                    name,
                    mc_version,
                    loader,
                    loader_version,
                    installed_id,
                    pack_project=pack_project,
                )
            build_id = str(build["id"])
            self.builds.activate_content(build_id)
            profile = self.builds.profile_dir(build_id)
            reporter.set_status("Сборка: распаковка настроек…")
            self._extract_pack_overrides(archive, profile)
            done = 0
            skipped = 0
            total = min(len(files), MAX_PACK_FILES)
            reporter.set_max(total)
            reporter.set_progress(0)
            for position, item in enumerate(files[:MAX_PACK_FILES], start=1):
                reporter.set_status(
                    f"Установка модов {position}/{total} · {Path(item['path']).name}"
                )
                try:
                    self._download_pack_file(item, profile)
                    done += 1
                except DownloadCancelled:
                    raise
                except Exception as exc:
                    skipped += 1
                    logger.warning("Файл сборки %s пропущен: %s", item.get("path"), exc)
                reporter.set_progress(position)
            self.builds.refresh_published(build_id)
            reporter.set_status(f"Сборка: готово, файлов {done}")
            return {
                "build": build,
                "title": title,
                "files": done,
                "skipped": skipped,
            }
        finally:
            try:
                archive.unlink()
            except OSError:
                pass

    def _pick_modrinth_version(
        self, project_id: str, loader: str, game_version: str, content_type: str = "mod"
    ) -> dict[str, Any] | None:
        params: dict[str, Any] = {}
        if content_type == "mod" and loader:
            params["loaders"] = json.dumps([loader])
        if game_version:
            params["game_versions"] = json.dumps([game_version])
        versions = self._modrinth_get(f"/project/{project_id}/version", params)
        if not versions and game_version:
            params.pop("game_versions", None)
            versions = self._modrinth_get(f"/project/{project_id}/version", params)
        for version in versions or []:
            files = version.get("files") or []
            primary = next((f for f in files if f.get("primary")), None) or (
                files[0] if files else None
            )
            if primary:
                return {"version": version, "file": primary}
        return None

    def _download_mod_file(
        self, build_id: str, content_type: str, url: str, filename: str
    ) -> str:
        parsed = urllib.parse.urlparse(url)
        host = parsed.hostname or ""
        if parsed.scheme != "https" or not (host == "modrinth.com" or host.endswith(".modrinth.com")):
            raise ValueError("Недопустимый адрес файла Modrinth.")
        filename = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", Path(filename).name).strip(" .")
        suffixes = CONTENT_SUFFIXES[content_type]
        if not filename.lower().endswith(suffixes):
            raise ValueError("Modrinth вернул неподходящий тип файла.")
        target = self.builds.mods_dir(build_id, content_type) / filename
        tmp = target.with_name(target.name + ".part")
        last_error: Exception | None = None
        try:
            for attempt in range(2):
                try:
                    response = requests.get(
                        url, headers={"User-Agent": MODRINTH_UA}, stream=True, timeout=(10, 300)
                    )
                    response.raise_for_status()
                    with open(tmp, "wb") as handle:
                        for chunk in response.iter_content(chunk_size=256 * 1024):
                            if self._content_cancel.is_set():
                                raise DownloadCancelled("Загрузка отменена.")
                            if chunk:
                                handle.write(chunk)
                    os.replace(tmp, target)
                    return target.name
                except requests.RequestException as exc:
                    last_error = exc
                    tmp.unlink(missing_ok=True)
                    if attempt == 0:
                        time.sleep(1.0)
            assert last_error is not None
            raise last_error
        finally:
            tmp.unlink(missing_ok=True)
        return target.name

    def _cache_content_icon(
        self,
        build_id: str,
        content_type: str,
        filename: str,
        project: dict[str, Any],
    ) -> dict[str, Any]:
        icon_url = str(project.get("icon_url") or "")
        path = self.builds.mods_dir(build_id, content_type) / filename
        try:
            digest = hashlib.sha1(path.read_bytes()).hexdigest()
        except OSError:
            return {}
        info = {
            "icon_url": icon_url,
            "title": str(project.get("title") or ""),
            "slug": str(project.get("slug") or ""),
            "project_id": str(project.get("id") or project.get("project_id") or ""),
        }
        if icon_url:
            try:
                parsed = urllib.parse.urlparse(icon_url)
                host = parsed.hostname or ""
                if parsed.scheme != "https" or not (host == "modrinth.com" or host.endswith(".modrinth.com")):
                    raise ValueError("Недопустимый адрес иконки Modrinth")
                with requests.get(
                    icon_url,
                    headers={"User-Agent": MODRINTH_UA},
                    timeout=(4, 12),
                    stream=True,
                ) as response:
                    response.raise_for_status()
                    buffer = bytearray()
                    for chunk in response.iter_content(chunk_size=64 * 1024):
                        if chunk:
                            buffer.extend(chunk)
                            if len(buffer) > 2 * 1024 * 1024:
                                raise ValueError("Иконка Modrinth слишком большая")
                    data = bytes(buffer)
                mime = response.headers.get("Content-Type", "").split(";", 1)[0].lower()
                if data.startswith(b"\x89PNG"):
                    mime, suffix = "image/png", ".png"
                elif len(data) <= 2 * 1024 * 1024 and data.startswith(b"\xff\xd8"):
                    mime, suffix = "image/jpeg", ".jpg"
                elif len(data) <= 2 * 1024 * 1024 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
                    mime, suffix = "image/webp", ".webp"
                else:
                    raise ValueError("Некорректная иконка Modrinth")
                icon_path = self.builds.profile_dir(build_id) / ".icons" / content_type / f"{digest}{suffix}"
                icon_path.parent.mkdir(parents=True, exist_ok=True)
                icon_path.write_bytes(data)
                info["icon_data"] = f"data:{mime};base64," + base64.b64encode(data).decode("ascii")
            except Exception as exc:
                logger.debug("Иконка Modrinth не сохранена: %s", exc)
        cache = self._load_mod_icon_cache()
        cache[f"{build_id}:{content_type}:{digest}"] = info
        self._remember_installed_file(
            cache, build_id, content_type, filename, str(info.get("project_id") or "")
        )
        self._save_mod_icon_cache(cache)
        return info

    def install_mod(
        self,
        project_id: str,
        loader: str,
        game_version: str,
        with_deps: bool = True,
        content_type: str = "mod",
        expected_build_id: str = "",
    ) -> dict[str, Any]:
        busy = self._busy_message()
        if busy:
            return self._fail(busy)
        try:
            content_type = self._content_type(content_type)
            build = self._content_build(expected_build_id)
        except (ValueError, RuntimeError) as exc:
            return self._fail(str(exc))
        build_id = str(build["id"])
        try:
            project = self._modrinth_get(f"/project/{project_id}")
            if str(project.get("project_type") or "") != content_type:
                return self._fail("Проект Modrinth относится к другому типу контента.")
            picked = self._pick_modrinth_version(project_id, loader, game_version, content_type)
        except requests.RequestException as exc:
            logger.warning("Modrinth недоступен: %s", exc)
            return self._fail("Не удалось получить данные с Modrinth. Проверьте интернет.")
        except Exception as exc:
            logger.exception("Не удалось прочитать проект Modrinth")
            return self._fail(friendly_error(exc))
        if picked is None:
            return self._fail(
                f"Для этой версии игры не найдено сборки {CONTENT_NAMES[content_type]}."
            )
        title = str(project.get("title") or CONTENT_NAMES[content_type])
        self._content_cancel.clear()
        self._mods_busy = True
        self._download_begin("content", title)
        self.reporter.reset(f"Скачивание {title}…")
        try:
            installed = self._install_content_job(
                build_id, content_type, project_id, project, picked, loader, game_version, with_deps, title
            )
        except DownloadCancelled as exc:
            self._download_finish("cancelled", "Загрузка отменена.")
            self._set_status("Отменено", f"Установка «{title}» отменена.", "idle")
            return self._fail(str(exc))
        except requests.RequestException as exc:
            logger.warning("Установка контента не удалась: %s", exc)
            self._download_finish("error", "Нет связи с Modrinth.")
            return self._fail("Не удалось скачать контент. Проверьте интернет.")
        except Exception as exc:
            logger.exception("Установка контента не удалась")
            self._download_finish("error", friendly_error(exc))
            return self._fail(friendly_error(exc))
        else:
            self._download_finish("done", f"Установлено файлов: {len(installed)}")
            self._set_status("Контент установлен", f"{title}: файлов {len(installed)}.", "success")
            return self._ok(
                files=installed,
                message=f"Установлено файлов: {len(installed)}",
                build_id=build_id,
                content_type=content_type,
                title=title,
                directory=str(self.builds.mods_dir(build_id, content_type)),
            )
        finally:
            self._mods_busy = False

    def _install_content_job(
        self,
        build_id: str,
        content_type: str,
        project_id: str,
        project: dict[str, Any],
        picked: dict[str, Any],
        loader: str,
        game_version: str,
        with_deps: bool,
        title: str,
    ) -> list[str]:
        reporter = self.reporter
        installed: list[str] = []
        visited = {project_id}
        queue: list[tuple[dict[str, Any], int, dict[str, Any]]] = [(picked, 0, project)]
        reporter.set_max(1)
        while queue and len(installed) < MAX_MOD_FILES:
            if self._content_cancel.is_set():
                raise DownloadCancelled("Загрузка отменена.")
            current, depth, current_project = queue.pop(0)
            filename = str(current["file"].get("filename") or "")
            if not filename:
                continue
            reporter.set_max(max(len(installed) + len(queue), 1))
            reporter.set_status(
                f"Скачивание {title} · {len(installed) + 1}/{len(installed) + len(queue)}…"
            )
            try:
                downloaded = self._download_mod_file(
                    build_id, content_type, str(current["file"].get("url") or ""), filename
                )
            except ValueError as exc:
                logger.warning("Файл Modrinth пропущен: %s", exc)
                continue
            installed.append(downloaded)
            reporter.set_progress(len(installed))
            self._cache_content_icon(build_id, content_type, downloaded, current_project)
            if content_type != "mod" or not with_deps or depth >= 4:
                continue
            for dep in current["version"].get("dependencies") or []:
                dep_id = str(dep.get("project_id") or "")
                if (
                    not dep_id
                    or dep_id in visited
                    or dep.get("dependency_type") not in ("required", None)
                ):
                    continue
                visited.add(dep_id)
                try:
                    dep_project = self._modrinth_get(f"/project/{dep_id}")
                    dep_pick = self._pick_modrinth_version(dep_id, loader, game_version, "mod")
                except Exception as exc:
                    logger.warning("Зависимость %s не загружена: %s", dep_id, exc)
                    continue
                if dep_pick is not None:
                    queue.append((dep_pick, depth + 1, dep_project))
        if not installed:
            raise ValueError(f"Не удалось скачать {CONTENT_NAMES[content_type]}.")
        # Published folders are plain copies when junctions are not
        # available, so mirror the new files into .minecraft as well.
        self.builds.refresh_published(build_id)
        return installed

    @staticmethod
    def _read_jar_metadata(path: Path) -> dict[str, str]:
        info = {"name": path.stem, "id": path.stem, "version": ""}
        try:
            with zipfile.ZipFile(path) as archive:
                try:
                    raw = archive.read("fabric.mod.json")
                    data = json.loads(raw.decode("utf-8", "replace"))
                    info["name"] = str(data.get("name") or data.get("id") or path.stem)
                    info["id"] = str(data.get("id") or path.stem)
                    info["version"] = str(data.get("version") or "")
                    return info
                except (KeyError, ValueError):
                    pass
                try:
                    raw = archive.read("META-INF/mods.toml").decode("utf-8", "replace")
                except (KeyError, UnicodeDecodeError):
                    return info
                match = re.search(r"displayName\s*=\s*[\"']([^\"']+)", raw)
                if match:
                    info["name"] = match.group(1)
                match = re.search(r"modId\s*=\s*[\"']([^\"']+)", raw)
                if match:
                    info["id"] = match.group(1)
                match = re.search(r"version\s*=\s*[\"']([^\"']+)", raw)
                if match:
                    info["version"] = match.group(1)
        except (OSError, zipfile.BadZipFile):
            pass
        return info

    def list_mods(
        self, content_type: str = "mod", expected_build_id: str = ""
    ) -> dict[str, Any]:
        try:
            content_type = self._content_type(content_type)
            build = self._content_build(expected_build_id)
            mods_dir = self.builds.mods_dir(str(build["id"]), content_type)
        except (ValueError, RuntimeError) as exc:
            return self._fail(str(exc))
        items = []
        suffixes = CONTENT_SUFFIXES[content_type]
        for path in sorted(safe_listdir(mods_dir), key=lambda p: p.name.lower()):
            if not path.is_file():
                continue
            lower = path.name.lower()
            disabled = lower.endswith(".disabled")
            if disabled:
                lower = lower[: -len(".disabled")]
            if not lower.endswith(suffixes):
                continue
            source_path = Path(str(path)[: -len(".disabled")]) if disabled else path
            meta = (
                self._read_jar_metadata(source_path)
                if content_type == "mod"
                else {"name": source_path.stem, "id": source_path.stem, "version": ""}
            )
            items.append(
                {
                    "file": path.name,
                    "name": meta["name"],
                    "id": meta["id"],
                    "version": meta["version"],
                    "size": path.stat().st_size,
                    "disabled": disabled,
                    "modified": int(path.stat().st_mtime),
                }
            )
        items.sort(key=lambda item: item["name"].lower())
        return self._ok(
            items=items,
            directory=str(mods_dir),
            build_id=str(build["id"]),
            content_type=content_type,
        )

    # --- real Modrinth icons for installed mods (sha1 lookup, cached) -------

    def _mod_icon_cache_path(self) -> Path:
        return self.builds.root / ".content-icons.json"

    def _load_mod_icon_cache(self) -> dict[str, Any]:
        path = self._mod_icon_cache_path()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save_mod_icon_cache(self, cache: dict[str, Any]) -> None:
        path = self._mod_icon_cache_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
            tmp.replace(path)
        except Exception:
            logger.debug("Не удалось сохранить кэш иконок модов", exc_info=True)

    # --- which project each installed file came from (disk-verified) --------

    INSTALLED_FILES_KEY = "_installed_files"

    def _installed_section(self, cache: dict[str, Any]) -> dict[str, Any]:
        section = cache.get(self.INSTALLED_FILES_KEY)
        return section if isinstance(section, dict) else {}

    def _remember_installed_file(
        self, cache: dict[str, Any], build_id: str, content_type: str, filename: str, project_id: str
    ) -> None:
        project_id = str(project_id or "")
        filename = os.path.basename(str(filename or ""))
        if not build_id or not filename or not project_id:
            return
        section = self._installed_section(cache)
        section[f"{build_id}:{content_type}"] = dict(
            section.get(f"{build_id}:{content_type}") or {}, **{filename: project_id}
        )
        cache[self.INSTALLED_FILES_KEY] = section

    def _forget_installed_files(
        self, build_id: str, content_type: str, names: tuple[str, ...]
    ) -> None:
        cache = self._load_mod_icon_cache()
        section = self._installed_section(cache)
        key = f"{build_id}:{content_type}"
        stored = section.get(key)
        if not isinstance(stored, dict) or not names:
            return
        dropped = {str(name).lower() for name in names}
        kept = {
            name: pid
            for name, pid in stored.items()
            if str(name).lower() not in dropped
            and f"{str(name).lower()}.disabled" not in dropped
        }
        if kept == stored:
            return
        section[key] = kept
        cache[self.INSTALLED_FILES_KEY] = section
        self._save_mod_icon_cache(cache)

    def _installed_index(self, build_id: str, content_type: str) -> dict[str, str]:
        """filename -> Modrinth project_id, limited to files present on disk."""
        cache = self._load_mod_icon_cache()
        section = self._installed_section(cache)
        key = f"{build_id}:{content_type}"
        stored = section.get(key)
        if not isinstance(stored, dict):
            return {}
        try:
            present = {
                path.name.lower()
                for path in self.builds.mods_dir(build_id, content_type).iterdir()
                if path.is_file()
            }
        except OSError:
            present = set()
        alive: dict[str, str] = {}
        for name, project_id in stored.items():
            pid = str(project_id or "")
            lowered = str(name).lower()
            if not pid:
                continue
            if lowered in present or f"{lowered}.disabled" in present:
                alive[str(name)] = pid
        known = {str(build.get("id") or "") for build in self.builds.list()}
        trimmed = {
            key: value
            for key, value in section.items()
            if str(key).split(":", 1)[0] in known
        }
        if alive != stored:
            # The file was removed by hand, by another launcher copy or by a
            # version delete — the cached project id must not outlive it.
            if alive:
                trimmed[key] = alive
            else:
                trimmed.pop(key, None)
        if trimmed != section:
            cache[self.INSTALLED_FILES_KEY] = trimmed
            self._save_mod_icon_cache(cache)
        return alive

    def _content_icon_data(self, build_id: str, content_type: str, digest: str) -> str:
        folder = self.builds.profile_dir(build_id) / ".icons" / content_type
        for suffix, mime in ((".png", "image/png"), (".jpg", "image/jpeg"), (".webp", "image/webp")):
            path = folder / f"{digest}{suffix}"
            try:
                data = path.read_bytes()
            except OSError:
                continue
            if len(data) <= 2 * 1024 * 1024:
                return f"data:{mime};base64," + base64.b64encode(data).decode("ascii")
        return ""

    def identify_mods(
        self, files: list[str] | None = None, content_type: str = "mod", expected_build_id: str = ""
    ) -> dict[str, Any]:
        """Resolve cached or Modrinth icons for files in the active build."""
        try:
            content_type = self._content_type(content_type)
            build = self._content_build(expected_build_id)
            mods_dir = self.builds.mods_dir(str(build["id"]), content_type)
        except (ValueError, RuntimeError) as exc:
            return self._fail(str(exc))
        build_id = str(build["id"])
        wanted: list[Path] = []
        display_names: dict[str, str] = {}
        for name in files or []:
            original = os.path.basename(str(name or ""))
            base = original
            if base.lower().endswith(".disabled"):
                base = base[: -len(".disabled")]
            if not base.lower().endswith(CONTENT_SUFFIXES[content_type]):
                continue
            path = mods_dir / original
            if not path.is_file() and base != original:
                path = mods_dir / base
            if path.is_file():
                wanted.append(path)
                display_names[path.name] = original
        cache = self._load_mod_icon_cache()
        result: dict[str, Any] = {}
        pending: list[tuple[str, str, str]] = []
        for path in wanted:
            try:
                digest = hashlib.sha1(path.read_bytes()).hexdigest()
            except OSError:
                continue
            cache_key = f"{build_id}:{content_type}:{digest}"
            info = cache.get(cache_key)
            if not isinstance(info, dict):
                info = {}
            icon_data = info.get("icon_data") or self._content_icon_data(build_id, content_type, digest)
            if icon_data:
                info = dict(info, icon_data=icon_data)
            if info:
                cache[cache_key] = info
                result[display_names.get(path.name, path.name)] = info
            else:
                pending.append((path.name, digest, cache_key))
        project_ids: list[str] = []
        project_by_file: dict[str, str] = {}
        for file, digest, _ in pending:
            try:
                version = self._modrinth_get(f"/version_file/{digest}", {"algorithm": "sha1"})
            except Exception as exc:
                logger.debug("Modrinth: %s не опознан: %s", file, exc)
                continue
            pid = str(version.get("project_id") or "")
            if pid:
                project_by_file[file] = pid
                if pid not in project_ids:
                    project_ids.append(pid)
        projects: dict[str, dict[str, Any]] = {}
        if project_ids:
            try:
                data = self._modrinth_get("/projects", {"ids": json.dumps(project_ids)})
                for item in data or []:
                    projects[str(item.get("id") or "")] = item
            except Exception as exc:
                logger.debug("Modrinth: батч проектов не получен: %s", exc)
        for file, digest, cache_key in pending:
            pid = project_by_file.get(file, "")
            project = projects.get(pid) or {}
            info = {
                "icon_url": str(project.get("icon_url") or ""),
                "icon_data": self._content_icon_data(build_id, content_type, digest),
                "title": str(project.get("title") or ""),
                "slug": str(project.get("slug") or ""),
                "project_id": pid,
            }
            if pid:
                cache[cache_key] = info
                result[display_names.get(file, file)] = info
        section_key = f"{build_id}:{content_type}"
        section_before = dict(self._installed_section(cache).get(section_key) or {})
        for shown, info in result.items():
            self._remember_installed_file(
                cache, build_id, content_type, shown, str((info or {}).get("project_id") or "")
            )
        if pending or dict(self._installed_section(cache).get(section_key) or {}) != section_before:
            self._save_mod_icon_cache(cache)
        return self._ok(items=result, build_id=build_id, content_type=content_type)

    def _content_file(
        self, filename: str, content_type: str, expected_build_id: str = ""
    ) -> Path:
        content_type = self._content_type(content_type)
        name = os.path.basename(filename or "")
        lower = name.lower()
        if lower.endswith(".disabled"):
            lower = lower[: -len(".disabled")]
        if not lower.endswith(CONTENT_SUFFIXES[content_type]):
            raise ValueError("Недопустимое имя файла контента.")
        mods_dir = self._mods_dir(content_type, expected_build_id)
        path = mods_dir / name
        if path.parent != mods_dir or not path.is_file():
            raise FileNotFoundError("Файл контента не найден.")
        return path

    def toggle_mod(
        self, filename: str, content_type: str = "mod", expected_build_id: str = ""
    ) -> dict[str, Any]:
        try:
            build = self._content_build(expected_build_id)
            path = self._content_file(filename, content_type, str(build["id"]))
            if path.name.lower().endswith(".disabled"):
                target = path.with_name(path.name[: -len(".disabled")])
                disabled = False
            else:
                target = path.with_name(path.name + ".disabled")
                disabled = True
            os.replace(path, target)
        except (ValueError, RuntimeError, FileNotFoundError) as exc:
            return self._fail(str(exc))
        except OSError as exc:
            return self._fail(f"Не удалось переименовать файл: {exc}")
        self.builds.refresh_published(str(build["id"]), removed=(path.name,))
        return self._ok(
            disabled=disabled,
            file=target.name,
            content_type=content_type,
            build_id=str(build["id"]),
        )
    def delete_mod(
        self, filename: str, content_type: str = "mod", expected_build_id: str = ""
    ) -> dict[str, Any]:
        try:
            content_type = self._content_type(content_type)
            build = self._content_build(expected_build_id)
            path = self._content_file(filename, content_type, str(build["id"]))
            path.unlink()
        except (ValueError, RuntimeError, FileNotFoundError) as exc:
            return self._fail(str(exc))
        except OSError as exc:
            return self._fail(f"Не удалось удалить файл: {exc}")
        self.builds.refresh_published(str(build["id"]), removed=(path.name,))
        self._forget_installed_files(str(build["id"]), content_type, (path.name,))
        return self._ok(content_type=content_type, build_id=str(build["id"]))

    # -------------------------------------------------- mods compatibility

    def _modrinth_version_info(self, digest: str) -> dict[str, Any] | None:
        if not digest:
            return None
        now = time.time()
        cached = self._mod_version_cache.get(digest)
        if isinstance(cached, tuple) and now - cached[0] < 86400:
            return cached[1]
        info: dict[str, Any] | None = None
        try:
            version = self._modrinth_get(f"/version_file/{digest}", {"algorithm": "sha1"})
            info = {
                "project_id": str(version.get("project_id") or ""),
                "version_number": str(version.get("version_number") or ""),
                "dependencies": [
                    {
                        "project_id": str(dep.get("project_id") or ""),
                        "type": str(dep.get("dependency_type") or ""),
                    }
                    for dep in version.get("dependencies") or []
                    if isinstance(dep, dict)
                ],
            }
        except Exception as exc:
            logger.debug("Modrinth: хэш %s не опознан: %s", digest[:8], exc)
        self._mod_version_cache[digest] = (now, info)
        return info

    def _modrinth_titles(self, project_ids: list[str]) -> dict[str, str]:
        titles: dict[str, str] = {}
        unique = [pid for pid in dict.fromkeys(project_ids) if pid][:60]
        for start in range(0, len(unique), 40):
            chunk = unique[start : start + 40]
            try:
                data = self._modrinth_get("/projects", {"ids": json.dumps(chunk)})
            except Exception as exc:
                logger.debug("Modrinth: названия проектов не получены: %s", exc)
                continue
            for item in data or []:
                titles[str(item.get("id") or "")] = str(
                    item.get("title") or item.get("slug") or ""
                )
        return titles

    def _compat_report(self, build: dict[str, Any]) -> dict[str, Any]:
        build_id = str(build["id"])
        mods_dir = self.builds.mods_dir(build_id, "mod")
        try:
            candidates = sorted(mods_dir.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            candidates = []
        entries: list[dict[str, Any]] = []
        for path in candidates:
            if not path.is_file():
                continue
            name = path.name
            disabled = name.lower().endswith(".disabled")
            real = path.with_name(name[: -len(".disabled")]) if disabled else path
            if real.suffix.lower() != ".jar":
                continue
            entries.append({"file": name, "path": real, "disabled": disabled, "info": None})
        for entry in entries:
            if entry["disabled"]:
                continue
            try:
                digest = hashlib.sha1(entry["path"].read_bytes()).hexdigest()
            except OSError:
                continue
            entry["info"] = self._modrinth_version_info(digest)
        enabled = [entry for entry in entries if not entry["disabled"]]
        installed_ids = {
            entry["info"]["project_id"]
            for entry in enabled
            if entry["info"] and entry["info"]["project_id"]
        }
        missing: dict[str, dict[str, Any]] = {}
        for entry in enabled:
            info = entry["info"]
            if not info:
                continue
            for dep in info["dependencies"]:
                if dep["type"] != "required" or not dep["project_id"]:
                    continue
                if dep["project_id"] in installed_ids:
                    continue
                item = missing.setdefault(
                    dep["project_id"], {"project_id": dep["project_id"], "required_by": []}
                )
                if entry["file"] not in item["required_by"]:
                    item["required_by"].append(entry["file"])
        by_project: dict[str, list[str]] = {}
        for entry in enabled:
            info = entry["info"]
            if info and info["project_id"]:
                by_project.setdefault(info["project_id"], []).append(entry["file"])
        duplicates = [
            {"project_id": pid, "files": files}
            for pid, files in by_project.items()
            if len(files) > 1
        ]
        titles = self._modrinth_titles(
            [*missing.keys(), *(dup["project_id"] for dup in duplicates)]
        )
        for item in missing.values():
            item["title"] = titles.get(item["project_id"]) or item["project_id"][:8]
            item["required_by"].sort()
        for dup in duplicates:
            dup["title"] = titles.get(dup["project_id"]) or dup["files"][0]
        names = [entry["path"].name.lower() for entry in enabled]
        has_optifine = any(name.startswith("optifine") or "optifine_" in name for name in names)
        has_sodium = any(name.startswith("sodium") for name in names)
        has_iris = any(name.startswith("iris") for name in names)
        conflicts: list[dict[str, Any]] = []
        if has_optifine and has_sodium:
            conflicts.append(
                {
                    "severity": "error",
                    "text_ru": "OptiFine и Sodium несовместимы — оставьте что-то одно.",
                    "text_en": "OptiFine and Sodium conflict — keep only one.",
                }
            )
        if has_optifine and has_iris:
            conflicts.append(
                {
                    "severity": "error",
                    "text_ru": "OptiFine и Iris несовместимы — оставьте что-то одно.",
                    "text_en": "OptiFine and Iris conflict — keep only one.",
                }
            )
        for dup in duplicates:
            conflicts.append(
                {
                    "severity": "warning",
                    "text_ru": f"Две версии мода «{dup['title']}»: {', '.join(dup['files'])}.",
                    "text_en": f"Two versions of «{dup['title']}»: {', '.join(dup['files'])}.",
                    "files": dup["files"],
                }
            )
        count = len(enabled)
        load = "light" if count <= 15 else "medium" if count <= 30 else "high"
        ram = modpack_catalog.PACK_RAM.get(load, {})
        loader = str(build.get("loader") or "vanilla")
        return {
            "build_id": build_id,
            "build_name": str(build.get("name") or ""),
            "mc_version": str(build.get("mc_version") or ""),
            "loader": loader,
            "loader_base": base_loader(loader),
            "loader_name": LOADER_NAMES.get(loader, loader.title()),
            "mod_count": count,
            "disabled_count": len(entries) - count,
            "checked": sum(1 for entry in enabled if entry["info"]),
            "load": load,
            "load_ru": str(ram.get("ru") or ""),
            "load_en": str(ram.get("en") or ""),
            "missing": sorted(missing.values(), key=lambda item: item["title"].lower()),
            "duplicates": duplicates,
            "conflicts": conflicts,
        }

    def get_mods_compat(self, expected_build_id: str = "") -> dict[str, Any]:
        try:
            build = self._content_build(expected_build_id)
        except RuntimeError as exc:
            return self._fail(str(exc))
        try:
            report = self._compat_report(build)
        except Exception as exc:
            logger.exception("Проверка совместимости не удалась")
            return self._fail(f"Не удалось проверить совместимость: {exc}")
        return self._ok(compat=report)

    def install_missing_deps(self, expected_build_id: str = "") -> dict[str, Any]:
        busy = self._busy_message()
        if busy:
            return self._fail(busy)
        try:
            build = self._content_build(expected_build_id)
        except RuntimeError as exc:
            return self._fail(str(exc))
        build_id = str(build["id"])
        try:
            report = self._compat_report(build)
        except Exception as exc:
            logger.exception("Проверка зависимостей не удалась")
            return self._fail(f"Не удалось проверить зависимости: {exc}")
        missing = report["missing"]
        if not missing:
            return self._ok(installed=[], message="Все обязательные зависимости на месте.")
        loader = report["loader_base"]
        if loader not in ("fabric", "forge", "neoforge", "quilt"):
            return self._fail("Для этой сборки нельзя ставить моды Modrinth.")
        game_version = report["mc_version"]
        self._content_cancel.clear()
        self._mods_busy = True
        installed: list[str] = []
        failed: list[str] = []
        cancelled = False
        self._download_begin("content", f"Зависимости сборки · {len(missing)} модов")
        self.reporter.reset(f"Установка модов 0/{len(missing)}…")
        self.reporter.set_max(len(missing))
        try:
            for position, item in enumerate(missing, start=1):
                if self._content_cancel.is_set():
                    cancelled = True
                    break
                project_id = item["project_id"]
                self.reporter.set_status(
                    f"Установка модов {position}/{len(missing)} · {item['title']}"
                )
                try:
                    picked = self._pick_modrinth_version(project_id, loader, game_version, "mod")
                    if picked is None:
                        failed.append(item["title"])
                        continue
                    file = picked["file"]
                    name = self._download_mod_file(
                        build_id, "mod", str(file.get("url") or ""),
                        str(file.get("filename") or f"{project_id}.jar"),
                    )
                    installed.append(name)
                except DownloadCancelled:
                    cancelled = True
                    break
                except Exception as exc:
                    logger.info("Зависимость %s не установлена: %s", item["title"], exc)
                    failed.append(item["title"])
                self.reporter.set_progress(position)
            if installed:
                self.builds.refresh_published(build_id)
        finally:
            self._mods_busy = False
        if cancelled:
            self._download_finish("cancelled", "Установка зависимостей отменена.")
            self._set_status("Отменено", "Установка зависимостей отменена.", "idle")
            return self._fail("Загрузка отменена.")
        self._download_finish("done", f"Установлено зависимостей: {len(installed)}")
        return self._ok(
            installed=installed,
            failed=failed,
            build_id=build_id,
            compat=self._compat_report(build),
            message=(
                f"Установлено зависимостей: {len(installed)}."
                if installed
                else "Не удалось установить зависимости."
            ),
        )

    # --------------------------------------------------- friends skin heads

    def _refresh_friend_heads(self) -> None:
        try:
            skins = self.skins_service.pull_skins()
        except Exception as exc:
            logger.debug("Скины друзей недоступны: %s", exc)
            return
        heads: dict[str, str] = {}
        for skin in skins:
            if not skin.nickname or not skin.png:
                continue
            try:
                head = head_avatar(skin.png, 32)
                buffer = io.BytesIO()
                head.save(buffer, format="PNG")
                heads[skin.nickname] = (
                    "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
                )
            except Exception:
                logger.debug("Не удалось собрать аватар друга %s", skin.nickname, exc_info=True)
        with self._lock:
            # Своя картинка друга важнее головы скина: она и есть его профиль.
            snapshot = self._friends_snapshot
            for friend in (snapshot.friends if snapshot else []):
                if friend.nickname and getattr(friend, "avatar_url", ""):
                    heads[friend.nickname] = friend.avatar_url
            self._friend_heads = heads
            self._friend_heads_at = time.time()

    def get_friend_heads(self) -> dict[str, Any]:
        with self._lock:
            stale = time.time() - self._friend_heads_at > 120
        if stale:
            threading.Thread(
                target=self._refresh_friend_heads, name="nova-friend-heads", daemon=True
            ).start()
        with self._lock:
            return self._ok(heads=dict(self._friend_heads))

    # ------------------------------------------------------------------ chat

    def _chat_init(self) -> None:
        if not hasattr(self, "_chat_lock"):
            self._chat_lock = threading.RLock()
            self._chat_cache: dict[str, list[dict[str, Any]]] = {}
            self._chat_last_seen = self.config.chat_state["last_seen"] or ""
            self._chat_poll_started = False

    def _dm_key(self, peer_id: str) -> str:
        """Canonical key of a private thread: dm:<smaller_uuid>:<larger_uuid>.

        Both players must derive the same string from their opposite points of
        view, otherwise each side writes to its own half of the conversation
        and the chat silently stays one-way.
        """
        me = str(self.friends.identity.get("id") or "")
        peer = str(peer_id or "")
        if not me or not peer:
            return f"dm:{peer}"
        low, high = sorted([me, peer])
        return f"dm:{low}:{high}"

    def _chat_canonical(self, conversation: str, peer_hint: str = "") -> str:
        """Map legacy ``dm:<other_uuid>`` keys onto the canonical pair key."""
        value = (conversation or "general").strip()
        if not value.startswith("dm:"):
            return value
        me = str(self.friends.identity.get("id") or "")
        parts = [part for part in value[3:].split(":") if part]
        if len(parts) >= 2:
            low, high = sorted(parts[:2])
            return f"dm:{low}:{high}"
        if len(parts) == 1 and parts[0]:
            # A single id names the *other* player; when it is our own id the
            # row came from the peer, so the sender fills in the pair.
            peer = parts[0] if parts[0] != me else (peer_hint or parts[0])
            return self._dm_key(peer)
        return value

    def _chat_wire_key(self, conversation: str) -> str:
        """Key sent to PostgREST: the legacy ``dm:<peer>`` shape.

        Deployed database functions cast the part after ``dm:`` straight to
        uuid, so a canonical pair key would fail on an un-migrated Supabase.
        ``nova_send_message`` in supabase_chat.sql rewrites this to the
        canonical pair key server-side once the schema is updated.
        """
        value = (conversation or "general").strip()
        if not value.startswith("dm:"):
            return value
        parts = [part for part in value[3:].split(":") if part]
        if len(parts) != 2:
            return value
        me = str(self.friends.identity.get("id") or "")
        peer = parts[1] if parts[0] == me else parts[0]
        return f"dm:{peer}" if peer else value

    def _chat_normalize(self, item: dict[str, Any]) -> dict[str, Any]:
        sender_id = str(item.get("sender_id") or "")
        return {
            "id": str(item.get("id") or ""),
            "conversation": self._chat_canonical(
                str(item.get("conversation") or ""), sender_id
            ),
            "sender_id": sender_id,
            "sender_nickname": str(item.get("sender_nickname") or ""),
            "body": str(item.get("body") or ""),
            "created_at": str(item.get("created_at") or ""),
            "mine": sender_id == self.friends.identity["id"],
        }

    def _chat_merge(self, messages: list[dict[str, Any]]) -> None:
        with self._chat_lock:
            for message in messages:
                cache = self._chat_cache.setdefault(message["conversation"], [])
                if any(item["id"] == message["id"] for item in cache):
                    continue
                cache.append(message)
            for cache in self._chat_cache.values():
                cache.sort(key=lambda item: item["created_at"])
                del cache[:-120]

    def _chat_unread_counts(self) -> dict[str, int]:
        with self._chat_lock:
            last_read = self.config.chat_state["last_read"]
            unread: dict[str, int] = {}
            for conversation, cache in self._chat_cache.items():
                if not conversation.startswith("dm:"):
                    continue
                marker = last_read.get(conversation, "")
                count = sum(
                    1
                    for item in cache
                    if not item["mine"] and item["created_at"] > marker
                )
                if count:
                    unread[conversation] = count
            return unread

    def _chat_conversations(self) -> list[dict[str, Any]]:
        conversations: list[dict[str, Any]] = []
        snapshot = self._friends_snapshot
        if snapshot:
            for friend in snapshot.friends:
                conversations.append(
                    {
                        "key": self._dm_key(friend.id),
                        "title": friend.nickname,
                        "type": "dm",
                        "friend_id": friend.id,
                        "status": friend.status,
                    }
                )
        return conversations

    def _chat_error(self, exc: Exception) -> str:
        message = str(exc) if isinstance(exc, FriendsError) else friendly_error(exc)
        if "нет функций" in message or "supabase_schema" in message or "404" in message:
            message = (
                "Функции чата не найдены на сервере. Выполните supabase_chat.sql "
                "в Supabase SQL Editor (кнопка «Открыть SQL-схему чата» выше)."
            )
        return message

    def poll_chat(self) -> dict[str, Any]:
        """Incremental chat poll: new messages + unread badges + dialog list."""
        self._chat_init()
        if not self.friends.configured:
            return self._fail("Сначала подключите Supabase.")
        # The chat is the friend-facing page: keep the friend list itself fresh
        # (new friends appear as dialogs within one poll tick).
        if time.time() - self._friends_synced_at > 5:
            self._refresh_friends_async()
        try:
            data = self.friends._rpc(
                "nova_poll_messages",
                {
                    "p_id": self.friends.identity["id"],
                    "p_secret": self.friends.identity["secret"],
                    "p_since": self._chat_last_seen or None,
                    "p_limit": 300,
                },
            )
        except Exception as exc:
            return self._fail(self._chat_error(exc))
        messages = [self._chat_normalize(item) for item in (data.get("messages") or [])]
        with self._chat_lock:
            self._chat_merge(messages)
            server_time = str(data.get("server_time") or "")
            if server_time:
                self._chat_last_seen = server_time
                self.config.chat_set_last_seen(server_time)
                try:
                    self._save()
                except Exception:
                    logger.debug("Не удалось сохранить состояние чата", exc_info=True)
        unread = self._chat_unread_counts()
        return self._ok(
            conversations=self._chat_conversations(),
            unread=unread,
            unread_total=sum(unread.values()),
            new_messages=messages,
        )

    def get_chat_messages(self, conversation: str) -> dict[str, Any]:
        self._chat_init()
        if not self.friends.configured:
            return self._fail("Сначала подключите Supabase.")
        conversation = self._chat_canonical(conversation)
        try:
            data = self.friends._rpc(
                "nova_get_messages",
                {
                    "p_id": self.friends.identity["id"],
                    "p_secret": self.friends.identity["secret"],
                    "p_conversation": self._chat_wire_key(conversation),
                    "p_limit": 80,
                },
            )
        except Exception as exc:
            return self._fail(self._chat_error(exc))
        messages = [self._chat_normalize(item) for item in (data.get("messages") or [])]
        with self._chat_lock:
            self._chat_merge(messages)
            cached = list(self._chat_cache.get(conversation, []))
        self.config.chat_mark_read(conversation, datetime.now(timezone.utc).isoformat())
        self._save()
        return self._ok(
            conversation=conversation,
            # Ascending time: oldest on top, newest above the input (Telegram-style).
            messages=list(cached[-80:]),
            unread=self._chat_unread_counts(),
        )

    def send_chat_message(self, conversation: str, body: str) -> dict[str, Any]:
        self._chat_init()
        if not self.friends.configured:
            return self._fail("Сначала подключите Supabase.")
        conversation = self._chat_canonical(conversation)
        if not conversation.startswith("dm:"):
            return self._fail("Общий чат отключён: выберите личный диалог с другом.")
        body = (body or "").strip()
        if not body:
            return self._fail("Сообщение пустое.")
        if len(body) > 1000:
            return self._fail("Сообщение слишком длинное (до 1000 символов).")
        try:
            data = self.friends._rpc(
                "nova_send_message",
                {
                    "p_id": self.friends.identity["id"],
                    "p_secret": self.friends.identity["secret"],
                    "p_conversation": self._chat_wire_key(conversation),
                    "p_body": body,
                },
            )
        except Exception as exc:
            return self._fail(self._chat_error(exc))
        if data.get("ok") is False:
            return self._fail(self.friends._error_text(str(data.get("error") or "")))
        message = self._chat_normalize(data.get("message") or {})
        with self._chat_lock:
            self._chat_merge([message])
        return self._ok(message=message)

    def open_chat_sql(self) -> dict[str, Any]:
        try:
            path = resource_path("supabase_chat.sql")
            open_system_path(path)
        except OSError as exc:
            return self._fail(friendly_error(exc))
        return self._ok(path=str(path))
