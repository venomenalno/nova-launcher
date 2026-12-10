from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog
from typing import Any

import customtkinter as ctk

from .config import (
    APP_VERSION,
    format_free_space,
    max_ram_mb,
    recommended_ram_mb,
    total_ram_mb,
)
from .service import InstalledProfile, JavaRuntime, VersionEntry
from .theme import COLORS, font
from .ui_utils import bind_mousewheel
from .widgets import (
    Card,
    Chip,
    Dot,
    EmptyState,
    InstalledRow,
    PlayButton,
    VersionRow,
    loaders_label,
)


def _ram_text(value: int) -> str:
    gb = value / 1024
    return f"{gb:g} ГБ ({value} МБ)"


def _page_header(parent, title: str, subtitle: str) -> ctk.CTkFrame:
    frame = ctk.CTkFrame(parent, fg_color="transparent")
    frame.grid_columnconfigure(0, weight=1)
    left = ctk.CTkFrame(frame, fg_color="transparent")
    left.grid(row=0, column=0, sticky="w")
    ctk.CTkLabel(
        left,
        text=title,
        font=font(28, "bold"),
        text_color=COLORS["text"],
        anchor="w",
    ).grid(row=0, column=0, sticky="w")
    ctk.CTkLabel(
        left,
        text=subtitle,
        font=font(12),
        text_color=COLORS["muted"],
        anchor="w",
    ).grid(row=1, column=0, sticky="w", pady=(4, 0))
    return frame


