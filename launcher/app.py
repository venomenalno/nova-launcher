from __future__ import annotations

import logging
import os
import queue
import threading
from pathlib import Path
from tkinter import messagebox
from typing import Any, Callable

import customtkinter as ctk

from .config import (
    APP_NAME,
    APP_VERSION,
    CONFIG_FILE,
    Config,
    validate_nickname,
)
from .dialogs import ErrorDialog, LoaderDialog
from .friends import (
    Friend,
    FriendsError,
    FriendsService,
    FriendRequest,
    UserSearchResult,
)
from .friends_page import FriendsPage
from .pages import HomePage, SettingsPage, VersionsPage
from .server_manager import SERVER_CORE_LABELS, ServerManager, ServerState, normalize_core
from .skin_render import head_avatar
from .skins import SkinsService, build_javaagent
from .skins_page import SkinsPage
from .service import (
    InstalledProfile,
    LauncherService,
    ProgressReporter,
    ServiceError,
    VersionEntry,
    error_details,
    friendly_error,
)
from .theme import COLORS, apply_theme, font, make_avatar, make_logo, set_window_icon
from .widgets import NavButton


logger = logging.getLogger("nova.app")

WINDOW_WIDTH = 1200
WINDOW_HEIGHT = 790


class NovaLauncher(ctk.CTk):
    def __init__(self):
        apply_theme()
        super().__init__(fg_color=COLORS["bg"])
        self.title("NOVA Launcher — Minecraft")
        self.geometry(f"{WINDOW_WIDTH}x{WINDOW_HEIGHT}")
        self.minsize(1120, 720)
        set_window_icon(self)

        self.config = Config.load()
        self.service = LauncherService(self.config)
        self.friends = FriendsService(self.config)
        self.server = ServerManager(self.service)
        self.skins_service = SkinsService(self.config, self.friends)
        self._skin_server = None
        self.reporter = ProgressReporter()
        self._queue: queue.Queue = queue.Queue()
        self._busy = False
        self._game_running = False
        self._game_process = None
        self._game_log_path: Path | None = None
        self._latest_game_line = ""
        self._last_game_line_shown = ""
        self._game_lock = threading.Lock()
        self._selected_profile: InstalledProfile | None = None
        self._selected_installed = False
        self._profiles: list[InstalledProfile] = []
        self._versions_loading = False
        self._installed_loading = False
        self._save_job: str | None = None
        self._error_dialog: ErrorDialog | None = None
        self._loader_dialog: LoaderDialog | None = None
        self._current_page = "home"
        self._closing = False
        self._avatar_image = make_avatar(self.config.nickname, 38)
        self._friends_refreshing = False
        self._friends_snapshot = None
        self._friends_last_error = ""
        self._friends_action_busy = False
        self._server_state = self.server.state()
        self._server_signature: tuple = ()
        self._server_was_running = False
        self._server_tick = 0
        self._last_launch_server = ""

        self._build_layout()
        self._profiles = self.service.installed_profiles()
        self._selected_profile = self._initial_profile()
        self._selected_installed = bool(
            self._selected_profile and self.service.is_installed(self._selected_profile.installed_id)
        )
        self._apply_all_profile_views()
        self._update_account_views()

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind("<Control-r>", lambda _event: self.refresh_versions_clicked())

        self._center_window()
        self.after(120, self._poll)
        self.after(1200, self._friends_tick)
        self.friends_page.set_server_state(self._server_state)
        if self.service.catalog.is_stale:
            self.after(350, lambda: self._refresh_versions_async(notify=False))
        logger.info(
            "Лаунчер запущен. config=%s, game_dir=%s, профилей=%s",
            CONFIG_FILE,
            self.config.game_dir,
            len(self._profiles),
        )

    # ------------------------------------------------------------------ layout

    def _build_layout(self) -> None:
        self.grid_columnconfigure(0, minsize=232)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self.sidebar = ctk.CTkFrame(self, width=232, corner_radius=0, fg_color=COLORS["sidebar"])
        self.sidebar.grid(row=0, column=0, sticky="nsew")
        self.sidebar.grid_propagate(False)
        self.sidebar.grid_columnconfigure(0, weight=1)
        self.sidebar.grid_rowconfigure(3, weight=1)
        self._build_sidebar()

        self.content = ctk.CTkFrame(self, corner_radius=0, fg_color=COLORS["bg"])
        self.content.grid(row=0, column=1, sticky="nsew")
        self.content.grid_columnconfigure(0, weight=1)
        self.content.grid_rowconfigure(0, weight=1)

        self.home = HomePage(self.content, self)
        self.friends_page = FriendsPage(
            self.content,
            self,
            self.service.catalog.release_ids()[:80],
        )
        self.skins_page = SkinsPage(self.content, self)
        self.versions_page = VersionsPage(self.content, self)
        self.settings_page = SettingsPage(self.content, self)
        self.pages = {
            "home": self.home,
            "friends": self.friends_page,
            "skins": self.skins_page,
            "versions": self.versions_page,
            "settings": self.settings_page,
        }
        for page in self.pages.values():
            page.grid(row=0, column=0, sticky="nsew")
            page.grid_remove()
        self.show_page("home")

    def _build_sidebar(self) -> None:
        brand = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        brand.grid(row=0, column=0, sticky="ew", padx=18, pady=(24, 26))
        brand.grid_columnconfigure(1, weight=1)
        logo = ctk.CTkLabel(brand, text="", image=make_logo(50))
        logo.grid(row=0, column=0, rowspan=2, sticky="w", padx=(0, 10))
        ctk.CTkLabel(
            brand,
            text="NOVA",
            font=font(20, "bold"),
            text_color=COLORS["text"],
            anchor="w",
        ).grid(row=0, column=1, sticky="w")
        ctk.CTkLabel(
            brand,
            text="MINECRAFT LAUNCHER",
            font=font(7, "bold"),
            text_color=COLORS["dim"],
            anchor="w",
        ).grid(row=1, column=1, sticky="w")

        ctk.CTkLabel(
            self.sidebar,
            text="НАВИГАЦИЯ",
            font=font(8, "bold"),
            text_color=COLORS["dim"],
            anchor="w",
        ).grid(row=1, column=0, sticky="w", padx=26, pady=(0, 7))

        nav = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        nav.grid(row=2, column=0, sticky="ew", padx=14)
        nav.grid_columnconfigure(0, weight=1)
        self.nav_buttons: dict[str, NavButton] = {}
        for index, (key, label) in enumerate(
            [
                ("home", "Главная"),
                ("friends", "Друзья"),
                ("skins", "Скины"),
                ("versions", "Версии"),
                ("settings", "Настройки"),
            ]
        ):
            button = NavButton(nav, label, lambda page=key: self.show_page(page))
            button.grid(row=index, column=0, sticky="ew", pady=2)
            self.nav_buttons[key] = button

        ctk.CTkFrame(self.sidebar, height=1, fg_color=COLORS["border_soft"]).grid(
            row=4, column=0, sticky="ew", padx=22, pady=(0, 14)
        )

        self.sidebar_version = ctk.CTkLabel(
            self.sidebar,
            text="",
            font=font(9),
            text_color=COLORS["dim"],
            anchor="w",
        )
        self.sidebar_version.grid(row=5, column=0, sticky="w", padx=26, pady=(0, 8))

        self.account_card = ctk.CTkFrame(
            self.sidebar,
            fg_color=COLORS["card_alt"],
            corner_radius=14,
            border_width=1,
            border_color=COLORS["border"],
        )
        self.account_card.grid(row=6, column=0, sticky="ew", padx=14, pady=(0, 14))
        self.account_card.grid_columnconfigure(1, weight=1)
        self.sidebar_avatar = ctk.CTkLabel(self.account_card, text="", image=self._avatar_image)
        self.sidebar_avatar.grid(row=0, column=0, rowspan=2, padx=(12, 9), pady=11)
        self.sidebar_name = ctk.CTkLabel(
            self.account_card,
            text=self.config.nickname,
            font=font(11, "bold"),
            text_color=COLORS["text"],
            anchor="w",
        )
        self.sidebar_name.grid(row=0, column=1, sticky="sw", pady=(10, 0))
        self.sidebar_mode = ctk.CTkLabel(
            self.account_card,
            text="Оффлайн-аккаунт",
            font=font(8),
            text_color=COLORS["dim"],
            anchor="w",
        )
        self.sidebar_mode.grid(row=1, column=1, sticky="nw", pady=(0, 10))
        for widget in (self.account_card, self.sidebar_avatar, self.sidebar_name, self.sidebar_mode):
            widget.bind("<Button-1>", lambda _event: self._account_clicked())

        ctk.CTkLabel(
            self.sidebar,
            text=f"v{APP_VERSION}  ·  портативный режим",
            font=font(8),
            text_color=COLORS["dim"],
            anchor="w",
        ).grid(row=7, column=0, sticky="w", padx=26, pady=(0, 18))

    def _center_window(self) -> None:
        self.update_idletasks()
        # winfo_width() reports Tk's default 200x200 until the window is mapped,
        # so use the requested dimensions instead of the current widget size.
        width = WINDOW_WIDTH
        height = WINDOW_HEIGHT
        x = max(0, (self.winfo_screenwidth() - width) // 2)
        y = max(0, (self.winfo_screenheight() - height) // 2 - 24)
        self.geometry(f"{width}x{height}+{x}+{y}")

    # ------------------------------------------------------------------- pages

    def show_page(self, name: str) -> None:
        if name not in self.pages:
            return
        for page in self.pages.values():
            page.grid_remove()
        page = self.pages[name]
        page.grid(row=0, column=0, sticky="nsew")
        page.tkraise()
        self._current_page = name
        for key, button in self.nav_buttons.items():
            button.set_active(key == name)
        if name == "versions":
            self.versions_page.set_data(
                self.service.catalog.versions,
                self._profiles,
                self._selected_profile,
            )
        elif name == "settings":
            self.settings_page.on_show()
        elif name == "friends":
            self.friends_page.on_show()
        elif name == "skins":
            self.skins_page.on_show()
        titles = {
            "home": "Главная",
            "friends": "Друзья",
            "skins": "Скины",
            "versions": "Версии",
            "settings": "Настройки",
        }
        self.title(f"{titles.get(name, APP_NAME)} · NOVA Launcher")

    def _account_clicked(self) -> None:
        self.show_page("home")
        self.after(60, self.home.nickname_combo.focus_set)

    # ------------------------------------------------------------- selection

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

    def _set_profile(self, profile: InstalledProfile, save: bool = True) -> None:
        self._selected_profile = profile
        self._selected_installed = self.service.is_installed(profile.installed_id)
        if save:
            self.config.selected_profile = profile.to_dict()
            self.schedule_save()
        self._apply_all_profile_views()

    def _apply_all_profile_views(self) -> None:
        profile = self._selected_profile
        if profile:
            self._selected_installed = self.service.is_installed(profile.installed_id)
            self.home.set_profile(profile, self._selected_installed)
            version_text = profile.label or profile.mc_version or profile.installed_id
            self.sidebar_version.configure(text=f"Сборка: {version_text}")
        else:
            self._selected_installed = False
            self.home.set_profile(
                InstalledProfile(installed_id="", mc_version="", label="Выберите версию"),
                False,
            )
            self.sidebar_version.configure(text="Сборка не выбрана")
        self.versions_page.set_data(
            self.service.catalog.versions,
            self._profiles,
            profile,
        )

    def choose_installed_id(self, entry: VersionEntry) -> None:
        if not self.service.is_installed(entry.id):
            self.install_vanilla(entry)
            return
        profile = self.service.profile_from_installed(entry.id, fallback_base=entry.id)
        self.select_installed_profile(profile)

    def select_installed_profile(self, profile: InstalledProfile) -> None:
        if self._busy or self._game_running:
            self._notify_blocked()
            return
        self._set_profile(profile)
        self.show_page("home")
        self.home.set_status("Сборка выбрана", profile.label or profile.installed_id, "success")
        logger.info("Выбрана сборка %s", profile.installed_id)

    def install_vanilla(self, entry: VersionEntry | str) -> None:
        version = entry.id if isinstance(entry, VersionEntry) else str(entry)
        if self._busy or self._game_running:
            self._notify_blocked()
            return
        if self.service.is_installed(version):
            profile = self.service.profile_from_installed(version)
            self._set_profile(profile)
            self.show_page("home")
            return

        def job() -> str:
            return self.service.install_vanilla(version, self.reporter)

        self._run_task("install", f"Minecraft {version}", job)

    def play(self) -> None:
        if self._busy:
            return
        if self._game_running:
            self.home.set_status("Minecraft уже запущен", "Игра работает в отдельном процессе.", "game")
            return
        profile = self._selected_profile
        if not profile or (not profile.installed_id and not profile.mc_version):
            self.show_page("versions")
            self._show_error(
                "Версия не выбрана",
                "Выберите версию Minecraft на странице «Версии» или установите Fabric / Forge.",
            )
            return
        self._launch_client(profile)

    def _launch_client(
        self,
        profile: InstalledProfile,
        server_host: str = "",
        server_port: int | str | None = None,
    ) -> None:
        if self._busy:
            return
        if self._game_running:
            self.home.set_status("Minecraft уже запущен", "Игра работает в отдельном процессе.", "game")
            return

        nickname = self.home.nickname_var.get().strip()
        valid, message = validate_nickname(nickname)
        if not valid:
            self.show_page("home")
            self.home.nickname_error.configure(text=message)
            self.home.nickname_combo.focus_set()
            return
        self.config.nickname = nickname
        self.config.add_nickname(nickname)
        self.save_config_now()
        self._update_account_views()
        self._set_profile(profile)

        base = profile.mc_version or profile.installed_id
        server_host = (server_host or "").strip()
        self._last_launch_server = (
            f"{server_host}:{server_port}" if server_host and server_port else ""
        )

        def job():
            prepared = self.service.prepare_profile(profile, self.reporter)
            java = self.service.ensure_java(
                prepared.mc_version or prepared.installed_id,
                self.reporter,
            )
            agent = ""
            if self.config.skins_enabled:
                if self._skin_server is not None:
                    self._skin_server.stop()
                    self._skin_server = None
                agent, self._skin_server = build_javaagent(
                    self.config, self.friends, self.skins_service
                )
            command = self.service.build_command(
                prepared,
                nickname,
                self.config.ram_mb,
                java,
                server=server_host,
                server_port=server_port,
                javaagent=agent,
            )
            process, log_path = self.service.spawn_game(
                command,
                self._on_game_output,
                self._on_game_exit,
            )
            return prepared, process, log_path

        label = (
            f"Подключение к {server_host}:{server_port}"
            if server_host and server_port
            else f"Запуск Minecraft {base}"
        )
        self._run_task("launch", label, job)
        detail = (
            f"Подключение к серверу {server_host}:{server_port}. Проверка файлов и Java…"
            if server_host
            else "Проверка файлов и Java может занять время."
        )
        self.home.set_status("Запуск Minecraft…", detail, "busy")

    def connect_to_friend(self, friend: Friend) -> None:
        if self._busy or self._game_running:
            self._notify_blocked()
            return
        if not friend.can_join:
            self._show_error(
                "Сервер недоступен",
                f"{friend.nickname} сейчас не создал сервер или туннель уже закрыт.",
            )
            return
        version = friend.join_version
        if not version:
            self._show_error(
                "Неизвестная версия",
                "Не удалось определить версию сервера друга. Попросите его пересоздать сервер.",
            )
            return

        profile = self.service.profile_from_installed(version) if self.service.is_installed(version) else InstalledProfile(
            installed_id=version,
            mc_version=version,
            loader="vanilla",
            label=version,
        )
        logger.info(
            "Подключение к другу %s: %s:%s, Minecraft %s",
            friend.nickname,
            friend.server_address,
            friend.server_port,
            version,
        )
        self.show_page("home")
        self.home.set_status(
            "Подключение к другу…",
            f"{friend.nickname} · {friend.server_address}:{friend.server_port}",
            "busy",
        )
        self._launch_client(profile, friend.server_address, friend.server_port)

    def install_java_for_selected(self) -> None:
        if self._busy or self._game_running:
            self._notify_blocked()
            return
        profile = self._selected_profile
        base = profile.mc_version if profile else ""
        if not base and self.service.catalog.latest_release():
            base = self.service.catalog.latest_release().id
        if not base:
            self._show_error("Java", "Сначала выберите версию Minecraft.")
            return
        if not self.service.is_installed(base):
            self._show_error(
                "Java",
                f"Minecraft {base} ещё не установлена. Java скачается автоматически при первом запуске.",
            )
            return

        def job() -> str:
            return self.service.ensure_java(base, self.reporter)

        self._run_task("java", f"Java для Minecraft {base}", job)

    def _notify_blocked(self) -> None:
        if self._game_running:
            self.home.set_status("Игра запущена", "Дождитесь завершения игры, чтобы менять сборку.", "game")
        elif self._busy:
            self.home.set_status("Подождите", "Сейчас выполняется установка или запуск.", "busy")

    # ------------------------------------------------------------------ tasks

    def _run_task(self, kind: str, label: str, function: Callable[[], Any]) -> None:
        if self._busy:
            return
        self._busy = True
        self.reporter.reset(label)
        self.home.set_busy(True, label)
        self.versions_page.set_busy(True)
        self.settings_page.set_busy(True)
        self.friends_page.set_busy(True)
        self.home.set_status("Выполняется задача…", label, "busy")

        def worker() -> None:
            try:
                result = function()
            except Exception as exc:
                logger.exception("Задача %s завершилась ошибкой", kind)
                self._queue.put(("task_error", kind, exc, error_details(exc)))
            else:
                self._queue.put(("task_ok", kind, result))

        threading.Thread(target=worker, name=f"task-{kind}", daemon=True).start()

    def _finish_busy(self) -> None:
        self._busy = False
        self.home.set_busy(False)
        self.versions_page.set_busy(False)
        self.settings_page.set_busy(False)
        self.friends_page.set_busy(False)

    def _handle_task_ok(self, kind: str, result: Any) -> None:
        self._finish_busy()
        if kind == "install":
            version_id = str(result)
            profile = self.service.profile_from_installed(version_id)
            self._set_profile(profile)
            self.home.set_status("Версия установлена", f"Minecraft {version_id} готова к запуску.", "success")
            self.show_page("home")
            self._refresh_installed_async()
            logger.info("Установка завершена: %s", version_id)
            return

        if kind == "loader":
            installed_id, loader, base = result
            profile = self.service.profile_from_installed(str(installed_id), fallback_base=str(base))
            self._set_profile(profile)
            self.home.set_status(
                "Мод-лоадер установлен",
                f"{profile.label or installed_id} готова к запуску.",
                "success",
            )
            self.show_page("home")
            self._refresh_installed_async()
            logger.info("Мод-лоадер установлен: %s", installed_id)
            return

        if kind == "java":
            path = str(result)
            self.settings_page.refresh_java(self.service.installed_java())
            self.home.refresh_system()
            self.home.set_status("Java готова", path, "success")
            return

        if kind == "launch":
            profile, process, log_path = result
            self._game_process = process
            self._game_log_path = Path(log_path)
            self._game_running = True
            self._latest_game_line = ""
            self._last_game_line_shown = ""
            self._set_profile(profile)
            self.home.set_game_running(True)
            detail = "Игра работает. Лог можно открыть в разделе «Настройки»."
            if self._last_launch_server:
                detail = (
                    f"Подключение к {self._last_launch_server}. "
                    "Если сервер ещё не готов, Minecraft подождёт в меню."
                )
            self.home.set_status("Minecraft запущен", detail, "game")
            self.home.progress.set(0)
            self.home.percent_label.configure(text="")
            self._refresh_installed_async()
            self._friends_refresh_async()
            if self.config.minimize_on_launch:
                self.after(1400, self._minimize_if_configured)
            logger.info("Игра запущена. PID=%s, лог=%s", process.pid, log_path)
            return

        if kind == "server_start":
            state = result if isinstance(result, ServerState) else self.server.state()
            self._server_state = state
            self.friends_page.set_server_state(state)
            self._server_was_running = state.running
            self.home.set_status(
                "Сервер готов",
                f"Minecraft {state.version} · {state.public_address}" if state.public_address else state.message,
                "success",
            )
            self._friends_refresh_async()
            self._refresh_server_tick(force=True)
            return

        if kind == "server_stop":
            state = result if isinstance(result, ServerState) else self.server.state()
            self._server_state = state
            self._server_was_running = False
            self.friends_page.set_server_state(state)
            self.home.set_status("Сервер остановлен", "Друзья больше не видят публичный адрес.", "idle")
            self._friends_refresh_async()
            return

    def _handle_task_error(self, kind: str, exc: BaseException, details: str) -> None:
        self._finish_busy()
        message = friendly_error(exc)
        self.home.set_status("Ошибка", message, "error")
        self.home.progress.set(0)
        self.home.percent_label.configure(text="")
        if kind in ("server_start", "server_stop"):
            try:
                self.server.stop(graceful=False)
            except Exception:
                logger.exception("Не удалось остановить сервер после ошибки")
            state = self.server.state()
            self._server_state = state
            self.friends_page.set_server_state(state)
            self._friends_refresh_async()
        self._show_error("Не удалось выполнить задачу", message, details)

    def _minimize_if_configured(self) -> None:
        if self._game_running and self.config.minimize_on_launch:
            try:
                self.iconify()
            except Exception:
                pass

    # ------------------------------------------------------------------ events

    def _poll(self) -> None:
        if self._closing:
            return
        try:
            if self._busy:
                status, percent, current, maximum = self.reporter.snapshot()
                self.home.update_progress(status, percent, current, maximum)
            if self._game_running:
                with self._game_lock:
                    line = self._latest_game_line
                if line and line != self._last_game_line_shown:
                    self.home.set_game_log(line)
                    self._last_game_line_shown = line

            self._server_tick += 1
            if self._server_tick % 10 == 0:
                self._refresh_server_tick()

            while True:
                try:
                    event = self._queue.get_nowait()
                except queue.Empty:
                    break
                self._handle_event(event)
        except Exception:
            logger.exception("Ошибка в цикле интерфейса")
        finally:
            if not self._closing:
                self.after(120, self._poll)

    def _handle_event(self, event: tuple) -> None:
        kind = event[0]
        if kind == "versions_ok":
            _, entries, notify = event
            self._versions_loading = False
            self.versions_page.set_hint("")
            self._apply_catalog(entries)
            if notify:
                self.toast("Список версий обновлён")
            return

        if kind == "versions_error":
            _, exc, notify = event
            self._versions_loading = False
            message = friendly_error(exc)
            self.versions_page.set_hint(message)
            logger.error("Не удалось обновить список версий: %s", message)
            if notify:
                self._show_error("Список версий", message, error_details(exc))
            elif not self.service.catalog.versions:
                self.home.set_status("Нет списка версий", message, "error")
            return

        if kind == "installed_ok":
            _, profiles = event
            self._installed_loading = False
            self._apply_installed(profiles)
            return

        if kind == "installed_error":
            self._installed_loading = False
            self.home.set_status("Ошибка", "Не удалось прочитать список установленных версий.", "error")
            return

        if kind == "friends_ok":
            _, snapshot = event
            self._friends_refreshing = False
            recovered = bool(self._friends_last_error)
            self._friends_last_error = ""
            self._friends_snapshot = snapshot
            self.friends_page.set_snapshot(snapshot)
            if recovered:
                self.friends_page.set_action_message("")
            return

        if kind == "friends_error":
            _, message = event
            self._friends_refreshing = False
            self._friends_last_error = message
            self.friends_page.set_friends_error(message)
            logger.warning("Ошибка синхронизации друзей: %s", message)
            return

        if kind == "friend_search_ok":
            _, users = event
            self._friends_action_busy = False
            self.friends_page.set_search_results(users)
            return

        if kind == "friend_search_error":
            _, message = event
            self._friends_action_busy = False
            self.friends_page.set_search_error(message)
            return

        if kind == "friend_action_ok":
            _, message = event
            self._friends_action_busy = False
            self.friends_page.clear_search_results()
            self.friends_page.set_action_message(message, error=False)
            self._friends_refresh_async(force=True)
            return

        if kind == "friend_action_error":
            _, message = event
            self._friends_action_busy = False
            self.friends_page.set_action_message(message, error=True)
            return

        if kind == "task_ok":
            _, task_kind, result = event
            self._handle_task_ok(task_kind, result)
            return

        if kind == "task_error":
            _, task_kind, exc, details = event
            self._handle_task_error(task_kind, exc, details)
            return

        if kind == "game_exit":
            _, code = event
            self._game_process = None
            self._game_running = False
            self.home.set_game_running(False)
            if code == 0:
                self.home.set_status("Игра завершена", "Minecraft закрылся штатно.", "success")
            else:
                self.home.set_status(
                    "Игра завершилась с ошибкой",
                    f"Код выхода: {code}. Откройте лог в настройках.",
                    "error",
                )
            try:
                if self.state() == "iconic":
                    self.deiconify()
                    self.lift()
            except Exception:
                pass
            self._friends_refresh_async()
            logger.info("Игра завершена, код %s", code)
            return

    # --------------------------------------------------------------- versions

    def _apply_catalog(self, entries: list[VersionEntry] | None = None) -> None:
        if not self._selected_profile or (
            not self._selected_profile.installed_id and not self._selected_profile.mc_version
        ):
            latest = self.service.catalog.latest_release()
            if latest:
                profile = InstalledProfile(
                    installed_id=latest.id,
                    mc_version=latest.id,
                    loader="vanilla",
                    label=latest.id,
                )
                self._selected_profile = profile
                self.config.selected_profile = profile.to_dict()
                self.schedule_save()
        self._apply_all_profile_views()
        if hasattr(self, "friends_page"):
            self.friends_page.set_server_versions(self.service.catalog.release_ids()[:80])
        if self._selected_profile:
            self.home.set_status(
                "Готов к запуску",
                "Нажмите «Играть» — лаунчер скачает всё необходимое.",
                "idle",
            )

    def _refresh_versions_async(self, notify: bool = False) -> None:
        if self._versions_loading:
            return
        self._versions_loading = True
        self.versions_page.set_hint("Обновление списка версий…")

        def worker() -> None:
            try:
                entries = self.service.refresh_versions()
            except Exception as exc:
                logger.exception("Ошибка загрузки списка версий")
                self._queue.put(("versions_error", exc, notify))
            else:
                self._queue.put(("versions_ok", entries, notify))

        threading.Thread(target=worker, name="versions-refresh", daemon=True).start()

    def refresh_versions_clicked(self) -> None:
        self._refresh_versions_async(notify=True)

    def _refresh_installed_async(self) -> None:
        if self._installed_loading:
            return
        self._installed_loading = True

        def worker() -> None:
            try:
                profiles = self.service.installed_profiles()
            except Exception:
                logger.exception("Ошибка чтения установленных версий")
                self._queue.put(("installed_error",))
            else:
                self._queue.put(("installed_ok", profiles))

        threading.Thread(target=worker, name="installed-refresh", daemon=True).start()

    def _apply_installed(self, profiles: list[InstalledProfile]) -> None:
        self._profiles = profiles
        if self._selected_profile:
            match = None
            for profile in profiles:
                if profile.installed_id and profile.installed_id == self._selected_profile.installed_id:
                    match = profile
                    break
                if (
                    not self._selected_profile.installed_id
                    and profile.loader == "vanilla"
                    and profile.installed_id == self._selected_profile.mc_version
                ):
                    match = profile
                    break
            if match:
                self._selected_profile = match
                self.config.selected_profile = match.to_dict()
                self.schedule_save()

        if not self._selected_profile or (
            not self._selected_profile.installed_id and not self._selected_profile.mc_version
        ):
            if profiles:
                vanilla = [p for p in profiles if p.loader == "vanilla"]
                self._selected_profile = vanilla[0] if vanilla else profiles[0]
            else:
                latest = self.service.catalog.latest_release()
                if latest:
                    self._selected_profile = InstalledProfile(
                        installed_id=latest.id,
                        mc_version=latest.id,
                        loader="vanilla",
                        label=latest.id,
                    )
        self._apply_all_profile_views()
        self.home.refresh_system()
        self.settings_page.refresh_java(self.service.installed_java())

    # ---------------------------------------------------------------- account

    def save_nickname(self, value: str, quiet: bool = False) -> tuple[bool, str]:
        valid, message = validate_nickname(value)
        if not valid:
            return False, message
        name = value.strip()
        self.config.nickname = name
        self.config.add_nickname(name)
        self.save_config_now()
        self._update_account_views()
        self._friends_refresh_async(force=True)
        if not quiet:
            self.home.set_status("Аккаунт сохранён", f"Оффлайн-ник: {name}", "success")
        return True, ""

    def _update_account_views(self) -> None:
        self.home.refresh_history()
        self.sidebar_name.configure(text=self.config.nickname)
        self._avatar_image = self._account_avatar()
        self.sidebar_avatar.configure(image=self._avatar_image)
        if hasattr(self, "friends_page"):
            self.friends_page.set_identity_nickname(self.config.nickname)

    def _account_avatar(self):
        own = self.skins_service.own_skin()
        if own and own.png:
            try:
                head = head_avatar(own.png, 38)
                return ctk.CTkImage(light_image=head, dark_image=head, size=(38, 38))
            except Exception:
                logger.debug("Не удалось сделать аватар скина", exc_info=True)
        return make_avatar(self.config.nickname, 38)

    def apply_skin(self, skin) -> None:
        nickname = self.config.nickname
        self.skins_service.push_skin(nickname, skin)
        self.config.applied_skin = {
            "id": skin.id,
            "name": skin.name,
            "nickname": skin.nickname,
            "model": skin.model,
        }
        self.schedule_save()
        self._update_account_views()
        self.toast(f"Скин «{skin.name}» применён")
        if hasattr(self, "skins_page"):
            self.skins_page.status.configure(
                text=f"Скин «{skin.name}» сохранён и будет виден друзьям в игре.",
                text_color=COLORS["success_text"],
            )
            self.skins_page.mark_applied(skin)

    # ------------------------------------------------------------ friends sync

    def _friends_tick(self) -> None:
        if self._closing:
            return
        if self.friends.configured:
            self._friends_refresh_async()
        self.after(9000, self._friends_tick)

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

    def _friends_refresh_async(self, force: bool = False) -> None:
        if not self.friends.configured:
            return
        # Only one sync at a time: a slow network request must not spawn a
        # growing pile of threads.  The next scheduled tick will retry anyway.
        if self._friends_refreshing:
            return
        self._friends_refreshing = True
        nickname = self.config.nickname
        status, game_version, address, port, server_version = self._friends_presence()

        def worker() -> None:
            try:
                snapshot = self.friends.sync(
                    nickname,
                    status,
                    game_version,
                    address,
                    port,
                    server_version,
                )
            except Exception as exc:
                message = str(exc) if isinstance(exc, FriendsError) else friendly_error(exc)
                self._queue.put(("friends_error", message))
                logger.warning("Синхронизация друзей не удалась: %s", message)
            else:
                self._queue.put(("friends_ok", snapshot))

        threading.Thread(target=worker, name="friends-sync", daemon=True).start()

    def refresh_friends_now(self) -> None:
        self._friends_refresh_async(force=True)

    def configure_friends(self, url: str, anon_key: str, callback: Callable[[bool, str], None] | None = None) -> None:
        try:
            self.friends.set_credentials(url, anon_key)
        except (FriendsError, OSError) as exc:
            message = str(exc)
            if callback:
                callback(False, message)
            else:
                self._show_error("Supabase", message)
            return
        self._friends_refreshing = False
        self._friends_last_error = ""
        self.friends_page.refresh_identity()
        self.friends_page.show_main()
        if callback:
            callback(True, "")
        self.after(80, lambda: self._friends_refresh_async(force=True))

    def friends_search(self, query: str) -> None:
        if not self.friends.configured:
            return
        if self._friends_action_busy:
            return
        self._friends_action_busy = True

        def worker() -> None:
            try:
                users = self.friends.search(query)
            except Exception as exc:
                message = str(exc) if isinstance(exc, FriendsError) else friendly_error(exc)
                self._queue.put(("friend_search_error", message))
            else:
                self._queue.put(("friend_search_ok", users))

        threading.Thread(target=worker, name="friends-search", daemon=True).start()

    def friends_send_request(self, user: UserSearchResult) -> None:
        if not self.friends.configured or self._friends_action_busy:
            return
        self._friends_action_busy = True

        def worker() -> None:
            try:
                self.friends.send_request(user.id)
            except Exception as exc:
                message = str(exc) if isinstance(exc, FriendsError) else friendly_error(exc)
                self._queue.put(("friend_action_error", message))
            else:
                self._queue.put(("friend_action_ok", f"Заявка для {user.nickname} отправлена."))

        threading.Thread(target=worker, name="friends-request", daemon=True).start()

    def friends_respond(self, request: FriendRequest, accept: bool) -> None:
        if not self.friends.configured or self._friends_action_busy:
            return
        self._friends_action_busy = True

        def worker() -> None:
            try:
                self.friends.respond_request(request.id, accept)
            except Exception as exc:
                message = str(exc) if isinstance(exc, FriendsError) else friendly_error(exc)
                self._queue.put(("friend_action_error", message))
            else:
                message = (
                    f"{request.nickname} добавлен в друзья."
                    if accept
                    else f"Заявка от {request.nickname} отклонена."
                )
                self._queue.put(("friend_action_ok", message))

        threading.Thread(target=worker, name="friends-respond", daemon=True).start()

    def friends_remove(self, friend: Friend) -> None:
        if not self.friends.configured or self._friends_action_busy:
            return
        if not messagebox.askyesno(
            "Удалить друга",
            f"Убрать {friend.nickname} из друзей?",
            parent=self,
        ):
            return
        self._friends_action_busy = True

        def worker() -> None:
            try:
                self.friends.remove_friend(friend.id)
            except Exception as exc:
                message = str(exc) if isinstance(exc, FriendsError) else friendly_error(exc)
                self._queue.put(("friend_action_error", message))
            else:
                self._queue.put(("friend_action_ok", f"{friend.nickname} удалён из друзей."))

        threading.Thread(target=worker, name="friends-remove", daemon=True).start()

    # ------------------------------------------------------------- server control

    def start_server(self, version: str, core: str, ram_mb: int, eula: bool) -> None:
        if self._busy:
            self._show_error("Сервер", "Дождитесь завершения текущей задачи.")
            return
        if self.server.is_running or self.server.state().starting:
            return
        core = normalize_core(core)
        core_label = SERVER_CORE_LABELS.get(core, core)

        def job() -> ServerState:
            return self.server.start(version, core, ram_mb, eula, self.reporter)

        self._run_task("server_start", f"Сервер {core_label} {version}", job)
        self.home.set_status(
            "Создание сервера…",
            f"Minecraft {version} · {core_label} · Java и туннель Pinggy.",
            "busy",
        )
        self.friends_page.set_server_busy(True, "Подготовка сервера и туннеля…")

    def stop_server(self) -> None:
        if self._busy:
            return
        if not self.server.is_running and not self.server.state().starting:
            self.friends_page.set_server_state(self.server.state())
            return
        self._run_task("server_stop", "Остановка сервера", lambda: self.server.stop(graceful=True))
        self.home.set_status("Остановка сервера…", "Закрываю туннель и сохраняю мир.", "busy")

    def open_server_folder(self) -> None:
        try:
            self.server.open_directory()
        except ServiceError as exc:
            self._show_error("Папка сервера", str(exc))

    def open_server_mods(self) -> None:
        version = self.friends_page.version_var.get().strip()
        core = normalize_core(self.friends_page.core_var.get())
        try:
            self.server.open_mods(version, core)
        except ServiceError as exc:
            self._show_error("Папка модов сервера", str(exc))

    def _refresh_server_tick(self, force: bool = False) -> None:
        state = self.server.state()
        signature = (
            state.running,
            state.starting,
            state.version,
            state.core,
            state.local_port,
            state.public_host,
            state.public_port,
            state.message,
            state.error,
            state.log_tail[-300:],
        )
        if not force and signature == self._server_signature:
            return
        self._server_signature = signature
        was_running = self._server_was_running
        self._server_was_running = state.running
        self._server_state = state
        self.friends_page.set_server_state(state)
        if was_running != state.running:
            self._friends_refresh_async(force=True)
            if state.running:
                self.home.set_status(
                    "Сервер готов",
                    state.public_address or state.message,
                    "success",
                )
            elif not self._busy:
                self.home.set_status("Сервер остановлен", "Публичный адрес больше неактивен.", "idle")

    # ---------------------------------------------------------------- settings

    def on_game_dir_changed(self) -> None:
        if self._busy or self._game_running:
            self._notify_blocked()
            return
        self._selected_installed = bool(
            self._selected_profile and self.service.is_installed(self._selected_profile.installed_id)
        )
        self._profiles = []
        self.home.refresh_system()
        self.settings_page.refresh_path()
        self.settings_page.refresh_java(self.service.installed_java())
        self._apply_all_profile_views()
        self.home.set_status("Папка игры изменена", str(self.config.game_dir), "success")
        self._refresh_installed_async()
        self.save_config_now()

    def open_game_dir(self) -> None:
        try:
            self.service.open_path(self.config.game_dir)
        except OSError as exc:
            self._show_error("Папка игры", friendly_error(exc), error_details(exc))

    def open_mods(self) -> None:
        try:
            self.service.open_path(self.config.game_dir / "mods")
        except OSError as exc:
            self._show_error("Папка mods", friendly_error(exc), error_details(exc))

    def open_logs(self) -> None:
        try:
            self.service.open_latest_log()
        except OSError as exc:
            self._show_error("Логи", friendly_error(exc), error_details(exc))

    def open_config(self) -> None:
        try:
            self.save_config_now()
            from .minecraft import open_path

            open_path(CONFIG_FILE)
        except OSError as exc:
            self._show_error("config.json", friendly_error(exc), error_details(exc))

    def schedule_save(self) -> None:
        if self._save_job:
            try:
                self.after_cancel(self._save_job)
            except Exception:
                pass
        self._save_job = self.after(600, self.save_config_now)

    def save_config_now(self) -> None:
        self._save_job = None
        try:
            self.config.save()
        except OSError:
            logger.exception("Не удалось сохранить настройки")
            self.home.set_status("Ошибка", "Не удалось сохранить config.json рядом с .exe.", "error")

    def toast(self, text: str) -> None:
        if self._current_page == "friends" and hasattr(self, "friends_page"):
            self.friends_page.set_action_message(text)
        else:
            self.home.set_status("Готово", text, "success")

    # ---------------------------------------------------------------- dialogs

    def open_loader_dialog(self) -> None:
        if self._busy or self._game_running:
            self._notify_blocked()
            return
        releases = self.service.catalog.release_ids()
        if not releases:
            self._show_error(
                "Мод-лоадеры",
                "Список версий ещё не загружен. Подождите пару секунд и попробуйте снова.",
            )
            return
        try:
            if self._loader_dialog and self._loader_dialog.winfo_exists():
                self._loader_dialog.lift()
                self._loader_dialog.focus_force()
                return
        except Exception:
            self._loader_dialog = None

        base = self._selected_profile.mc_version if self._selected_profile else releases[0]
        current_loader = self._selected_profile.loader if self._selected_profile else "fabric"
        self._loader_dialog = LoaderDialog(
            self,
            self.service,
            releases,
            base or releases[0],
            current_loader,
            self._on_loader_install,
        )

    def _on_loader_install(self, loader: str, base: str, loader_version: str | None) -> None:
        if self._busy or self._game_running:
            self._notify_blocked()
            return

        def job():
            installed_id = self.service.install_loader(loader, base, loader_version, self.reporter)
            return installed_id, loader, base

        label = f"{loader.title()} · Minecraft {base}"
        self._run_task("loader", label, job)

    def _show_error(self, title: str, message: str, details: str = "") -> None:
        if self._closing:
            return
        try:
            if self._error_dialog and self._error_dialog.winfo_exists():
                self._error_dialog.destroy()
        except Exception:
            pass
        self._error_dialog = ErrorDialog(self, title, message, details[:15000] if details else "")

    # --------------------------------------------------------------- game state

    def _on_game_output(self, line: str) -> None:
        with self._game_lock:
            self._latest_game_line = line

    def _on_game_exit(self, code: int) -> None:
        self._queue.put(("game_exit", code))

    @property
    def busy(self) -> bool:
        return self._busy

    @property
    def game_running(self) -> bool:
        return self._game_running

    @property
    def selected_installed(self) -> bool:
        return self._selected_installed

    # ------------------------------------------------------------------ close

    def _on_close(self) -> None:
        if self._busy:
            leave = messagebox.askyesno(
                "Идёт загрузка",
                "Установка или запуск ещё не завершены. Если выйти сейчас, загрузка прервётся.\n\nВыйти?",
                parent=self,
            )
            if not leave:
                return
        self._closing = True
        self.save_config_now()
        if self.friends.configured:
            threading.Thread(
                target=self.friends.set_offline,
                name="friends-offline",
                daemon=True,
            ).start()
        try:
            state = self.server.state()
            if state.running or state.starting:
                self.server.stop(graceful=False)
        except Exception:
            logger.exception("Не удалось остановить сервер при закрытии")
        if self._skin_server is not None:
            self._skin_server.stop()
            self._skin_server = None
        logger.info("Лаунчер закрывается")
        self.destroy()
