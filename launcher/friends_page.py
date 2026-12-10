from __future__ import annotations

import logging
import tkinter as tk

import customtkinter as ctk

from .config import EXE_DIR, max_ram_mb
from .friends import (
    Friend,
    FriendRequest,
    FriendsSnapshot,
    UserSearchResult,
    pretty_friend_code,
)
from .server_manager import SERVER_CORE_LABELS, ServerState, normalize_core
from .theme import COLORS, font
from .ui_utils import bind_mousewheel
from .widgets import Card, Chip


logger = logging.getLogger("nova.friends_page")


class FriendsPage(ctk.CTkFrame):
    def __init__(self, master, app, releases: list[str] | None = None):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.releases: list[str] = list(releases or [])
        self.snapshot: FriendsSnapshot | None = None
        self.server_state = ServerState()
        self._server_busy = False
        self._setup_forced = False
        self._friends_signature: tuple = ()
        self._requests_signature: tuple = ()
        self._search_results: list[UserSearchResult] = []
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        self._build()
        self._update_visibility()
        self.refresh_identity()

    # ------------------------------------------------------------------ build
    def _build(self) -> None:
        pad = 26
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=pad, pady=(22, 14))
        header.grid_columnconfigure(0, weight=1)
        left = ctk.CTkFrame(header, fg_color="transparent")
        left.grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            left,
            text="Друзья и сервер",
            font=font(28, "bold"),
            text_color=COLORS["text"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            left,
            text="Заявки, статусы друзей и Minecraft-сервер с бесплатным SSH-туннелем Pinggy.",
            font=font(12),
            text_color=COLORS["muted"],
            anchor="w",
        ).grid(row=1, column=0, sticky="w", pady=(4, 0))
        self.notice_label = ctk.CTkLabel(
            left,
            text="",
            font=font(9, "bold"),
            text_color=COLORS["success_text"],
            anchor="w",
            justify="left",
        )
        self.notice_label.grid(row=2, column=0, sticky="w", pady=(3, 0))
        self.refresh_button = ctk.CTkButton(
            header,
            text="Обновить",
            width=112,
            height=36,
            corner_radius=10,
            fg_color=COLORS["card_alt"],
            hover_color=COLORS["card_hover"],
            border_width=1,
            border_color=COLORS["border"],
            text_color=COLORS["text"],
            font=font(11, "bold"),
            command=self.app.refresh_friends_now,
        )
        self.refresh_button.grid(row=0, column=1, sticky="e")

        self.scroll = ctk.CTkScrollableFrame(
            self,
            fg_color="transparent",
            scrollbar_fg_color="transparent",
            scrollbar_button_color=COLORS["border"],
            scrollbar_button_hover_color=COLORS["border"],
            corner_radius=0,
        )
        self.scroll.grid(row=1, column=0, sticky="nsew", padx=pad, pady=(0, 18))
        self.scroll.grid_columnconfigure(0, weight=1)

        self.body = ctk.CTkFrame(self.scroll, fg_color="transparent")
        self.body.grid(row=0, column=0, sticky="ew")
        self.body.grid_columnconfigure(0, weight=1)

        self.setup_frame = ctk.CTkFrame(self.body, fg_color="transparent")
        self.setup_frame.grid(row=0, column=0, sticky="ew")
        self.setup_frame.grid_columnconfigure(0, weight=1)
        self._build_setup()

        self.main_frame = ctk.CTkFrame(self.body, fg_color="transparent")
        self.main_frame.grid(row=0, column=0, sticky="ew")
        self.main_frame.grid_columnconfigure(0, weight=3, uniform="friends-cols")
        self.main_frame.grid_columnconfigure(1, weight=2, uniform="friends-cols")
        self._build_main()
        self.after_idle(lambda: bind_mousewheel(self.scroll))

    # --------------------------------------------------------------- setup UI
    def _build_setup(self) -> None:
        card = Card(self.setup_frame, corner_radius=14)
        card.grid(row=0, column=0, sticky="ew")
        card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            card,
            text="Подключение к Supabase",
            font=font(20, "bold"),
            text_color=COLORS["text"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=22, pady=(20, 2))
        ctk.CTkLabel(
            card,
            text="Один бесплатный проект Supabase синхронизирует друзей у всех пользователей лаунчера.",
            font=font(11),
            text_color=COLORS["muted"],
            anchor="w",
            justify="left",
            wraplength=780,
        ).grid(row=1, column=0, sticky="w", padx=22, pady=(2, 14))

        steps = ctk.CTkFrame(card, fg_color=COLORS["card_alt"], corner_radius=10)
        steps.grid(row=2, column=0, sticky="ew", padx=22)
        steps.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            steps,
            text=(
                "1. Создайте проект на supabase.com (Free).\n"
                "2. Откройте SQL Editor и выполните supabase_schema.sql.\n"
                "3. Project Settings → API → скопируйте Project URL и anon public key."
            ),
            font=font(11),
            text_color=COLORS["text"],
            justify="left",
            anchor="w",
            wraplength=780,
        ).grid(row=0, column=0, sticky="w", padx=16, pady=13)
        ctk.CTkButton(
            steps,
            text="Открыть SQL-файл",
            width=140,
            height=32,
            corner_radius=10,
            fg_color="transparent",
            hover_color=COLORS["card_hover"],
            border_width=1,
            border_color=COLORS["border"],
            text_color=COLORS["muted"],
            font=font(10, "bold"),
            command=self._open_sql_file,
        ).grid(row=1, column=0, sticky="w", padx=16, pady=(0, 13))

        ctk.CTkLabel(
            card,
            text="Project URL",
            font=font(10, "bold"),
            text_color=COLORS["muted"],
            anchor="w",
        ).grid(row=3, column=0, sticky="w", padx=22, pady=(16, 4))
        self.url_entry = ctk.CTkEntry(
            card,
            placeholder_text="https://xxxxx.supabase.co",
            height=40,
            corner_radius=10,
            fg_color=COLORS["card_alt"],
            border_color=COLORS["border"],
            text_color=COLORS["text"],
            font=font(11),
        )
        self.url_entry.grid(row=4, column=0, sticky="ew", padx=22)

        ctk.CTkLabel(
            card,
            text="anon public key",
            font=font(10, "bold"),
            text_color=COLORS["muted"],
            anchor="w",
        ).grid(row=5, column=0, sticky="w", padx=22, pady=(12, 4))
        self.key_entry = ctk.CTkEntry(
            card,
            placeholder_text="eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9…",
            height=40,
            corner_radius=10,
            fg_color=COLORS["card_alt"],
            border_color=COLORS["border"],
            text_color=COLORS["text"],
            font=font(10),
            show="•",
        )
        self.key_entry.grid(row=6, column=0, sticky="ew", padx=22)

        self.setup_status = ctk.CTkLabel(
            card,
            text="",
            font=font(10),
            text_color=COLORS["muted"],
            anchor="w",
            justify="left",
            wraplength=780,
        )
        self.setup_status.grid(row=7, column=0, sticky="w", padx=22, pady=(8, 0))

        buttons = ctk.CTkFrame(card, fg_color="transparent")
        buttons.grid(row=8, column=0, sticky="ew", padx=22, pady=(12, 20))
        self.setup_save = ctk.CTkButton(
            buttons,
            text="Сохранить и подключиться",
            width=210,
            height=38,
            corner_radius=10,
            border_width=1,
            border_color=COLORS["border"],
            fg_color=COLORS["accent"],
            hover_color=COLORS["accent_hover"],
            text_color=COLORS["text"],
            font=font(11, "bold"),
            command=self._save_setup,
        )
        self.setup_save.grid(row=0, column=0, sticky="w")
        self.setup_cancel = ctk.CTkButton(
            buttons,
            text="Отмена",
            width=92,
            height=38,
            corner_radius=10,
            fg_color="transparent",
            hover_color=COLORS["card_hover"],
            border_width=1,
            border_color=COLORS["border"],
            text_color=COLORS["muted"],
            font=font(11, "bold"),
            command=self._cancel_setup,
        )
        self.setup_cancel.grid(row=0, column=1, padx=(8, 0))
        self.setup_cancel.grid_remove()

        identity = ctk.CTkFrame(card, fg_color="transparent")
        identity.grid(row=9, column=0, sticky="w", padx=22, pady=(0, 20))
        ctk.CTkLabel(
            identity,
            text="Ваш код друга:",
            font=font(10),
            text_color=COLORS["muted"],
        ).grid(row=0, column=0, padx=(0, 8))
        self.setup_code_label = ctk.CTkLabel(
            identity,
            text="—",
            font=font(12, "bold", family="Consolas"),
            text_color=COLORS["accent_text"],
        )
        self.setup_code_label.grid(row=0, column=1)
        self.setup_copy_button = ctk.CTkButton(
            identity,
            text="Копировать",
            width=88,
            height=28,
            corner_radius=10,
            fg_color="transparent",
            hover_color=COLORS["card_hover"],
            border_width=1,
            border_color=COLORS["border"],
            text_color=COLORS["muted"],
            font=font(9, "bold"),
            command=lambda: self._copy(self.setup_code_label.cget("text"), "Код друга скопирован"),
        )
        self.setup_copy_button.grid(row=0, column=2, padx=(10, 0))
        self.url_entry.bind("<Return>", lambda _event: self.key_entry.focus_set())
        self.key_entry.bind("<Return>", lambda _event: self._save_setup())

    # ---------------------------------------------------------------- main UI
    def _build_main(self) -> None:
        left = ctk.CTkFrame(self.main_frame, fg_color="transparent")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 7))
        left.grid_columnconfigure(0, weight=1)
        right = ctk.CTkFrame(self.main_frame, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew", padx=(7, 0))
        right.grid_columnconfigure(0, weight=1)
        self._build_identity(left, 0)
        self._build_add_friend(left, 1)
        self._build_requests(left, 2)
        self._build_friends(left, 3)
        self._build_server(right, 0)

    def _panel(self, parent, row: int, title: str, subtitle: str = "") -> Card:
        card = Card(parent, corner_radius=14)
        card.grid(row=row, column=0, sticky="ew", pady=(0, 12))
        card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            card,
            text=title,
            font=font(15, "bold"),
            text_color=COLORS["text"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=17, pady=(14, 0))
        if subtitle:
            ctk.CTkLabel(
                card,
                text=subtitle,
                font=font(9),
                text_color=COLORS["muted"],
                anchor="w",
                justify="left",
                wraplength=520,
            ).grid(row=1, column=0, sticky="w", padx=17, pady=(2, 0))
        return card

    def _build_identity(self, parent, row: int) -> None:
        card = self._panel(parent, row, "Ваш профиль", "Друзья видят этот ник и статус в сети.")
        line = ctk.CTkFrame(card, fg_color="transparent")
        line.grid(row=2, column=0, sticky="ew", padx=17, pady=(10, 4))
        line.grid_columnconfigure(0, weight=1)
        self.identity_name = ctk.CTkLabel(
            line,
            text="Player",
            font=font(20, "bold"),
            text_color=COLORS["text"],
            anchor="w",
        )
        self.identity_name.grid(row=0, column=0, sticky="w")
        self.identity_status = Chip(
            line,
            "В СЕТИ",
            fg_color=COLORS["success_soft"],
            text_color=COLORS["success_text"],
            border_color=COLORS["success"],
        )
        self.identity_status.grid(row=0, column=1, sticky="e")

        code_row = ctk.CTkFrame(card, fg_color="transparent")
        code_row.grid(row=3, column=0, sticky="ew", padx=17, pady=(2, 4))
        code_row.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(
            code_row,
            text="Код друга",
            font=font(10),
            text_color=COLORS["muted"],
        ).grid(row=0, column=0, sticky="w")
        self.identity_code = ctk.CTkLabel(
            code_row,
            text="—",
            font=font(13, "bold", family="Consolas"),
            text_color=COLORS["accent_text"],
            anchor="w",
        )
        self.identity_code.grid(row=0, column=1, sticky="w", padx=(10, 0))
        ctk.CTkButton(
            code_row,
            text="Копировать",
            width=86,
            height=28,
            corner_radius=10,
            fg_color="transparent",
            hover_color=COLORS["card_hover"],
            border_width=1,
            border_color=COLORS["border"],
            text_color=COLORS["muted"],
            font=font(9, "bold"),
            command=lambda: self._copy(self.identity_code.cget("text"), "Код друга скопирован"),
        ).grid(row=0, column=2, sticky="e")

        buttons = ctk.CTkFrame(card, fg_color="transparent")
        buttons.grid(row=4, column=0, sticky="ew", padx=17, pady=(5, 14))
        ctk.CTkButton(
            buttons,
            text="Настройки Supabase",
            height=30,
            corner_radius=10,
            fg_color="transparent",
            hover_color=COLORS["card_hover"],
            border_width=1,
            border_color=COLORS["border"],
            text_color=COLORS["muted"],
            font=font(9, "bold"),
            command=lambda: self.show_setup(force=True),
        ).pack(side="left")

    def _build_add_friend(self, parent, row: int) -> None:
        card = self._panel(
            parent,
            row,
            "Добавить друга",
            "Введите ник или код вида ABCD-EFGH.",
        )
        entry_row = ctk.CTkFrame(card, fg_color="transparent")
        entry_row.grid(row=2, column=0, sticky="ew", padx=17, pady=(10, 0))
        entry_row.grid_columnconfigure(0, weight=1)
        self.search_entry = ctk.CTkEntry(
            entry_row,
            placeholder_text="Ник друга или код",
            height=38,
            corner_radius=10,
            fg_color=COLORS["card_alt"],
            border_color=COLORS["border"],
            text_color=COLORS["text"],
            font=font(11),
        )
        self.search_entry.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.search_entry.bind("<Return>", lambda _event: self._search())
        self.search_button = ctk.CTkButton(
            entry_row,
            text="Найти",
            width=82,
            height=38,
            corner_radius=10,
            border_width=1,
            border_color=COLORS["border"],
            fg_color=COLORS["accent"],
            hover_color=COLORS["accent_hover"],
            text_color=COLORS["text"],
            font=font(11, "bold"),
            command=self._search,
        )
        self.search_button.grid(row=0, column=1)
        self.search_status = ctk.CTkLabel(
            card,
            text="",
            font=font(9),
            text_color=COLORS["muted"],
            anchor="w",
            justify="left",
            wraplength=500,
        )
        self.search_status.grid(row=3, column=0, sticky="w", padx=17, pady=(6, 0))
        self.search_results = ctk.CTkFrame(card, fg_color="transparent")
        self.search_results.grid(row=4, column=0, sticky="ew", padx=17, pady=(6, 12))
        self.search_results.grid_columnconfigure(0, weight=1)

    def _build_requests(self, parent, row: int) -> None:
        card = self._panel(parent, row, "Заявки в друзья", "")
        self.requests_title = card.grid_slaves(row=0, column=0)[0]
        self.requests_frame = ctk.CTkFrame(card, fg_color="transparent")
        self.requests_frame.grid(row=1, column=0, sticky="ew", padx=13, pady=(8, 13))
        self.requests_frame.grid_columnconfigure(0, weight=1)
        self._render_requests()

    def _build_friends(self, parent, row: int) -> None:
        card = self._panel(parent, row, "Друзья", "Статус обновляется каждые несколько секунд.")
        self.friends_title = card.grid_slaves(row=0, column=0)[0]
        self.friends_frame = ctk.CTkFrame(card, fg_color="transparent")
        self.friends_frame.grid(row=1, column=0, sticky="ew", padx=13, pady=(8, 13))
        self.friends_frame.grid_columnconfigure(0, weight=1)
        self._render_friends()

    def _build_server(self, parent, row: int) -> None:
        card = self._panel(
            parent,
            row,
            "Сервер для друзей",
            "Vanilla / Fabric / Forge. Pinggy даёт публичный адрес без настройки роутера.",
        )
        self.server_title = card.grid_slaves(row=0, column=0)[0]

        self.server_status = ctk.CTkLabel(
            card,
            text="Сервер не запущен",
            font=font(11, "bold"),
            text_color=COLORS["muted"],
            anchor="w",
            justify="left",
            wraplength=320,
        )
        self.server_status.grid(row=2, column=0, sticky="w", padx=17, pady=(10, 2))
        self.server_detail = ctk.CTkLabel(
            card,
            text="Выберите ядро, версию и подтвердите EULA.",
            font=font(9),
            text_color=COLORS["dim"],
            anchor="w",
            justify="left",
            wraplength=320,
        )
        self.server_detail.grid(row=3, column=0, sticky="w", padx=17, pady=(0, 8))

        settings = self.app.config.server_settings
        ctk.CTkLabel(
            card,
            text="Ядро сервера",
            font=font(9, "bold"),
            text_color=COLORS["muted"],
            anchor="w",
        ).grid(row=4, column=0, sticky="w", padx=17, pady=(4, 4))
        core_label = SERVER_CORE_LABELS.get(normalize_core(settings.get("core")), "Vanilla")
        self.core_var = tk.StringVar(value=core_label)
        self.core_combo = ctk.CTkComboBox(
            card,
            variable=self.core_var,
            values=list(SERVER_CORE_LABELS.values()),
            height=36,
            corner_radius=10,
            border_width=1,
            fg_color=COLORS["card_alt"],
            border_color=COLORS["border"],
            button_color=COLORS["border"],
            button_hover_color=COLORS["focus"],
            dropdown_fg_color=COLORS["card_alt"],
            dropdown_hover_color=COLORS["card_hover"],
            dropdown_text_color=COLORS["text"],
            text_color=COLORS["text"],
            font=font(11),
            dropdown_font=font(10),
            justify="left",
            command=self._server_core_changed,
        )
        self.core_combo.grid(row=5, column=0, sticky="ew", padx=17)

        ctk.CTkLabel(
            card,
            text="Версия Minecraft",
            font=font(9, "bold"),
            text_color=COLORS["muted"],
            anchor="w",
        ).grid(row=6, column=0, sticky="w", padx=17, pady=(10, 4))
        values = self._version_values(str(settings.get("version") or ""))
        self.version_var = tk.StringVar(value=values[0] if values else "")
        self.version_combo = ctk.CTkComboBox(
            card,
            variable=self.version_var,
            values=values,
            height=36,
            corner_radius=10,
            border_width=1,
            fg_color=COLORS["card_alt"],
            border_color=COLORS["border"],
            button_color=COLORS["border"],
            button_hover_color=COLORS["focus"],
            dropdown_fg_color=COLORS["card_alt"],
            dropdown_hover_color=COLORS["card_hover"],
            dropdown_text_color=COLORS["text"],
            text_color=COLORS["text"],
            font=font(11),
            dropdown_font=font(10),
            justify="left",
            command=self._server_version_changed,
        )
        self.version_combo.grid(row=7, column=0, sticky="ew", padx=17)

        ram_text = ctk.CTkFrame(card, fg_color="transparent")
        ram_text.grid(row=8, column=0, sticky="ew", padx=17, pady=(12, 4))
        ram_text.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            ram_text,
            text="RAM для сервера",
            font=font(9, "bold"),
            text_color=COLORS["muted"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w")
        default_ram = int(settings.get("ram_mb", 2048))
        self.server_ram_label = ctk.CTkLabel(
            ram_text,
            text=f"{default_ram / 1024:g} ГБ",
            font=font(10, "bold"),
            text_color=COLORS["text"],
            anchor="e",
        )
        self.server_ram_label.grid(row=0, column=1, sticky="e")
        self.server_ram_slider = ctk.CTkSlider(
            card,
            from_=1024,
            to=max_ram_mb(),
            number_of_steps=max(1, (max_ram_mb() - 1024) // 512),
            height=16,
            corner_radius=10,
            fg_color=COLORS["border_soft"],
            progress_color=COLORS["muted"],
            button_color=COLORS["focus"],
            button_hover_color=COLORS["muted"],
            command=self._server_ram_changed,
        )
        self.server_ram_slider.grid(row=9, column=0, sticky="ew", padx=17)
        self.server_ram_slider.set(max(1024, min(max_ram_mb(), default_ram)))

        self.eula_var = tk.IntVar(value=1 if settings.get("eula") else 0)
        self.eula_checkbox = ctk.CTkCheckBox(
            card,
            text="Принимаю EULA Minecraft",
            variable=self.eula_var,
            onvalue=1,
            offvalue=0,
            font=font(10),
            text_color=COLORS["text"],
            fg_color=COLORS["focus"],
            hover_color=COLORS["muted"],
            border_color=COLORS["border"],
            checkbox_width=18,
            checkbox_height=18,
            corner_radius=3,
            command=self._eula_changed,
        )
        self.eula_checkbox.grid(row=10, column=0, sticky="w", padx=17, pady=(10, 10))

        self.server_action = ctk.CTkButton(
            card,
            text="Создать сервер",
            height=40,
            corner_radius=10,
            border_width=1,
            border_color=COLORS["primary"],
            fg_color=COLORS["primary"],
            hover_color=COLORS["primary_hover"],
            text_color=COLORS["primary_text"],
            font=font(12, "bold"),
            command=self._server_action,
        )
        self.server_action.grid(row=11, column=0, sticky="ew", padx=17)

        address_box = ctk.CTkFrame(
            card, fg_color=COLORS["card_alt"], corner_radius=10, border_width=1, border_color=COLORS["border"]
        )
        address_box.grid(row=12, column=0, sticky="ew", padx=17, pady=(12, 4))
        address_box.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            address_box,
            text="Публичный адрес",
            font=font(8, "bold"),
            text_color=COLORS["dim"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=12, pady=(8, 0))
        self.public_address = ctk.CTkLabel(
            address_box,
            text="—",
            font=font(12, "bold", family="Consolas"),
            text_color=COLORS["text"],
            anchor="w",
        )
        self.public_address.grid(row=1, column=0, sticky="w", padx=12, pady=(0, 2))
        self.copy_address_button = ctk.CTkButton(
            address_box,
            text="Копировать",
            width=80,
            height=26,
            corner_radius=10,
            fg_color=COLORS["accent"],
            hover_color=COLORS["accent_hover"],
            border_width=1,
            border_color=COLORS["border"],
            text_color=COLORS["muted"],
            font=font(8, "bold"),
            command=lambda: self._copy(self.public_address.cget("text"), "Адрес сервера скопирован"),
        )
        self.copy_address_button.grid(row=2, column=0, sticky="w", padx=12, pady=(3, 9))

        self.local_address = ctk.CTkLabel(
            card,
            text="Локально: —",
            font=font(9, family="Consolas"),
            text_color=COLORS["dim"],
            anchor="w",
        )
        self.local_address.grid(row=13, column=0, sticky="w", padx=17, pady=(2, 4))

        folder_buttons = ctk.CTkFrame(card, fg_color="transparent")
        folder_buttons.grid(row=14, column=0, sticky="ew", padx=17, pady=(3, 8))
        folder_buttons.grid_columnconfigure(0, weight=1)
        folder_buttons.grid_columnconfigure(1, weight=1)
        ctk.CTkButton(
            folder_buttons,
            text="Папка сервера",
            height=30,
            corner_radius=10,
            fg_color=COLORS["accent"],
            hover_color=COLORS["accent_hover"],
            border_width=1,
            border_color=COLORS["border"],
            text_color=COLORS["muted"],
            font=font(9, "bold"),
            command=self.app.open_server_folder,
        ).grid(row=0, column=0, sticky="ew", padx=(0, 4))
        ctk.CTkButton(
            folder_buttons,
            text="Папка модов сервера",
            height=30,
            corner_radius=10,
            fg_color=COLORS["accent"],
            hover_color=COLORS["accent_hover"],
            border_width=1,
            border_color=COLORS["border"],
            text_color=COLORS["muted"],
            font=font(9, "bold"),
            command=self.app.open_server_mods,
        ).grid(row=0, column=1, sticky="ew", padx=(4, 0))

        self.server_log = ctk.CTkLabel(
            card,
            text="",
            font=font(8, family="Consolas"),
            text_color=COLORS["dim"],
            anchor="w",
            justify="left",
            wraplength=315,
        )
        self.server_log.grid(row=15, column=0, sticky="ew", padx=17, pady=(0, 13))
        self._update_server_controls()

    # ----------------------------------------------------------------- helpers
    def _version_values(self, selected: str = "") -> list[str]:
        releases = list(self.releases)
        current = (selected or self.version_var.get() if hasattr(self, "version_var") else selected or "").strip()
        if current and current not in releases:
            releases.insert(0, current)
        values = releases[:80]
        if current and current not in values:
            values.append(current)
        if not values:
            values = [selected or "1.21.1"]
        return values

    def set_server_versions(self, releases: list[str]) -> None:
        self.releases = list(releases or [])
        if not hasattr(self, "version_combo"):
            return
        current = self.version_var.get().strip()
        values = self._version_values(current)
        self.version_combo.configure(values=values)
        if not current:
            self.version_var.set(values[0])

    def _open_sql_file(self) -> None:
        candidates = [EXE_DIR / "supabase_schema.sql"]
        try:
            from .config import resource_path

            candidates.insert(0, resource_path("supabase_schema.sql"))
        except Exception:
            pass
        for path in candidates:
            if path.is_file():
                try:
                    from .minecraft import open_path

                    open_path(path)
                    return
                except OSError:
                    break
        self.setup_status.configure(
            text=f"SQL-файл не найден. Он лежит рядом с проектом: {EXE_DIR / 'supabase_schema.sql'}",
            text_color=COLORS["warning_text"],
        )

    def _copy(self, text: str, message: str) -> None:
        text = (text or "").strip()
        if not text or text == "—":
            return
        self.clipboard_clear()
        self.clipboard_append(text)
        self.update_idletasks()
        self.app.toast(message)

    def _update_visibility(self) -> None:
        configured = bool(self.app.friends.configured) and not self._setup_forced
        if configured:
            self.setup_frame.grid_remove()
            self.main_frame.grid()
        else:
            self.main_frame.grid_remove()
            self.setup_frame.grid()
            self.setup_cancel.grid() if self.app.friends.configured else self.setup_cancel.grid_remove()

    def show_setup(self, force: bool = False) -> None:
        self._setup_forced = bool(force)
        self.url_entry.delete(0, "end")
        self.url_entry.insert(0, self.app.config.supabase_url)
        self.key_entry.delete(0, "end")
        self.key_entry.insert(0, self.app.config.supabase_anon_key)
        self.setup_status.configure(text="")
        self._update_visibility()

    def show_main(self) -> None:
        self._setup_forced = False
        self._update_visibility()

    def _cancel_setup(self) -> None:
        self._setup_forced = False
        self._update_visibility()

    def set_action_message(self, message: str, error: bool = False) -> None:
        if not hasattr(self, "notice_label"):
            return
        self.notice_label.configure(
            text=message or "",
            text_color=COLORS["danger_text"] if error else COLORS["success_text"],
        )

    def refresh_identity(self) -> None:
        code = pretty_friend_code(self.app.friends.friend_code)
        self.identity_name.configure(text=self.app.config.nickname)
        self.identity_code.configure(text=code)
        self.setup_code_label.configure(text=code)

    def _save_setup(self) -> None:
        url = self.url_entry.get().strip()
        key = self.key_entry.get().strip()
        self.setup_save.configure(state="disabled", text="Подключение…")
        self.setup_status.configure(text="Сохраняю настройки…", text_color=COLORS["muted"])

        def finish(ok: bool, message: str) -> None:
            try:
                self.setup_save.configure(state="normal", text="Сохранить и подключиться")
                self.setup_status.configure(
                    text=message if message else "Подключение сохранено. Загружаю друзей…",
                    text_color=COLORS["danger_text"] if not ok else COLORS["success_text"],
                )
                if ok:
                    self._setup_forced = False
                    self._update_visibility()
                    self.refresh_identity()
            except Exception:
                pass

        self.app.configure_friends(url, key, finish)

    # --------------------------------------------------------------- searching
    def _search(self) -> None:
        query = self.search_entry.get().strip()
        if len(query) < 3:
            self.search_status.configure(
                text="Введите минимум 3 символа.",
                text_color=COLORS["warning_text"],
            )
            return
        self.search_status.configure(text="Поиск…", text_color=COLORS["muted"])
        self.search_button.configure(state="disabled")
        self.app.friends_search(query)

    def set_search_results(self, users: list[UserSearchResult]) -> None:
        self.search_button.configure(state="normal")
        self._search_results = list(users)
        self._render_search_results()
        if not users:
            self.search_status.configure(
                text="Пользователи не найдены. Проверьте ник или код друга.",
                text_color=COLORS["muted"],
            )
        else:
            self.search_status.configure(text="", text_color=COLORS["muted"])

    def set_search_error(self, message: str) -> None:
        self.search_button.configure(state="normal")
        self.search_status.configure(text=message, text_color=COLORS["danger_text"])
        self._search_results = []
        self._render_search_results()

    def clear_search_results(self) -> None:
        self.search_button.configure(state="normal")
        self.search_status.configure(text="", text_color=COLORS["muted"])
        self._search_results = []
        self._render_search_results()

    def _render_search_results(self) -> None:
        if not hasattr(self, "search_results"):
            return
        for child in self.search_results.winfo_children():
            child.destroy()
        for index, user in enumerate(self._search_results):
            row = ctk.CTkFrame(
                self.search_results,
                fg_color=COLORS["card_alt"],
                corner_radius=10,
                border_width=1,
                border_color=COLORS["border_soft"],
            )
            row.grid(row=index, column=0, sticky="ew", pady=(0, 6))
            row.grid_columnconfigure(1, weight=1)
            ctk.CTkLabel(
                row,
                text=user.nickname,
                font=font(11, "bold"),
                text_color=COLORS["text"],
                anchor="w",
            ).grid(row=0, column=0, sticky="w", padx=(11, 6), pady=8)
            detail = pretty_friend_code(user.friend_code)
            ctk.CTkLabel(
                row,
                text=detail,
                font=font(9, family="Consolas"),
                text_color=COLORS["dim"],
                anchor="w",
            ).grid(row=0, column=1, sticky="w", pady=8)
            if user.is_friend:
                text, state = "Уже друг", "disabled"
            elif user.request_sent:
                text, state = "Заявка отправлена", "disabled"
            elif user.request_incoming:
                text, state = "Есть заявка", "disabled"
            else:
                text, state = "Добавить", "normal"
            ctk.CTkButton(
                row,
                text=text,
                width=108,
                height=28,
                corner_radius=10,
                border_width=1,
                border_color=COLORS["border"],
                fg_color=COLORS["accent"] if state == "normal" else COLORS["card_hover"],
                hover_color=COLORS["accent_hover"],
                text_color_disabled=COLORS["dim"],
                text_color=COLORS["text"],
                font=font(9, "bold"),
                state=state,
                command=lambda u=user: self._send_request(u),
            ).grid(row=0, column=2, sticky="e", padx=(6, 8), pady=6)
        self.after_idle(lambda: bind_mousewheel(self.scroll))

    def _send_request(self, user: UserSearchResult) -> None:
        self.search_status.configure(text=f"Отправка заявки для {user.nickname}…", text_color=COLORS["muted"])
        self.app.friends_send_request(user)

    # -------------------------------------------------------------- snapshots
    def set_snapshot(self, snapshot: FriendsSnapshot) -> None:
        self.snapshot = snapshot
        self.refresh_identity()
        if snapshot.nickname:
            self.identity_name.configure(text=snapshot.nickname)

        friend_sig = tuple(
            (f.id, f.nickname, f.status, f.server_address, f.server_port, f.server_version, f.game_version)
            for f in snapshot.friends
        )
        request_sig = tuple((r.id, r.nickname) for r in snapshot.requests)
        if friend_sig != self._friends_signature:
            self._friends_signature = friend_sig
            self._render_friends()
        if request_sig != self._requests_signature:
            self._requests_signature = request_sig
            self._render_requests()
        self.after_idle(lambda: bind_mousewheel(self.scroll))

    def set_friends_error(self, message: str) -> None:
        self.set_action_message(message[:220], error=True)
        self.after_idle(lambda: bind_mousewheel(self.scroll))

    def _render_requests(self) -> None:
        if not hasattr(self, "requests_frame"):
            return
        for child in self.requests_frame.winfo_children():
            child.destroy()
        requests = self.snapshot.requests if self.snapshot else []
        self.requests_title.configure(text=f"Заявки в друзья · {len(requests)}" if requests else "Заявки в друзья")
        if not requests:
            ctk.CTkLabel(
                self.requests_frame,
                text="Новых заявок нет.",
                font=font(10),
                text_color=COLORS["dim"],
                anchor="w",
            ).grid(row=0, column=0, sticky="w", padx=4, pady=4)
            return

        for index, request in enumerate(requests):
            row = ctk.CTkFrame(
                self.requests_frame,
                fg_color=COLORS["card_alt"],
                corner_radius=10,
                border_width=1,
                border_color=COLORS["border_soft"],
            )
            row.grid(row=index, column=0, sticky="ew", pady=(0, 6))
            row.grid_columnconfigure(0, weight=1)
            text = ctk.CTkFrame(row, fg_color="transparent")
            text.grid(row=0, column=0, sticky="w", padx=(11, 4), pady=7)
            ctk.CTkLabel(
                text,
                text=request.nickname,
                font=font(11, "bold"),
                text_color=COLORS["text"],
                anchor="w",
            ).grid(row=0, column=0, sticky="w")
            ctk.CTkLabel(
                text,
                text=pretty_friend_code(request.friend_code),
                font=font(8, family="Consolas"),
                text_color=COLORS["dim"],
                anchor="w",
            ).grid(row=1, column=0, sticky="w")
            ctk.CTkButton(
                row,
                text="Принять",
                width=70,
                height=28,
                corner_radius=10,
                border_width=1,
                border_color=COLORS["success"],
                fg_color=COLORS["success_soft"],
                hover_color=COLORS["success"],
                text_color=COLORS["success_text"],
                font=font(9, "bold"),
                command=lambda r=request: self._respond(r, True),
            ).grid(row=0, column=1, padx=(4, 4))
            ctk.CTkButton(
                row,
                text="Отклонить",
                width=76,
                height=28,
                corner_radius=10,
                fg_color="transparent",
                hover_color=COLORS["danger_soft"],
                border_width=1,
                border_color=COLORS["border"],
                text_color=COLORS["muted"],
                font=font(9, "bold"),
                command=lambda r=request: self._respond(r, False),
            ).grid(row=0, column=2, padx=(0, 8))

    def _respond(self, request: FriendRequest, accept: bool) -> None:
        self.app.friends_respond(request, accept)

    def _render_friends(self) -> None:
        if not hasattr(self, "friends_frame"):
            return
        for child in self.friends_frame.winfo_children():
            child.destroy()
        friends = self.snapshot.friends if self.snapshot else []
        self.friends_title.configure(text=f"Друзья · {len(friends)}" if friends else "Друзья")
        if not friends:
            ctk.CTkLabel(
                self.friends_frame,
                text="Пока никого нет. Найдите друга по нику или коду выше.",
                font=font(10),
                text_color=COLORS["dim"],
                anchor="w",
                justify="left",
                wraplength=470,
            ).grid(row=0, column=0, sticky="w", padx=4, pady=7)
            return

        for index, friend in enumerate(friends):
            row = ctk.CTkFrame(
                self.friends_frame,
                fg_color=COLORS["card_alt"],
                corner_radius=10,
                border_width=1,
                border_color=COLORS["border_soft"],
            )
            row.grid(row=index, column=0, sticky="ew", pady=(0, 6))
            row.grid_columnconfigure(1, weight=1)
            dot_color = {
                "online": COLORS["success"],
                "playing": COLORS["blue"],
                "hosting": COLORS["text"],
            }.get(friend.status, COLORS["dim"])
            ctk.CTkLabel(
                row,
                text="●",
                font=font(13, "bold"),
                text_color=dot_color,
                width=16,
            ).grid(row=0, column=0, rowspan=2, padx=(11, 5), pady=8)
            ctk.CTkLabel(
                row,
                text=friend.nickname,
                font=font(11, "bold"),
                text_color=COLORS["text"] if friend.is_online else COLORS["muted"],
                anchor="w",
            ).grid(row=0, column=1, sticky="sw", pady=(7, 0))
            detail = friend.status_label
            if friend.status == "playing" and friend.game_version:
                detail += f" · {friend.game_version}"
            if friend.can_join:
                detail += f" · {friend.server_address}:{friend.server_port}"
            ctk.CTkLabel(
                row,
                text=detail,
                font=font(8),
                text_color=COLORS["dim"],
                anchor="w",
            ).grid(row=1, column=1, sticky="nw", pady=(0, 7))

            actions = ctk.CTkFrame(row, fg_color="transparent")
            actions.grid(row=0, column=2, rowspan=2, sticky="e", padx=(4, 8), pady=6)
            if friend.can_join:
                ctk.CTkButton(
                    actions,
                    text="Подключиться",
                    width=102,
                    height=29,
                    corner_radius=10,
                    border_width=1,
                    border_color=COLORS["border"],
                    fg_color=COLORS["accent"],
                    hover_color=COLORS["accent_hover"],
                    text_color=COLORS["text"],
                    font=font(9, "bold"),
                    command=lambda f=friend: self._connect(f),
                ).grid(row=0, column=0)
            ctk.CTkButton(
                actions,
                text="Убрать",
                width=58,
                height=25 if friend.can_join else 29,
                corner_radius=10,
                fg_color="transparent",
                hover_color=COLORS["danger_soft"],
                border_width=1,
                border_color=COLORS["border_soft"],
                text_color=COLORS["dim"],
                font=font(8, "bold"),
                command=lambda f=friend: self.app.friends_remove(f),
            ).grid(row=1 if friend.can_join else 0, column=0, pady=(3, 0) if friend.can_join else 0)

    def _connect(self, friend: Friend) -> None:
        if not friend.can_join:
            self.app.toast("Друг ещё не создал сервер")
            return
        self.app.connect_to_friend(friend)

    # ------------------------------------------------------------------ server
    def _server_action(self) -> None:
        if self.server_state.running or self.server_state.starting:
            self.app.stop_server()
            return
        if not self.eula_var.get():
            self.server_detail.configure(
                text="Поставьте галочку EULA — без неё Minecraft-сервер не запустится.",
                text_color=COLORS["warning_text"],
            )
            return
        version = self.version_var.get().strip()
        if not version:
            self.server_detail.configure(
                text="Выберите версию Minecraft.",
                text_color=COLORS["warning_text"],
            )
            return
        ram = int(round(self.server_ram_slider.get() / 512) * 512)
        core = normalize_core(self.core_var.get())
        self.app.start_server(version, core, ram, bool(self.eula_var.get()))

    def _server_core_changed(self, _value: str = "") -> None:
        core = normalize_core(self.core_var.get())
        self.app.config.update_server_settings(core=core)
        self.app.schedule_save()
        self._ensure_mods_folder()
        self._update_server_controls()

    def _server_version_changed(self, _value: str = "") -> None:
        version = self.version_var.get().strip()
        if version:
            self.app.config.update_server_settings(version=version)
            self.app.schedule_save()
        self._ensure_mods_folder()

    def _ensure_mods_folder(self) -> None:
        version = self.version_var.get().strip()
        if not version:
            return
        core = normalize_core(self.core_var.get())
        try:
            self.app.server.mods_directory(version, core)
        except Exception:
            logger.debug("Не удалось создать папку модов сервера", exc_info=True)

    def _server_ram_changed(self, value: float) -> None:
        mb = int(round(value / 512) * 512)
        mb = max(1024, min(max_ram_mb(), mb))
        self.server_ram_label.configure(text=f"{mb / 1024:g} ГБ")
        self.app.config.update_server_settings(ram_mb=mb)
        self.app.schedule_save()

    def _eula_changed(self) -> None:
        self.app.config.update_server_settings(eula=bool(self.eula_var.get()))
        self.app.schedule_save()
        self._update_server_controls()

    def set_server_busy(self, busy: bool, text: str = "") -> None:
        self._server_busy = busy
        if busy and text:
            self.server_detail.configure(text=text, text_color=COLORS["accent_text"])
        self._update_server_controls()

    def _update_server_controls(self) -> None:
        if not hasattr(self, "server_action"):
            return
        state = self.server_state
        running = state.running
        starting = state.starting
        if starting:
            self.server_action.configure(
                text="Запуск…",
                state="disabled",
                fg_color=COLORS["card_hover"],
                hover_color=COLORS["card_hover"],
                text_color=COLORS["muted"],
            )
        elif running:
            self.server_action.configure(
                text="Остановить сервер",
                state="normal",
                fg_color=COLORS["danger_soft"],
                hover_color=COLORS["danger"],
                text_color=COLORS["danger_text"],
            )
        else:
            ready = bool(self.eula_var.get())
            self.server_action.configure(
                text="Создать сервер",
                state="normal" if ready else "disabled",
                fg_color=COLORS["primary"] if ready else COLORS["card_hover"],
                hover_color=COLORS["primary_hover"] if ready else COLORS["card_hover"],
                text_color=COLORS["primary_text"] if ready else COLORS["muted"],
            )

        locked = "disabled" if (running or starting or self._server_busy) else "normal"
        for widget in (self.core_combo, self.version_combo, self.server_ram_slider, self.eula_checkbox):
            try:
                widget.configure(state=locked)
            except Exception:
                pass
        if not starting and not running:
            self.server_action.configure(state="normal" if self.eula_var.get() else "disabled")

    def set_server_state(self, state: ServerState) -> None:
        self.server_state = state
        if not hasattr(self, "server_status"):
            return
        if state.running:
            status_text = "Сервер работает" if state.public_address else "Сервер работает локально"
            status_color = COLORS["success_text"] if state.public_address else COLORS["warning_text"]
            detail = f"Minecraft {state.version} · {SERVER_CORE_LABELS.get(state.core, state.core)}"
            if state.public_address:
                detail += " · туннель Pinggy активен"
            elif state.error:
                detail = state.error
        elif state.starting:
            status_text = "Сервер запускается…"
            status_color = COLORS["accent_text"]
            detail = state.message or "Подготовка server.jar и Java."
        else:
            status_text = "Сервер не запущен"
            status_color = COLORS["muted"] if not state.error else COLORS["danger_text"]
            detail = state.error or "Выберите версию и подтвердите EULA."
        self.server_status.configure(text=status_text, text_color=status_color)
        self.server_detail.configure(
            text=detail,
            text_color=COLORS["danger_text"] if state.error and not state.running else COLORS["dim"],
        )
        address = state.public_address or "—"
        self.public_address.configure(text=address)
        self.local_address.configure(
            text=f"Локально: localhost:{state.local_port}" if state.local_port else "Локально: —"
        )
        self.server_log.configure(text=state.log_tail[-760:] if state.log_tail else "")
        self._update_server_controls()
        self.after_idle(lambda: bind_mousewheel(self.scroll))

    def set_busy(self, busy: bool) -> None:
        self._server_busy = busy
        for widget in (self.refresh_button, self.search_button):
            try:
                widget.configure(state="disabled" if busy else "normal")
            except Exception:
                pass
        self._update_server_controls()

    # -------------------------------------------------------------------- show
    def on_show(self) -> None:
        self.refresh_identity()
        self._update_visibility()
        self._update_server_controls()
        self.app.refresh_friends_now()
        self.after_idle(lambda: bind_mousewheel(self.scroll))

    def set_identity_nickname(self, nickname: str) -> None:
        self.identity_name.configure(text=nickname)
        self.refresh_identity()