class HomePage(ctk.CTkFrame):
    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self._profile: InstalledProfile | None = None
        self._busy = False
        self._game_running = False
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)
        self._build()

    # ---------------------------------------------------------------- building

    def _build(self) -> None:
        pad = 26

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=pad, pady=(22, 16))
        header.grid_columnconfigure(0, weight=1)
        left = ctk.CTkFrame(header, fg_color="transparent")
        left.grid(row=0, column=0, sticky="w")
        self.greeting = ctk.CTkLabel(
            left,
            text="ПРИВЕТ, PLAYER",
            font=font(11, "bold"),
            text_color=COLORS["accent_text"],
            anchor="w",
        )
        self.greeting.grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            left,
            text="Готов к новому миру?",
            font=font(28, "bold"),
            text_color=COLORS["text"],
            anchor="w",
        ).grid(row=1, column=0, sticky="w", pady=(2, 0))
        ctk.CTkLabel(
            left,
            text="Выберите сборку и запустите игру — установка и Java подтянутся сами.",
            font=font(12),
            text_color=COLORS["muted"],
            anchor="w",
        ).grid(row=2, column=0, sticky="w", pady=(4, 0))

        self.disk_chip = ctk.CTkLabel(
            header,
            text="",
            font=font(11, "bold"),
            text_color=COLORS["muted"],
            fg_color=COLORS["card"],
            corner_radius=10,
            height=32,
        )
        self.disk_chip.grid(row=0, column=1, sticky="e")

        self._build_hero(pad)
        self._build_status(pad)
        self._build_bottom(pad)

    def _build_hero(self, pad: int) -> None:
        hero = Card(self, fg_color=COLORS["card"], border_color=COLORS["border_soft"], corner_radius=14)
        hero.grid(row=1, column=0, sticky="ew", padx=pad, pady=(0, 14))
        hero.grid_columnconfigure(0, weight=1)
        hero.grid_columnconfigure(1, minsize=250)
        hero.grid_rowconfigure(0, minsize=224)

        info = ctk.CTkFrame(hero, fg_color="transparent")
        info.grid(row=0, column=0, sticky="nsew", padx=(26, 8), pady=22)
        info.grid_columnconfigure(0, weight=1)

        chips = ctk.CTkFrame(info, fg_color="transparent")
        chips.grid(row=0, column=0, sticky="w")
        self.loader_chip = Chip(chips, "VANILLA", fg_color=COLORS["blue_soft"], text_color=COLORS["blue_text"])
        self.loader_chip.grid(row=0, column=0, padx=(0, 7))
        self.installed_chip = Chip(chips, "ПРОВЕРКА…", fg_color=COLORS["card_alt"], text_color=COLORS["muted"])
        self.installed_chip.grid(row=0, column=1)
        ctk.CTkLabel(
            info,
            text="ТЕКУЩАЯ СБОРКА",
            font=font(10, "bold"),
            text_color=COLORS["dim"],
            anchor="e",
        ).grid(row=0, column=1, sticky="e", padx=(8, 0))

        self.version_label = ctk.CTkLabel(
            info,
            text="Загрузка версий…",
            font=font(32, "bold"),
            text_color=COLORS["text"],
            anchor="w",
        )
        self.version_label.grid(row=1, column=0, columnspan=2, sticky="w", pady=(16, 0))

        self.version_sub = ctk.CTkLabel(
            info,
            text="Лаунчер получает список версий Minecraft",
            font=font(12),
            text_color=COLORS["muted"],
            anchor="w",
            wraplength=560,
            justify="left",
        )
        self.version_sub.grid(row=2, column=0, columnspan=2, sticky="w", pady=(4, 0))

        meta = ctk.CTkFrame(info, fg_color="transparent")
        meta.grid(row=3, column=0, columnspan=2, sticky="w", pady=(18, 0))
        self.meta_ram = ctk.CTkLabel(
            meta,
            text="RAM · 4 ГБ",
            font=font(11, "bold"),
            text_color=COLORS["muted"],
        )
        self.meta_ram.grid(row=0, column=0)
        ctk.CTkLabel(
            meta,
            text="  ·  ",
            font=font(11),
            text_color=COLORS["dim"],
        ).grid(row=0, column=1)
        self.meta_java = ctk.CTkLabel(
            meta,
            text="JAVA · АВТО",
            font=font(11, "bold"),
            text_color=COLORS["muted"],
        )
        self.meta_java.grid(row=0, column=2)
        ctk.CTkLabel(
            meta,
            text="  ·  ",
            font=font(11),
            text_color=COLORS["dim"],
        ).grid(row=0, column=3)
        self.meta_disk = ctk.CTkLabel(
            meta,
            text="D:",
            font=font(11, "bold"),
            text_color=COLORS["muted"],
        )
        self.meta_disk.grid(row=0, column=4)

        buttons = ctk.CTkFrame(info, fg_color="transparent")
        buttons.grid(row=4, column=0, columnspan=2, sticky="w", pady=(18, 0))
        ctk.CTkButton(
            buttons,
            text="Сменить версию",
            width=132,
            height=34,
            corner_radius=10,
            fg_color=COLORS["card_alt"],
            hover_color=COLORS["card_hover"],
            border_width=1,
            border_color=COLORS["border"],
            text_color=COLORS["text"],
            font=font(11, "bold"),
            command=lambda: self.app.show_page("versions"),
        ).grid(row=0, column=0, padx=(0, 8))
        ctk.CTkButton(
            buttons,
            text="Fabric / Forge",
            width=132,
            height=34,
            corner_radius=10,
            fg_color="transparent",
            hover_color=COLORS["card_hover"],
            border_width=1,
            border_color=COLORS["border"],
            text_color=COLORS["muted"],
            font=font(11, "bold"),
            command=self.app.open_loader_dialog,
        ).grid(row=0, column=1)

        action = ctk.CTkFrame(hero, fg_color="transparent", width=250, height=224)
        action.grid(row=0, column=1, sticky="nsew", padx=(0, 4))
        action.grid_propagate(False)

        self.play_button = PlayButton(action, command=self.app.play, size=200)
        self.play_button.place(relx=0.5, rely=0.46, anchor="center")

        self.play_hint = ctk.CTkLabel(
            action,
            text="Всё готово к запуску",
            font=font(10),
            text_color=COLORS["muted"],
        )
        self.play_hint.place(relx=0.5, rely=0.94, anchor="center")

    def _build_status(self, pad: int) -> None:
        card = Card(self, fg_color=COLORS["card"], border_color=COLORS["border_soft"], corner_radius=14)
        card.grid(row=2, column=0, sticky="ew", padx=pad, pady=(0, 14))
        card.grid_columnconfigure(1, weight=1)

        self.status_dot = Dot(card, COLORS["success"])
        self.status_dot.grid(row=0, column=0, padx=(16, 8), pady=(13, 0), sticky="n")

        text = ctk.CTkFrame(card, fg_color="transparent")
        text.grid(row=0, column=1, sticky="ew", pady=(12, 0))
        self.status_label = ctk.CTkLabel(
            text,
            text="Готов к запуску",
            font=font(12, "bold"),
            text_color=COLORS["text"],
            anchor="w",
        )
        self.status_label.grid(row=0, column=0, sticky="w")
        self.status_detail = ctk.CTkLabel(
            text,
            text="Выберите версию и нажмите «Играть».",
            font=font(10),
            text_color=COLORS["muted"],
            anchor="w",
        )
        self.status_detail.grid(row=1, column=0, sticky="w", pady=(1, 0))

        self.percent_label = ctk.CTkLabel(
            card,
            text="",
            font=font(11, "bold"),
            text_color=COLORS["accent_text"],
            width=52,
        )
        self.percent_label.grid(row=0, column=2, padx=(8, 16), pady=(13, 0), sticky="ne")

        self.progress = ctk.CTkProgressBar(
            card,
            height=6,
            corner_radius=3,
            fg_color=COLORS["border_soft"],
            progress_color=COLORS["muted"],
        )
        self.progress.grid(row=1, column=0, columnspan=3, sticky="ew", padx=16, pady=(9, 14))
        self.progress.set(0)

    def _build_bottom(self, pad: int) -> None:
        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.grid(row=3, column=0, sticky="nsew", padx=pad, pady=(0, 22))
        for column in range(3):
            bottom.grid_columnconfigure(column, weight=1, uniform="home-cards")
        bottom.grid_rowconfigure(0, weight=1)

        account = Card(bottom, corner_radius=14)
        account.grid(row=0, column=0, sticky="nsew", padx=(0, 7))
        account.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            account,
            text="Аккаунт",
            font=font(14, "bold"),
            text_color=COLORS["text"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=16, pady=(14, 0))
        Chip(
            account,
            "OFFLINE",
            fg_color=COLORS["success_soft"],
            text_color=COLORS["success_text"],
        ).grid(row=0, column=1, sticky="e", padx=16, pady=(14, 0))
        ctk.CTkLabel(
            account,
            text="Никнейм для входа",
            font=font(10),
            text_color=COLORS["muted"],
            anchor="w",
        ).grid(row=1, column=0, columnspan=2, sticky="w", padx=16, pady=(10, 4))

        self.nickname_var = tk.StringVar(value="Player")
        self.nickname_combo = ctk.CTkComboBox(
            account,
            variable=self.nickname_var,
            values=["Player"],
            height=38,
            corner_radius=10,
            fg_color=COLORS["card_alt"],
            border_color=COLORS["border"],
            button_color=COLORS["border"],
            button_hover_color=COLORS["focus"],
            dropdown_fg_color=COLORS["card_alt"],
            dropdown_hover_color=COLORS["card_hover"],
            dropdown_text_color=COLORS["text"],
            text_color=COLORS["text"],
            font=font(13),
            dropdown_font=font(12),
            justify="left",
            command=lambda _value: self._save_nickname(silent_error=True),
        )
        self.nickname_combo.grid(row=2, column=0, columnspan=2, sticky="ew", padx=16)
        self.nickname_combo.bind("<Return>", lambda _event: self._save_nickname())
        self.nickname_error = ctk.CTkLabel(
            account,
            text="",
            font=font(9),
            text_color=COLORS["danger_text"],
            anchor="w",
            wraplength=250,
        )
        self.nickname_error.grid(row=3, column=0, columnspan=2, sticky="w", padx=16, pady=(2, 0))
        ctk.CTkLabel(
            account,
            text="3–16 символов: A–Z, 0–9, _",
            font=font(9),
            text_color=COLORS["dim"],
            anchor="w",
        ).grid(row=4, column=0, sticky="w", padx=16, pady=(2, 0))
        self.save_nick_button = ctk.CTkButton(
            account,
            text="Сохранить",
            height=32,
            corner_radius=10,
            border_width=1,
            border_color=COLORS["border"],
            fg_color=COLORS["accent"],
            hover_color=COLORS["accent_hover"],
            text_color=COLORS["text"],
            font=font(11, "bold"),
            command=self._save_nickname,
        )
        self.save_nick_button.grid(row=5, column=0, columnspan=2, sticky="ew", padx=16, pady=(9, 14))

        quick = Card(bottom, corner_radius=14)
        quick.grid(row=0, column=1, sticky="nsew", padx=7)
        for column in range(2):
            quick.grid_columnconfigure(column, weight=1)
        ctk.CTkLabel(
            quick,
            text="Быстрый доступ",
            font=font(14, "bold"),
            text_color=COLORS["text"],
            anchor="w",
        ).grid(row=0, column=0, columnspan=2, sticky="w", padx=16, pady=(14, 10))
        quick_buttons = [
            ("Папка игры", self.app.open_game_dir),
            ("mods", self.app.open_mods),
            ("Логи", self.app.open_logs),
            ("Настройки", lambda: self.app.show_page("settings")),
            ("Fabric / Forge", self.app.open_loader_dialog),
            ("Проверить Java", self.app.install_java_for_selected),
        ]
        for index, (label, command) in enumerate(quick_buttons):
            ctk.CTkButton(
                quick,
                text=label,
                height=39,
                corner_radius=10,
                fg_color=COLORS["card_alt"],
                hover_color=COLORS["card_hover"],
                border_width=1,
                border_color=COLORS["border_soft"],
                text_color=COLORS["text"],
                font=font(11, "bold"),
                command=command,
            ).grid(
                row=1 + index // 2,
                column=index % 2,
                sticky="ew",
                padx=(16 if index % 2 == 0 else 5, 5 if index % 2 == 0 else 16),
                pady=(0, 8),
            )

        system = Card(bottom, corner_radius=14)
        system.grid(row=0, column=2, sticky="nsew", padx=(7, 0))
        system.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(
            system,
            text="Система",
            font=font(14, "bold"),
            text_color=COLORS["text"],
            anchor="w",
        ).grid(row=0, column=0, columnspan=2, sticky="w", padx=16, pady=(14, 6))

        self.sys_ram = self._system_row(system, 1, "Память", "—")
        self.sys_java = self._system_row(system, 2, "Java", "авто")
        self.sys_disk = self._system_row(system, 3, "Свободно", "—")
        self.sys_path = ctk.CTkLabel(
            system,
            text="",
            font=font(8, family="Consolas"),
            text_color=COLORS["dim"],
            anchor="w",
            justify="left",
            wraplength=270,
        )
        self.sys_path.grid(row=4, column=0, columnspan=2, sticky="w", padx=16, pady=(4, 10))

        self.refresh_system()

    def _system_row(self, parent, row: int, name: str, value: str) -> ctk.CTkLabel:
        ctk.CTkLabel(
            parent,
            text=name,
            font=font(10),
            text_color=COLORS["muted"],
            anchor="w",
        ).grid(row=row, column=0, sticky="w", padx=16, pady=2)
        label = ctk.CTkLabel(
            parent,
            text=value,
            font=font(10, "bold"),
            text_color=COLORS["text"],
            anchor="e",
        )
        label.grid(row=row, column=1, sticky="e", padx=16, pady=2)
        return label

    # ------------------------------------------------------------------ actions

    def _save_nickname(self, silent_error: bool = False) -> None:
        ok, message = self.app.save_nickname(self.nickname_var.get(), quiet=silent_error)
        self.nickname_error.configure(text="" if ok else message)
        if ok:
            self.nickname_var.set(self.app.config.nickname)

    def refresh_history(self) -> None:
        self.nickname_var.set(self.app.config.nickname)
        self.nickname_combo.configure(values=self.app.config.nickname_history or [self.app.config.nickname])
        self.greeting.configure(text=f"ПРИВЕТ, {self.app.config.nickname.upper()}")
        self.nickname_error.configure(text="")

    def refresh_system(self) -> None:
        config = self.app.config
        self.meta_ram.configure(text=f"RAM · {_ram_text(config.ram_mb).split(' (')[0].upper()}")
        self.sys_ram.configure(text=_ram_text(config.ram_mb).split(" (")[0])
        self.sys_java.configure(text="авто")
        game_dir = config.game_dir
        self.sys_disk.configure(text=f"{format_free_space(game_dir)} свободно")
        self.sys_path.configure(text=str(game_dir))
        drive = (game_dir.drive or "—").upper()
        self.meta_disk.configure(text=drive)
        self.disk_chip.configure(text=f"  {drive}  ·  {format_free_space(game_dir)} свободно  ")

    def set_profile(self, profile: InstalledProfile, installed: bool) -> None:
        self._profile = profile
        label = profile.label or profile.mc_version or "—"
        self.version_label.configure(text=label)

        if not profile.installed_id and not profile.mc_version:
            self.loader_chip.set_text("—", fg_color=COLORS["card_alt"], text_color=COLORS["muted"])
            self.installed_chip.set_text(
                "НЕТ ВЕРСИИ",
                fg_color=COLORS["warning_soft"],
                text_color=COLORS["warning_text"],
            )
            self.version_sub.configure(text="Выберите версию на странице «Версии».")
            self.play_hint.configure(text="Сначала выберите версию")
            self._update_play_state()
            return

        loader = (profile.loader or "vanilla").lower()
        if loader == "vanilla":
            colors = (COLORS["blue_soft"], COLORS["blue_text"])
        elif loader == "fabric":
            colors = (COLORS["accent_soft"], COLORS["accent_text"])
        elif loader == "forge":
            colors = (COLORS["warning_soft"], COLORS["warning_text"])
        else:
            colors = (COLORS["card_alt"], COLORS["muted"])
        self.loader_chip.set_text(loaders_label(loader), fg_color=colors[0], text_color=colors[1])
        self.installed_chip.set_text(
            "УСТАНОВЛЕНА" if installed else "БУДЕТ УСТАНОВЛЕНА",
            fg_color=COLORS["success_soft"] if installed else COLORS["warning_soft"],
            text_color=COLORS["success_text"] if installed else COLORS["warning_text"],
        )
        pretty_loader = loaders_label(loader).title()
        base = profile.mc_version or profile.installed_id
        if loader == "vanilla":
            subtitle = f"Minecraft {base} · ванильная версия"
        else:
            subtitle = f"Minecraft {base} · {pretty_loader} {profile.loader_version}".strip()
        self.version_sub.configure(text=subtitle)
        self.play_hint.configure(text="Всё готово к запуску" if installed else "Будет установлена при запуске")
        self._update_play_state()

    def set_busy(self, busy: bool, label: str = "") -> None:
        self._busy = busy
        if busy:
            self.status_detail.configure(text=label or "Подготовка…")
            self.set_status("Выполняется задача…", "Не закрывайте лаунчер.", "busy")
        self._update_play_state()

    def set_game_running(self, running: bool) -> None:
        self._game_running = running
        if not running:
            self.set_status("Игра завершена", "Можно запускать снова.", "idle")
            self.progress.set(0)
            self.percent_label.configure(text="")
        self._update_play_state()

    def _update_play_state(self) -> None:
        if self._game_running:
            self.play_button.set_state("game", "В ИГРЕ")
            self.play_hint.configure(text="Minecraft уже запущен")
        elif self._busy:
            self.play_button.set_state("busy", "ЖДИТЕ")
            self.play_hint.configure(text="Идёт установка или проверка")
        else:
            self.play_button.set_state("normal", "ИГРАТЬ")
            has_version = bool(
                self._profile
                and (self._profile.installed_id or self._profile.mc_version)
            )
            if not has_version:
                self.play_hint.configure(text="Сначала выберите версию")
            elif self.app.selected_installed:
                self.play_hint.configure(text="Всё готово к запуску")
            else:
                self.play_hint.configure(text="Будет установлена при запуске")

    def update_progress(self, status: str, percent: float, current: int, maximum: int) -> None:
        self.status_label.configure(text="Подготовка…")
        self.status_detail.configure(text=status)
        self.progress.set(percent)
        if maximum > 0:
            self.percent_label.configure(text=f"{int(percent * 100)}%")
        else:
            self.percent_label.configure(text="")
        self.status_dot.set_color(COLORS["muted"])

    def set_status(self, title: str, detail: str = "", kind: str = "idle") -> None:
        colors = {
            "idle": COLORS["success"],
            "busy": COLORS["muted"],
            "error": COLORS["danger"],
            "success": COLORS["success"],
            "game": COLORS["blue"],
        }
        self.status_dot.set_color(colors.get(kind, COLORS["success"]))
        self.status_label.configure(text=title)
        if detail:
            self.status_detail.configure(text=detail)
        if kind not in ("busy",):
            self.percent_label.configure(text="")
            if kind in ("idle", "error"):
                self.progress.set(0)

    def set_game_log(self, line: str) -> None:
        if not line:
            return
        line = line.strip()
        if len(line) > 140:
            line = line[:137] + "…"
        self.status_detail.configure(text=line)


class VersionsPage(ctk.CTkFrame):
    # Rendering 900+ version cards on every keystroke froze the UI.  The first
    # screen now contains 40 latest versions; the rest is loaded on demand.
    PAGE_SIZE = 40

    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.versions: list[VersionEntry] = []
        self.profiles: list[InstalledProfile] = []
        self.selected_profile: InstalledProfile | None = None
        self.installed_ids: set[str] = set()
        self.visible_count = self.PAGE_SIZE
        self._busy = False
        self._action_widgets: list[Any] = []
        self._search_job: str | None = None
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        self._build()

    def _build(self) -> None:
        pad = 26
        header = _page_header(
            self,
            "Версии и сборки",
            "Релизы, снапшоты и профили Fabric / Forge. Всё скачивается в вашу папку на D:.",
        )
        header.grid(row=0, column=0, sticky="ew", padx=pad, pady=(22, 14))
        ctk.CTkButton(
            header,
            text="Обновить список",
            width=142,
            height=36,
            corner_radius=10,
            fg_color=COLORS["card_alt"],
            hover_color=COLORS["card_hover"],
            border_width=1,
            border_color=COLORS["border"],
            text_color=COLORS["text"],
            font=font(11, "bold"),
            command=self.app.refresh_versions_clicked,
        ).grid(row=0, column=1, sticky="e")

        toolbar = Card(self, corner_radius=14)
        toolbar.grid(row=1, column=0, sticky="ew", padx=pad, pady=(0, 12))
        toolbar.grid_columnconfigure(1, weight=1)

        self.filter = ctk.CTkSegmentedButton(
            toolbar,
            values=["Релизы", "Снапшоты", "Все", "Установленные"],
            height=38,
            corner_radius=10,
            font=font(11, "bold"),
            fg_color=COLORS["card_alt"],
            selected_color=COLORS["card_hover"],
            selected_hover_color=COLORS["card_hover"],
            unselected_color=COLORS["card_alt"],
            unselected_hover_color=COLORS["card_hover"],
            text_color=COLORS["text"],
            command=self._on_filter_changed,
        )
        self.filter.grid(row=0, column=0, padx=(14, 10), pady=12, sticky="w")
        self.filter.set(self.app.config.version_filter)

        self.search_entry = ctk.CTkEntry(
            toolbar,
            placeholder_text="Поиск по версии…",
            placeholder_text_color=COLORS["dim"],
            height=38,
            corner_radius=10,
            fg_color=COLORS["card_alt"],
            border_color=COLORS["border"],
            text_color=COLORS["text"],
            font=font(12),
        )
        self.search_entry.grid(row=0, column=1, padx=6, pady=12, sticky="ew")
        self.search_entry.bind("<KeyRelease>", lambda _event: self._schedule_search())

        ctk.CTkButton(
            toolbar,
            text="Fabric / Forge",
            width=138,
            height=38,
            corner_radius=10,
            fg_color=COLORS["accent_soft"],
            hover_color=COLORS["card_hover"],
            border_width=1,
            border_color=COLORS["focus"],
            text_color=COLORS["accent_text"],
            font=font(11, "bold"),
            command=self.app.open_loader_dialog,
        ).grid(row=0, column=2, padx=(6, 14), pady=12)

        body = Card(self, corner_radius=14)
        body.grid(row=2, column=0, sticky="nsew", padx=pad, pady=(0, 22))
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(1, weight=1)

        top = ctk.CTkFrame(body, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=16, pady=(12, 8))
        top.grid_columnconfigure(0, weight=1)
        self.count_label = ctk.CTkLabel(
            top,
            text="Загрузка версий…",
            font=font(11),
            text_color=COLORS["muted"],
            anchor="w",
        )
        self.count_label.grid(row=0, column=0, sticky="w")
        self.hint_label = ctk.CTkLabel(
            top,
            text="",
            font=font(10),
            text_color=COLORS["warning_text"],
            anchor="e",
        )
        self.hint_label.grid(row=0, column=1, sticky="e")

        self.scroll = ctk.CTkScrollableFrame(
            body,
            fg_color="transparent",
            scrollbar_fg_color="transparent",
            scrollbar_button_color=COLORS["border"],
            scrollbar_button_hover_color=COLORS["border"],
            corner_radius=0,
        )
        self.scroll.grid(row=1, column=0, sticky="nsew", padx=(10, 4), pady=(0, 4))
        self.scroll.grid_columnconfigure(0, weight=1)
        self.favorites_frame = ctk.CTkFrame(self.scroll, fg_color="transparent")
        self.favorites_frame.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        self.favorites_frame.grid_columnconfigure(0, weight=1)
        self.rows_frame = ctk.CTkFrame(self.scroll, fg_color="transparent")
        self.rows_frame.grid(row=1, column=0, sticky="ew")
        self.rows_frame.grid_columnconfigure(0, weight=1)

        footer = ctk.CTkFrame(body, fg_color="transparent")
        footer.grid(row=2, column=0, sticky="ew", padx=16, pady=(4, 12))
        footer.grid_columnconfigure(0, weight=1)
        self.more_button = ctk.CTkButton(
            footer,
            text="Показать ещё",
            width=160,
            height=34,
            corner_radius=10,
            border_width=1,
            border_color=COLORS["border"],
            fg_color=COLORS["card_alt"],
            hover_color=COLORS["card_hover"],
            text_color=COLORS["text"],
            font=font(11, "bold"),
            command=self._show_more,
        )
        self.more_button.grid(row=0, column=0)
        self.more_button.grid_remove()

        self._render()

    def _on_filter_changed(self, value: str) -> None:
        self.app.config.version_filter = value
        self.app.schedule_save()
        self.visible_count = self.PAGE_SIZE
        self._render()

    def _schedule_search(self) -> None:
        if self._search_job:
            self.after_cancel(self._search_job)
        self._search_job = self.after(220, self._reset_and_render)

    def _reset_and_render(self) -> None:
        self._search_job = None
        self.visible_count = self.PAGE_SIZE
        self._render()

    def _show_more(self) -> None:
        self.visible_count += self.PAGE_SIZE
        self._render()

    def set_data(
        self,
        versions: list[VersionEntry],
        profiles: list[InstalledProfile],
        selected_profile: InstalledProfile | None,
    ) -> None:
        self.versions = versions
        self.profiles = profiles
        self.selected_profile = selected_profile
        self.installed_ids = {p.installed_id for p in profiles}
        self._render()

    def set_hint(self, text: str) -> None:
        self.hint_label.configure(text=text)

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        for widget in self._action_widgets:
            try:
                if busy:
                    widget.configure(state="disabled")
                else:
                    widget.configure(state="normal")
            except Exception:
                pass

    def _matches(self, text: str) -> bool:
        query = self.search_entry.get().strip().lower()
        return not query or query in text.lower()

    def _current_versions(self) -> list[VersionEntry]:
        mode = self.filter.get()
        if mode == "Установленные":
            return []
        result = []
        for entry in self.versions:
            if mode == "Релизы" and entry.type != "release":
                continue
            if mode == "Снапшоты" and entry.type != "snapshot":
                continue
            entry.installed = entry.id in self.installed_ids
            if self._matches(entry.id):
                result.append(entry)
        return result

    @staticmethod
    def _version_favorite_key(entry: VersionEntry) -> str:
        return f"vanilla:{entry.id}"

    @staticmethod
    def _profile_favorite_key(profile: InstalledProfile) -> str:
        return f"{profile.loader}:{profile.installed_id}"

    def _toggle_version_favorite(self, entry: VersionEntry) -> None:
        state = self.app.config.toggle_version_favorite(self._version_favorite_key(entry))
        self.app.schedule_save()
        self.hint_label.configure(
            text=f"♥ {entry.id} закреплена" if state else f"{entry.id} убрана из избранного",
            text_color=COLORS["muted"],
        )
        self._render()

    def _toggle_profile_favorite(self, profile: InstalledProfile) -> None:
        state = self.app.config.toggle_version_favorite(self._profile_favorite_key(profile))
        self.app.schedule_save()
        self.hint_label.configure(
            text=f"♥ {profile.label or profile.installed_id} закреплена"
            if state
            else f"{profile.label or profile.installed_id} убрана из избранного",
            text_color=COLORS["muted"],
        )
        self._render()

    def _favorite_items(self) -> list[tuple[str, Any]]:
        profiles_by_id = {profile.installed_id: profile for profile in self.profiles}
        versions_by_id = {entry.id: entry for entry in self.versions}
        items: list[tuple[str, Any]] = []
        seen: set[str] = set()
        for key in self.app.config.version_favorites:
            loader, separator, installed_id = key.partition(":")
            if not separator or not installed_id:
                continue
            profile = profiles_by_id.get(installed_id)
            if profile is not None:
                if installed_id not in seen:
                    seen.add(installed_id)
                    items.append(("profile", profile))
                continue
            if loader == "vanilla":
                entry = versions_by_id.get(installed_id)
                if entry is not None and installed_id not in seen:
                    seen.add(installed_id)
                    items.append(("version", entry))
        return items

    def _render_favorites(self) -> None:
        for child in self.favorites_frame.winfo_children():
            child.destroy()
        items = self._favorite_items()
        if not items:
            self.favorites_frame.grid_remove()
            return
        self.favorites_frame.grid()

        card = ctk.CTkFrame(
            self.favorites_frame,
            fg_color=COLORS["card_alt"],
            corner_radius=12,
            border_width=1,
            border_color=COLORS["primary"],
        )
        card.grid(row=0, column=0, sticky="ew", padx=(2, 6))
        card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            card,
            text="♥  Избранное",
            font=font(13, "bold"),
            text_color=COLORS["text"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=14, pady=(10, 0))
        ctk.CTkLabel(
            card,
            text="Закреплённые сборки — выбор в один клик.",
            font=font(9),
            text_color=COLORS["muted"],
            anchor="w",
        ).grid(row=1, column=0, sticky="w", padx=14, pady=(1, 6))

        rows = ctk.CTkFrame(card, fg_color="transparent")
        rows.grid(row=2, column=0, sticky="ew", padx=8, pady=(0, 8))
        rows.grid_columnconfigure(0, weight=1)
        for index, (kind, item) in enumerate(items):
            if kind == "profile":
                profile: InstalledProfile = item
                selected = bool(
                    self.selected_profile
                    and self.selected_profile.installed_id == profile.installed_id
                )
                row = InstalledRow(
                    rows,
                    profile,
                    selected,
                    on_choose=self.app.select_installed_profile,
                    favorite=True,
                    on_favorite=self._toggle_profile_favorite,
                )
            else:
                entry: VersionEntry = item
                installed = entry.id in self.installed_ids
                selected = self._is_selected_version(entry, installed)
                row = VersionRow(
                    rows,
                    entry,
                    installed,
                    selected,
                    on_choose=self.app.choose_installed_id,
                    on_install=self.app.install_vanilla,
                    favorite=True,
                    on_favorite=self._toggle_version_favorite,
                    build_label="Vanilla",
                )
            row.grid(row=index, column=0, sticky="ew", padx=(0, 2), pady=(0, 5))
            if not selected:
                self._action_widgets.append(row.action)

    def _render(self) -> None:
        if not hasattr(self, "scroll"):
            return
        for child in self.rows_frame.winfo_children():
            child.destroy()
        self._action_widgets = []
        self._render_favorites()

        mode = self.filter.get()
        if mode == "Установленные":
            profiles = [p for p in self.profiles if self._matches(p.label + " " + p.installed_id)]
            self._render_profiles(profiles)
            self._bind_wheel()
            return

        versions = self._current_versions()
        total = len(versions)
        shown = versions[: self.visible_count]
        self.count_label.configure(
            text=f"Найдено версий: {total} · показано {len(shown)}" if total else "Ничего не найдено"
        )
        self.more_button.grid() if total > len(shown) else self.more_button.grid_remove()

        if not versions:
            empty = EmptyState(
                self.rows_frame,
                "◌",
                "Версии не найдены",
                "Измените фильтр или обновите список версий.",
                "Обновить",
                self.app.refresh_versions_clicked,
            )
            empty.grid(row=0, column=0, sticky="ew", pady=30)
            self._bind_wheel()
            return

        for index, entry in enumerate(shown):
            installed = entry.id in self.installed_ids
            selected = self._is_selected_version(entry, installed)
            row = VersionRow(
                self.rows_frame,
                entry,
                installed,
                selected,
                on_choose=self.app.choose_installed_id,
                on_install=self.app.install_vanilla,
                favorite=self.app.config.is_version_favorite(self._version_favorite_key(entry)),
                on_favorite=self._toggle_version_favorite,
                build_label="Vanilla",
            )
            row.grid(row=index, column=0, sticky="ew", padx=(2, 6), pady=(0, 7))
            if not selected:
                self._action_widgets.append(row.action)
        if self._busy:
            self.set_busy(True)
        self._bind_wheel()

    def _bind_wheel(self) -> None:
        """Bind after IDLE so all inner CTk canvases/labels exist."""
        try:
            self.after_idle(lambda: bind_mousewheel(self.scroll))
        except Exception:
            pass

    def _is_selected_version(self, entry: VersionEntry, installed: bool) -> bool:
        profile = self.selected_profile
        if not profile:
            return False
        if profile.loader == "vanilla":
            return profile.mc_version == entry.id or profile.installed_id == entry.id
        return installed and profile.installed_id == entry.id

    def _render_profiles(self, profiles: list[InstalledProfile]) -> None:
        self.count_label.configure(text=f"Установлено профилей: {len(profiles)}")
        self.more_button.grid_remove()
        if not profiles:
            empty = EmptyState(
                self.rows_frame,
                "◇",
                "Пока ничего не установлено",
                "Выберите релиз или установите Fabric / Forge — профиль появится здесь.",
                "К релизам",
                lambda: (self.filter.set("Релизы"), self._on_filter_changed("Релизы")),
            )
            empty.grid(row=0, column=0, sticky="ew", pady=30)
            return

        for index, profile in enumerate(profiles):
            selected = bool(self.selected_profile and self.selected_profile.installed_id == profile.installed_id)
            row = InstalledRow(
                self.rows_frame,
                profile,
                selected,
                on_choose=self.app.select_installed_profile,
                favorite=self.app.config.is_version_favorite(self._profile_favorite_key(profile)),
                on_favorite=self._toggle_profile_favorite,
            )
            row.grid(row=index, column=0, sticky="ew", padx=(2, 6), pady=(0, 7))
            if not selected:
                self._action_widgets.append(row.action)
        if self._busy:
            self.set_busy(True)


class SettingsPage(ctk.CTkFrame):
    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self._busy = False
        self._path_job: str | None = None
        self._ram_job: str | None = None
        self._buttons: list[ctk.CTkButton] = []
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        self._build()

    def _build(self) -> None:
        pad = 26
        header = _page_header(
            self,
            "Настройки",
            "Память, папка игры и Java. Все данные по умолчанию остаются на диске D:.",
        )
        header.grid(row=0, column=0, sticky="ew", padx=pad, pady=(22, 14))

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

        self._build_memory_card()
        self._build_path_card()
        self._build_java_card()
        self._build_behavior_card()
        self._build_maintenance_card()
        self.after_idle(lambda: bind_mousewheel(self.scroll))

        ctk.CTkLabel(
            self.scroll,
            text=f"{APP_VERSION} · портативная установка · config.json рядом с .exe",
            font=font(9),
            text_color=COLORS["dim"],
        ).grid(row=99, column=0, pady=(2, 18))

    def _card(self, row: int, title: str, subtitle: str = "") -> Card:
        card = Card(self.scroll, corner_radius=14)
        card.grid(row=row, column=0, sticky="ew", pady=(0, 12))
        card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            card,
            text=title,
            font=font(15, "bold"),
            text_color=COLORS["text"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=18, pady=(15, 0))
        if subtitle:
            ctk.CTkLabel(
                card,
                text=subtitle,
                font=font(10),
                text_color=COLORS["muted"],
                anchor="w",
                justify="left",
                wraplength=760,
            ).grid(row=1, column=0, sticky="w", padx=18, pady=(3, 0))
        return card

    def _build_memory_card(self) -> None:
        card = self._card(
            0,
            "Оперативная память",
            f"Выделяется для JVM. Всего в системе: {total_ram_mb() / 1024:g} ГБ, "
            f"рекомендуется {recommended_ram_mb() / 1024:g} ГБ.",
        )
        self.ram_value = ctk.CTkLabel(
            card,
            text=_ram_text(self.app.config.ram_mb),
            font=font(24, "bold"),
            text_color=COLORS["text"],
            anchor="w",
        )
        self.ram_value.grid(row=2, column=0, sticky="w", padx=18, pady=(10, 2))

        self.ram_slider = ctk.CTkSlider(
            card,
            from_=1024,
            to=max_ram_mb(),
            number_of_steps=max(1, (max_ram_mb() - 1024) // 512),
            height=18,
            corner_radius=10,
            fg_color=COLORS["border_soft"],
            progress_color=COLORS["muted"],
            button_color=COLORS["focus"],
            button_hover_color=COLORS["muted"],
            command=self._ram_changed,
        )
        self.ram_slider.grid(row=3, column=0, sticky="ew", padx=18, pady=(4, 0))
        self.ram_slider.set(self.app.config.ram_mb)
        ctk.CTkLabel(
            card,
            text="Меньше памяти — стабильнее для слабых ПК. Больше — для сборок с модами.",
            font=font(9),
            text_color=COLORS["dim"],
            anchor="w",
        ).grid(row=4, column=0, sticky="w", padx=18, pady=(0, 15))

    def _build_path_card(self) -> None:
        card = self._card(
            1,
            "Папка игры",
            "Здесь хранятся версии, библиотеки, ассеты и mods. По умолчанию — D:\\MyMinecraftLauncher\\.minecraft.",
        )
        self.path_var = tk.StringVar(value=str(self.app.config.game_dir))
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.grid(row=2, column=0, sticky="ew", padx=18, pady=(10, 4))
        row.grid_columnconfigure(0, weight=1)
        self.path_entry = ctk.CTkEntry(
            row,
            textvariable=self.path_var,
            height=40,
            corner_radius=10,
            fg_color=COLORS["card_alt"],
            border_color=COLORS["border"],
            font=font(11),
        )
        self.path_entry.grid(row=0, column=0, sticky="ew", padx=(0, 7))
        browse = ctk.CTkButton(
            row,
            text="Обзор",
            width=82,
            height=40,
            corner_radius=10,
            fg_color=COLORS["card_alt"],
            hover_color=COLORS["card_hover"],
            border_width=1,
            border_color=COLORS["border"],
            text_color=COLORS["text"],
            font=font(11, "bold"),
            command=self._browse,
        )
        browse.grid(row=0, column=1, padx=3)
        apply_btn = ctk.CTkButton(
            row,
            text="Применить",
            width=94,
            height=40,
            corner_radius=10,
            border_width=1,
            border_color=COLORS["border"],
            fg_color=COLORS["accent"],
            hover_color=COLORS["accent_hover"],
            text_color=COLORS["text"],
            font=font(11, "bold"),
            command=self._apply_path,
        )
        apply_btn.grid(row=0, column=2, padx=(3, 0))
        self._buttons.extend([browse, apply_btn])

        info = ctk.CTkFrame(card, fg_color="transparent")
        info.grid(row=3, column=0, sticky="ew", padx=18, pady=(2, 12))
        info.grid_columnconfigure(0, weight=1)
        self.path_info = ctk.CTkLabel(
            info,
            text="",
            font=font(9),
            text_color=COLORS["muted"],
            anchor="w",
            justify="left",
        )
        self.path_info.grid(row=0, column=0, sticky="w")
        self.path_warning = ctk.CTkLabel(
            info,
            text="",
            font=font(9, "bold"),
            text_color=COLORS["warning_text"],
            anchor="w",
        )
        self.path_warning.grid(row=1, column=0, sticky="w")
        ctk.CTkButton(
            info,
            text="Открыть папку",
            width=122,
            height=30,
            corner_radius=10,
            fg_color="transparent",
            hover_color=COLORS["card_hover"],
            border_width=1,
            border_color=COLORS["border"],
            text_color=COLORS["muted"],
            font=font(10, "bold"),
            command=self.app.open_game_dir,
        ).grid(row=0, column=1, rowspan=2, sticky="e")
        self.refresh_path()

    def _build_java_card(self) -> None:
        card = self._card(
            2,
            "Java",
            "Java 8/17/21 скачивается автоматически в <папка игры>\\runtime — тоже на D:.",
        )
        self.java_status = ctk.CTkLabel(
            card,
            text="Проверка…",
            font=font(11, "bold"),
            text_color=COLORS["text"],
            anchor="w",
        )
        self.java_status.grid(row=2, column=0, sticky="w", padx=18, pady=(10, 2))
        self.java_path = ctk.CTkLabel(
            card,
            text="",
            font=font(8, family="Consolas"),
            text_color=COLORS["dim"],
            anchor="w",
            justify="left",
            wraplength=780,
        )
        self.java_path.grid(row=3, column=0, sticky="w", padx=18, pady=(0, 10))
        btn = ctk.CTkButton(
            card,
            text="Проверить / установить Java",
            width=200,
            height=34,
            corner_radius=10,
            fg_color=COLORS["card_alt"],
            hover_color=COLORS["card_hover"],
            border_width=1,
            border_color=COLORS["border"],
            text_color=COLORS["text"],
            font=font(10, "bold"),
            command=self.app.install_java_for_selected,
        )
        btn.grid(row=4, column=0, sticky="w", padx=18, pady=(0, 15))
        self._buttons.append(btn)
        self.refresh_java(self.app.service.installed_java())

    def _build_behavior_card(self) -> None:
        card = self._card(3, "Поведение", "Мелочи, которые делают запуск удобнее.")
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.grid(row=2, column=0, sticky="ew", padx=18, pady=(10, 14))
        row.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            row,
            text="Сворачивать лаунчер после запуска игры",
            font=font(11),
            text_color=COLORS["text"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w")
        self.minimize_var = tk.IntVar(value=1 if self.app.config.minimize_on_launch else 0)
        ctk.CTkSwitch(
            row,
            text="",
            width=44,
            variable=self.minimize_var,
            onvalue=1,
            offvalue=0,
            progress_color=COLORS["primary"],
            button_color=COLORS["white"],
            command=self._minimize_changed,
        ).grid(row=0, column=1, sticky="e")

        row2 = ctk.CTkFrame(card, fg_color="transparent")
        row2.grid(row=3, column=0, sticky="ew", padx=18, pady=(0, 14))
        row2.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            row2,
            text="Скины друзей в игре (authlib-injector)",
            font=font(11),
            text_color=COLORS["text"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w")
        self.skins_var = tk.IntVar(value=1 if self.app.config.skins_enabled else 0)
        ctk.CTkSwitch(
            row2,
            text="",
            width=44,
            variable=self.skins_var,
            onvalue=1,
            offvalue=0,
            progress_color=COLORS["primary"],
            button_color=COLORS["white"],
            command=self._skins_changed,
        ).grid(row=0, column=1, sticky="e")

    def _build_maintenance_card(self) -> None:
        card = self._card(4, "Обслуживание", "Быстрый доступ к файлам и конфигурации.")
        buttons = ctk.CTkFrame(card, fg_color="transparent")
        buttons.grid(row=2, column=0, sticky="ew", padx=18, pady=(10, 15))
        items = [
            ("mods", self.app.open_mods),
            ("Логи", self.app.open_logs),
            ("config.json", self.app.open_config),
            ("Сбросить путь", self._reset_path),
        ]
        for index, (label, command) in enumerate(items):
            button = ctk.CTkButton(
                buttons,
                text=label,
                height=34,
                corner_radius=10,
                fg_color=COLORS["card_alt"],
                hover_color=COLORS["card_hover"],
                border_width=1,
                border_color=COLORS["border_soft"],
                text_color=COLORS["text"],
                font=font(10, "bold"),
                command=command,
            )
            button.grid(row=0, column=index, sticky="ew", padx=(0 if index == 0 else 6, 0))
            buttons.grid_columnconfigure(index, weight=1)
            self._buttons.append(button)

    # ------------------------------------------------------------------ actions

    def _ram_changed(self, value: float) -> None:
        mb = int(round(value / 512) * 512)
        mb = max(1024, min(max_ram_mb(), mb))
        self.ram_value.configure(text=_ram_text(mb))
        self.app.config.ram_mb = mb
        self.app.home.refresh_system()
        if self._ram_job:
            self.after_cancel(self._ram_job)
        self._ram_job = self.after(450, self.app.save_config_now)

    def _browse(self) -> None:
        initial = self.app.config.game_dir
        chosen = filedialog.askdirectory(
            title="Выберите папку .minecraft",
            initialdir=str(initial if initial.exists() else initial.parent),
        )
        if chosen:
            self.path_var.set(chosen)

    def _apply_path(self) -> None:
        text = self.path_var.get().strip()
        if not text:
            self.path_warning.configure(text="Укажите или выберите папку.")
            return
        try:
            target = Path(text).expanduser().resolve()
        except (OSError, ValueError):
            self.path_warning.configure(text="Некорректный путь.")
            return
        if target.is_file():
            self.path_warning.configure(text="Это файл, а не папка.")
            return
        if self.app.busy or self.app.game_running:
            self.path_warning.configure(text="Дождитесь завершения текущей задачи или игры.")
            return
        try:
            self.app.service.set_game_dir(target)
            self.app.config.save()
        except OSError as exc:
            self.path_warning.configure(text=f"Не удалось создать папку: {exc}")
            return
        self.path_var.set(str(self.app.config.game_dir))
        self.refresh_path()
        self.app.on_game_dir_changed()
        self.app.toast("Папка игры обновлена")

    def _reset_path(self) -> None:
        from .config import default_game_dir

        self.path_var.set(str(default_game_dir()))
        self._apply_path()

    def _minimize_changed(self) -> None:
        self.app.config.minimize_on_launch = bool(self.minimize_var.get())
        self.app.save_config_now()

    def _skins_changed(self) -> None:
        self.app.config.skins_enabled = bool(self.skins_var.get())
        self.app.save_config_now()

    # ------------------------------------------------------------------- update

    def refresh_path(self) -> None:
        path = self.app.config.game_dir
        free = format_free_space(path)
        self.path_info.configure(text=f"Свободно на диске: {free}")
        self.path_warning.configure(
            text="Внимание: папка находится на диске C: — она будет занимать место на системном диске."
            if (path.drive or "").upper() == "C:"
            else ""
        )

    def refresh_java(self, runtime: JavaRuntime | None) -> None:
        if runtime:
            self.java_status.configure(text="Java готова", text_color=COLORS["success_text"])
            self.java_path.configure(text=runtime.path)
        else:
            self.java_status.configure(
                text="Java ещё не установлена — появится при первом запуске.",
                text_color=COLORS["muted"],
            )
            self.java_path.configure(text=str(self.app.config.game_dir / "runtime"))

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        for button in self._buttons:
            try:
                button.configure(state="disabled" if busy else "normal")
            except Exception:
                pass

    def on_show(self) -> None:
        self.path_var.set(str(self.app.config.game_dir))
        self.ram_slider.set(self.app.config.ram_mb)
        self.ram_value.configure(text=_ram_text(self.app.config.ram_mb))
        self.minimize_var.set(1 if self.app.config.minimize_on_launch else 0)
        self.skins_var.set(1 if self.app.config.skins_enabled else 0)
        self.refresh_path()
        self.refresh_java(self.app.service.installed_java())
        self.after_idle(lambda: bind_mousewheel(self.scroll))
