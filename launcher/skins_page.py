from __future__ import annotations

import logging
import math
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk
from PIL import ImageTk

from .config import validate_nickname
from .skin_render import head_avatar, render_skin
from .skins import (
    CATALOG,
    CATALOG_BY_NICK,
    CATEGORY_KEYWORDS,
    Skin,
    cached_catalog_skin,
    cached_skin_by_id,
    fetch_skin_by_nick,
    import_local_png,
    skin_id_for_nick,
)
from .theme import COLORS, R_BUTTON, R_CARD, R_INPUT, font, make_avatar
from .widgets import Card


logger = logging.getLogger("nova.skins_page")

CATEGORIES: tuple[tuple[str, str | None], ...] = (
    ("Все", None),
    ("Избранное ♥", "favorites"),
    ("Популярные", "popular"),
    ("Рыцари", "knight"),
    ("Ассасины", "assassin"),
    ("Нефы / Мрачные", "dark"),
    ("Мужские", "male"),
    ("Девчачьи", "female"),
    ("3D-слои", "3d"),
    ("Классика / 2D", "classic"),
)

PAGE_SIZE = 24
CARD_COLUMNS = 4


class SkinsPage(ctk.CTkFrame):
    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.current: Skin | None = None
        self.yaw = math.radians(-28)
        self._photo = None
        self._drag_x = None
        self._cards: dict[str, tuple[ctk.CTkFrame, ctk.CTkButton, ctk.CTkButton]] = {}
        self._head_cache: dict[tuple[str, int], ctk.CTkImage] = {}
        self.category = "Все"
        self.search_query = ""
        self.visible_count = PAGE_SIZE
        self._catalog: list[Skin] = []
        self._added: list[Skin] = []
        self._pending: set[str] = set()
        self._search_pending: set[str] = set()
        self._queue: queue.Queue = queue.Queue()
        self._poll_job: str | None = None
        self._category_buttons: dict[str, ctk.CTkButton] = {}
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        self._build()
        self._load_catalog()
        self._restore_applied()
        self._style_category_buttons()
        self._render_catalog()
        self._update_apply_button()
        self._poll_job = self.after(120, self._poll_queue)

    # ------------------------------------------------------------------ UI
    def _build(self) -> None:
        pad = 26
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=pad, pady=(22, 14))
        header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            header, text="Скины", font=font(28, "bold"), text_color=COLORS["text"], anchor="w",
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            header,
            text="128 реальных скинов с категориями, избранным и обзором 360°. Применённый скин видят друзья в игре.",
            font=font(12), text_color=COLORS["muted"], anchor="w",
        ).grid(row=1, column=0, sticky="w", pady=(4, 0))

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=1, column=0, sticky="nsew", padx=pad, pady=(0, 22))
        body.grid_columnconfigure(0, weight=1)
        body.grid_columnconfigure(1, minsize=300)
        body.grid_rowconfigure(0, weight=1)

        # ---------------------------------------------------- catalog (left)
        left = Card(body, corner_radius=R_CARD)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(3, weight=1)

        search_row = ctk.CTkFrame(left, fg_color="transparent")
        search_row.grid(row=0, column=0, sticky="ew", padx=16, pady=(16, 8))
        search_row.grid_columnconfigure(0, weight=1)
        self.search_var = tk.StringVar()
        self.search_entry = ctk.CTkEntry(
            search_row, textvariable=self.search_var,
            placeholder_text="Ник или тег: рыцарь, мрачный, 3d…",
            height=38, corner_radius=R_INPUT, fg_color=COLORS["card_alt"],
            border_color=COLORS["border"], text_color=COLORS["text"], font=font(12),
        )
        self.search_entry.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.search_entry.bind("<Return>", lambda _e: self._search())
        ctk.CTkButton(
            search_row, text="Найти", width=84, height=38, corner_radius=R_BUTTON,
            border_width=1, border_color=COLORS["border"],
            fg_color=COLORS["accent"], hover_color=COLORS["accent_hover"],
            text_color=COLORS["text"], font=font(11, "bold"), command=self._search,
        ).grid(row=0, column=1)

        pills = ctk.CTkFrame(left, fg_color="transparent")
        pills.grid(row=1, column=0, sticky="ew", padx=13, pady=(0, 6))
        for index, (label, _tag) in enumerate(CATEGORIES):
            row, column = divmod(index, 5)
            button = ctk.CTkButton(
                pills, text=label, height=27, corner_radius=999,
                font=font(9, "bold"), command=lambda name=label: self._set_category(name),
            )
            button.grid(row=row, column=column, sticky="ew", padx=3, pady=3)
            pills.grid_columnconfigure(column, weight=1)
            self._category_buttons[label] = button

        self.status = ctk.CTkLabel(
            left, text="Выберите скин или найдите ник / тег. Карточки грузятся по 24.",
            font=font(10), text_color=COLORS["muted"], anchor="w", justify="left", wraplength=560,
        )
        self.status.grid(row=2, column=0, sticky="w", padx=16, pady=(0, 8))

        self.grid_scroll = ctk.CTkScrollableFrame(
            left, fg_color="transparent", scrollbar_button_color=COLORS["border"],
            scrollbar_button_hover_color=COLORS["card_hover"], corner_radius=0,
        )
        self.grid_scroll.grid(row=3, column=0, sticky="nsew", padx=(10, 4), pady=(0, 4))
        for col in range(CARD_COLUMNS):
            self.grid_scroll.grid_columnconfigure(col, weight=1)

        footer = ctk.CTkFrame(left, fg_color="transparent")
        footer.grid(row=4, column=0, sticky="ew", padx=16, pady=(8, 16))
        footer.grid_columnconfigure(1, weight=1)
        ctk.CTkButton(
            footer, text="Загрузить свой .png", height=32, corner_radius=R_BUTTON,
            border_width=1, border_color=COLORS["border"],
            fg_color=COLORS["accent"], hover_color=COLORS["accent_hover"],
            text_color=COLORS["muted"], font=font(10, "bold"), command=self._upload,
        ).grid(row=0, column=0, sticky="w")
        self.count_label = ctk.CTkLabel(
            footer, text="", font=font(9), text_color=COLORS["dim"], anchor="w",
        )
        self.count_label.grid(row=0, column=1, sticky="w", padx=10)
        self.more_button = ctk.CTkButton(
            footer, text="Показать ещё", width=134, height=32, corner_radius=R_BUTTON,
            border_width=1, border_color=COLORS["border"],
            fg_color=COLORS["card_alt"], hover_color=COLORS["card_hover"],
            text_color=COLORS["text"], font=font(10, "bold"), command=self._show_more,
        )
        self.more_button.grid(row=0, column=2, sticky="e")
        self.more_button.grid_remove()

        # ---------------------------------------------------- preview (right)
        right = Card(body, corner_radius=R_CARD)
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            right, text="Предпросмотр 360°", font=font(14, "bold"),
            text_color=COLORS["text"], anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=16, pady=(14, 2))
        ctk.CTkLabel(
            right, text="Потяните мышью или поверните кнопками", font=font(9),
            text_color=COLORS["dim"], anchor="w",
        ).grid(row=1, column=0, sticky="w", padx=16, pady=(0, 4))

        self.canvas = tk.Canvas(
            right, width=240, height=340, bg=COLORS["card_alt"],
            highlightthickness=1, highlightbackground=COLORS["border"], cursor="hand2",
        )
        self.canvas.grid(row=2, column=0, padx=16, pady=(4, 8))
        self.canvas.bind("<Button-1>", self._drag_start)
        self.canvas.bind("<B1-Motion>", self._drag_move)
        self.canvas.bind("<ButtonRelease-1>", self._drag_end)
        self._draw_placeholder()

        rot = ctk.CTkFrame(right, fg_color="transparent")
        rot.grid(row=3, column=0, pady=(0, 8))
        for column, (label, delta) in enumerate((("⟲", -0.35), ("⟳", 0.35))):
            ctk.CTkButton(
                rot, text=label, width=44, height=30, corner_radius=R_BUTTON,
                border_width=1, border_color=COLORS["border"],
                fg_color=COLORS["accent"], hover_color=COLORS["accent_hover"],
                text_color=COLORS["text"], font=font(14),
                command=lambda value=delta: self._rotate(value),
            ).grid(row=0, column=column, padx=(0, 6) if column == 0 else 0)

        self.model_seg = ctk.CTkSegmentedButton(
            right, values=["Classic 4px", "Slim 3px"], height=34, corner_radius=R_INPUT,
            font=font(10, "bold"), fg_color=COLORS["card_alt"],
            selected_color=COLORS["card_hover"], selected_hover_color=COLORS["card_hover"],
            unselected_color=COLORS["card_alt"], unselected_hover_color=COLORS["card_hover"],
            text_color=COLORS["text"], command=self._model_changed,
        )
        self.model_seg.set("Classic 4px")
        self.model_seg.grid(row=4, column=0, sticky="ew", padx=16, pady=(0, 10))

        self.apply_button = ctk.CTkButton(
            right, text="Применить", height=42, corner_radius=R_BUTTON,
            fg_color=COLORS["primary"], hover_color=COLORS["primary_hover"],
            text_color=COLORS["primary_text"], font=font(13, "bold"), command=self._apply,
        )
        self.apply_button.grid(row=5, column=0, sticky="ew", padx=16, pady=(0, 16))

    # ------------------------------------------------------------- catalog
    def _load_catalog(self) -> None:
        self._catalog = [cached_catalog_skin(entry) for entry in CATALOG]
        self._added = []
        for skin_id in reversed(self.app.config.skin_added):
            skin = self._resolve_skin_id(skin_id)
            if skin is not None and not any(item.id.lower() == skin.id.lower() for item in self._added):
                self._added.append(skin)

    def _resolve_skin_id(self, skin_id: str) -> Skin | None:
        for skin in self._catalog:
            if skin.id.lower() == skin_id.lower():
                return skin
        for skin in self._added:
            if skin.id.lower() == skin_id.lower():
                return skin
        cached = cached_skin_by_id(skin_id)
        if cached is not None:
            return cached
        lower = skin_id.lower()
        if lower.startswith("nick_"):
            nickname = skin_id[5:]
            if validate_nickname(nickname)[0]:
                entry = CATALOG_BY_NICK.get(nickname.lower())
                return Skin(
                    id=skin_id_for_nick(nickname),
                    name=entry.nickname if entry else nickname,
                    nickname=nickname,
                    tags=entry.tags if entry else (),
                )
        if lower.startswith("local_"):
            return Skin(id=skin_id, name="Мой скин", source="local")
        return None

    def _restore_applied(self) -> None:
        applied = self.app.config.applied_skin
        if not applied.get("id"):
            return
        skin = self._resolve_skin_id(str(applied["id"]))
        if skin is None:
            return
        skin.model = "slim" if applied.get("model") == "slim" else skin.model
        self.current = skin
        self.model_seg.set("Slim 3px" if skin.model == "slim" else "Classic 4px")
        if skin.png:
            self._render()
        elif skin.nickname:
            self._request_skin(skin)
            self.status.configure(text=f"Восстанавливаю применённый скин {skin.name}…", text_color=COLORS["muted"])

    def _all_items(self) -> list[Skin]:
        result: list[Skin] = []
        seen: set[str] = set()
        for skin in [*self._added, *self._catalog]:
            key = skin.id.lower()
            if key in seen:
                continue
            seen.add(key)
            result.append(skin)
        return result

    def _items_for_category(self) -> list[Skin]:
        if self.category == "Избранное ♥":
            items: list[Skin] = []
            seen: set[str] = set()
            for skin_id in self.app.config.skin_favorites:
                skin = self._resolve_skin_id(skin_id)
                if skin is None or skin.id.lower() in seen:
                    continue
                seen.add(skin.id.lower())
                items.append(skin)
            return items
        base = self._all_items()
        tag = dict(CATEGORIES).get(self.category)
        if tag:
            base = [skin for skin in base if tag in skin.tags]
        query = self.search_query.strip().lower()
        if query:
            base = [skin for skin in base if self._matches_query(skin, query)]
        return base

    @staticmethod
    def _matches_query(skin: Skin, query: str) -> bool:
        values = [skin.name.lower(), skin.nickname.lower(), *skin.tags]
        for tag in skin.tags:
            values.extend(CATEGORY_KEYWORDS.get(tag, ()))
        return any(query in value for value in values)

    def _style_category_buttons(self) -> None:
        for label, button in self._category_buttons.items():
            active = label == self.category
            button.configure(
                fg_color=COLORS["card_hover"] if active else COLORS["card_alt"],
                hover_color=COLORS["card_hover"],
                border_width=1,
                border_color=COLORS["muted"] if active else COLORS["border"],
                text_color=COLORS["text"] if active else COLORS["muted"],
            )

    def _set_category(self, label: str, *, clear_search: bool = True) -> None:
        self.category = label
        if clear_search:
            self.search_query = ""
            self.search_var.set("")
        self.visible_count = PAGE_SIZE
        self._style_category_buttons()
        self._render_catalog()

    def _render_catalog(self) -> None:
        for child in self.grid_scroll.winfo_children():
            child.destroy()
        self._cards.clear()

        items = self._items_for_category()
        total = len(items)
        shown = items[: self.visible_count]
        if total:
            self.count_label.configure(text=f"Показано {len(shown)} из {total}")
        else:
            self.count_label.configure(text="")
        if total > len(shown):
            self.more_button.grid()
        else:
            self.more_button.grid_remove()

        if not shown:
            text = (
                "В избранном пока пусто. Нажмите ♡ на любом скине."
                if self.category == "Избранное ♥"
                else "Ничего не найдено. Попробуйте другой ник или тег."
            )
            ctk.CTkLabel(
                self.grid_scroll, text=text, font=font(12), text_color=COLORS["muted"],
                justify="center", wraplength=420,
            ).grid(row=0, column=0, columnspan=CARD_COLUMNS, pady=40)
            return

        for index, skin in enumerate(shown):
            self._add_card(skin, index)
            if not skin.png and skin.nickname:
                self._request_skin(skin)

        if self.search_query:
            self.status.configure(
                text=f"Найдено: {total} · «{self.search_query}»",
                text_color=COLORS["muted"],
            )

    def _head_image(self, skin: Skin, size: int = 48) -> ctk.CTkImage:
        png_key = skin.png[:64] if skin.png else b""
        key = (f"{skin.id}:{len(skin.png)}:{hash(png_key)}", size)
        cached = self._head_cache.get(key)
        if cached is not None:
            return cached
        if skin.png:
            try:
                image = head_avatar(skin.png, size)
            except Exception:
                image = None
            if image is not None:
                result = ctk.CTkImage(light_image=image, dark_image=image, size=(size, size))
                self._head_cache[key] = result
                return result
        return make_avatar(skin.name, size)

    def _add_card(self, skin: Skin, index: int) -> None:
        selected = bool(self.current and self.current.id.lower() == skin.id.lower())
        frame = ctk.CTkFrame(
            self.grid_scroll,
            fg_color=COLORS["card_alt"],
            corner_radius=12,
            border_width=1,
            border_color=COLORS["primary"] if selected else COLORS["border"],
        )
        frame.grid(
            row=index // CARD_COLUMNS, column=index % CARD_COLUMNS,
            padx=5, pady=5, sticky="nsew",
        )
        image = self._head_image(skin)
        button = ctk.CTkButton(
            frame, text=skin.name, image=image, compound="top",
            width=104, height=106, corner_radius=10, border_width=0,
            fg_color="transparent", hover_color=COLORS["card_hover"],
            text_color=COLORS["text"], font=font(9, "bold"),
            command=lambda item=skin: self.select(item),
        )
        button.grid(row=0, column=0, sticky="nsew", padx=3, pady=(3, 2))
        favorite = self.app.config.is_skin_favorite(skin.id)
        heart = ctk.CTkButton(
            frame, text="♥" if favorite else "♡", width=25, height=25,
            corner_radius=8, fg_color="transparent", hover_color=COLORS["card_hover"],
            text_color=COLORS["danger_text"] if favorite else COLORS["dim"],
            font=font(14), command=lambda item=skin: self._toggle_favorite(item),
        )
        heart.place(relx=1.0, x=-5, y=5, anchor="ne")
        self._cards[skin.id.lower()] = (frame, button, heart)

    def _update_card_visual(self, skin: Skin) -> None:
        entry = self._cards.get(skin.id.lower())
        if entry is None:
            return
        frame, button, heart = entry
        button.configure(image=self._head_image(skin))
        favorite = self.app.config.is_skin_favorite(skin.id)
        heart.configure(
            text="♥" if favorite else "♡",
            text_color=COLORS["danger_text"] if favorite else COLORS["dim"],
        )
        selected = bool(self.current and self.current.id.lower() == skin.id.lower())
        frame.configure(border_color=COLORS["primary"] if selected else COLORS["border"])

    def _toggle_favorite(self, skin: Skin) -> None:
        state = self.app.config.toggle_skin_favorite(skin.id)
        self.app.schedule_save()
        self._update_card_visual(skin)
        self.status.configure(
            text=f"♥ {skin.name} добавлен в избранное" if state else f"{skin.name} убран из избранного",
            text_color=COLORS["muted"] if state else COLORS["dim"],
        )
        if self.category == "Избранное ♥":
            self.visible_count = max(PAGE_SIZE, len(self.app.config.skin_favorites))
            self._render_catalog()

    def _show_more(self) -> None:
        self.visible_count += PAGE_SIZE
        self._render_catalog()

    def _request_skin(self, skin: Skin) -> None:
        key = skin.id.lower()
        if not skin.nickname or skin.png or key in self._pending:
            return
        self._pending.add(key)

        def worker() -> None:
            try:
                loaded = fetch_skin_by_nick(skin.nickname)
            except Exception as exc:
                self._queue.put(("skin_error", skin, str(exc)))
            else:
                skin.png = loaded.png
                skin.model = loaded.model
                skin.legacy = loaded.legacy
                skin.source = loaded.source
                skin.tags = loaded.tags
                self._queue.put(("skin_loaded", skin))

        threading.Thread(target=worker, name=f"skin-{skin.nickname}", daemon=True).start()

    def _poll_queue(self) -> None:
        self._poll_job = None
        try:
            for _ in range(24):
                try:
                    event = self._queue.get_nowait()
                except queue.Empty:
                    break
                kind = event[0]
                if kind == "skin_loaded":
                    skin: Skin = event[1]
                    self._pending.discard(skin.id.lower())
                    self._update_card_visual(skin)
                    if self.current and self.current.id.lower() == skin.id.lower():
                        applied = self.app.config.applied_skin
                        if (
                            not skin.legacy
                            and applied.get("id", "").lower() == skin.id.lower()
                        ):
                            skin.model = "slim" if applied.get("model") == "slim" else "classic"
                        self.current = skin
                        self.model_seg.set("Slim 3px" if skin.model == "slim" else "Classic 4px")
                        self._render()
                        self._update_apply_button()
                        self.status.configure(
                            text=f"Загружен скин: {skin.name}", text_color=COLORS["success_text"],
                        )
                elif kind == "skin_error":
                    skin = event[1]
                    self._pending.discard(skin.id.lower())
                    if not self.search_query:
                        self.status.configure(
                            text=f"{skin.name}: {event[2]}", text_color=COLORS["dim"],
                        )
                elif kind == "search_ok":
                    self._on_remote_found(event[1], event[2])
                elif kind == "search_error":
                    self._search_pending.discard(str(event[2]).lower())
                    if not self._items_for_category():
                        self.status.configure(text=event[1], text_color=COLORS["danger_text"])
        except tk.TclError:
            return
        try:
            self._poll_job = self.after(120, self._poll_queue)
        except tk.TclError:
            self._poll_job = None

    # -------------------------------------------------------------- search
    def _search(self) -> None:
        query = self.search_var.get().strip()
        self.search_query = query
        self.category = "Все"
        self._style_category_buttons()
        self.visible_count = PAGE_SIZE
        if not query:
            self._render_catalog()
            return

        self._render_catalog()
        known = self._find_skin(query)
        if known is not None:
            self.select(known)
            if not known.png and known.nickname:
                self._request_skin(known)
            self.status.configure(
                text=f"Найден в каталоге: {known.name}", text_color=COLORS["success_text"],
            )
            return

        valid, _message = validate_nickname(query)
        if not valid:
            if self._items_for_category():
                self.status.configure(
                    text=f"Показаны скины по запросу «{query}».",
                    text_color=COLORS["muted"],
                )
            else:
                self.status.configure(
                    text="Ничего не найдено. Введите ник игрока или тег: рыцарь, мрачный, 3d.",
                    text_color=COLORS["warning_text"],
                )
            return

        key = query.lower()
        if key in self._search_pending:
            return
        self._search_pending.add(key)
        self.status.configure(text=f"Ищу {query} в интернете…", text_color=COLORS["muted"])

        def worker() -> None:
            try:
                skin = fetch_skin_by_nick(query)
            except Exception as exc:
                self._queue.put(("search_error", str(exc), query))
            else:
                self._queue.put(("search_ok", skin, query))

        threading.Thread(target=worker, name=f"skin-search-{query}", daemon=True).start()

    def _find_skin(self, nickname: str) -> Skin | None:
        lower = nickname.lower()
        for skin in self._all_items():
            if skin.nickname.lower() == lower or skin.name.lower() == lower:
                return skin
        return None

    def _on_remote_found(self, skin: Skin, query: str) -> None:
        self._search_pending.discard(query.lower())
        catalog_skin = None
        for item in self._catalog:
            if item.id.lower() == skin.id.lower():
                catalog_skin = item
                break
        if catalog_skin is not None:
            catalog_skin.png = skin.png
            catalog_skin.model = skin.model
            catalog_skin.legacy = skin.legacy
            skin = catalog_skin
        else:
            self._added = [item for item in self._added if item.id.lower() != skin.id.lower()]
            self._added.insert(0, skin)
            if self.app.config.add_skin_to_general(skin.id):
                self.app.schedule_save()

        self.category = "Все"
        self._style_category_buttons()
        self.search_query = query
        self.search_var.set(query)
        self.visible_count = max(PAGE_SIZE, 1)
        self._render_catalog()
        self.select(skin)
        self.status.configure(
            text=f"Найден скин: {skin.name} · добавлен в общий список",
            text_color=COLORS["success_text"],
        )

    def _upload(self) -> None:
        path = filedialog.askopenfilename(
            title="Выберите скин PNG", filetypes=[("Minecraft skin", "*.png")],
        )
        if not path:
            return
        try:
            skin = import_local_png(Path(path))
        except Exception as exc:
            self.status.configure(text=str(exc), text_color=COLORS["danger_text"])
            return
        self._added = [item for item in self._added if item.id.lower() != skin.id.lower()]
        self._added.insert(0, skin)
        if self.app.config.add_skin_to_general(skin.id):
            self.app.schedule_save()
        self.category = "Все"
        self.search_query = ""
        self.search_var.set("")
        self.visible_count = PAGE_SIZE
        self._style_category_buttons()
        self._render_catalog()
        self.select(skin)
        self.status.configure(
            text=f"Свой скин «{skin.name}» добавлен в общий список.",
            text_color=COLORS["success_text"],
        )

    # ------------------------------------------------------------- preview
    def select(self, skin: Skin) -> None:
        self.current = skin
        self.model_seg.set("Slim 3px" if skin.model == "slim" else "Classic 4px")
        self.status.configure(text=f"Выбран: {skin.name} · {skin.model}", text_color=COLORS["text"])
        for item_id, (frame, _button, _heart) in self._cards.items():
            frame.configure(border_color=COLORS["primary"] if item_id == skin.id.lower() else COLORS["border"])
        if skin.png:
            self._render()
        elif skin.nickname:
            self._request_skin(skin)
        self._update_apply_button()

    def _model_changed(self, value: str) -> None:
        if not self.current:
            return
        if self.current.legacy and value.startswith("Slim"):
            self.model_seg.set("Classic 4px")
            self.status.configure(
                text="У этого скина классическая модель 4px — Slim недоступен.",
                text_color=COLORS["warning_text"],
            )
            return
        self.current.model = "slim" if value.startswith("Slim") else "classic"
        if self.current.png:
            self._render()
        self._update_apply_button()

    def _rotate(self, delta: float) -> None:
        self.yaw += delta
        if self.current and self.current.png:
            self._render()

    def _drag_start(self, event) -> None:
        self._drag_x = event.x

    def _drag_move(self, event) -> None:
        if self._drag_x is None:
            self._drag_x = event.x
            return
        self.yaw += (event.x - self._drag_x) * 0.012
        self._drag_x = event.x
        if self.current and self.current.png:
            self._render()

    def _drag_end(self, _event) -> None:
        self._drag_x = None

    def _draw_placeholder(self) -> None:
        self.canvas.delete("all")
        self.canvas.create_text(
            120, 165, text="Выберите скин\nиз каталога", fill=COLORS["dim"],
            font=("Segoe UI", 13), justify="center",
        )

    def _render(self) -> None:
        if not self.current or not self.current.png:
            return
        try:
            img = render_skin(self.current.png, self.current.model, self.yaw, 240, 340)
            self._photo = ImageTk.PhotoImage(img)
            self.canvas.delete("all")
            self.canvas.create_image(120, 170, image=self._photo)
        except Exception:
            logger.debug("Не удалось отрисовать скин", exc_info=True)

    # --------------------------------------------------------------- apply
    def _is_applied(self, skin: Skin) -> bool:
        applied = self.app.config.applied_skin
        return bool(
            applied.get("id")
            and applied["id"].lower() == skin.id.lower()
            and applied.get("model", "classic") == skin.model
        )

    def _update_apply_button(self) -> None:
        if self.current and self._is_applied(self.current):
            self.apply_button.configure(
                text="Применено ✓",
                state="disabled",
                fg_color=COLORS["success_soft"],
                hover_color=COLORS["success_soft"],
                text_color=COLORS["success_text"],
                text_color_disabled=COLORS["success_text"],
            )
        else:
            self.apply_button.configure(
                text="Применить",
                state="normal",
                fg_color=COLORS["primary"],
                hover_color=COLORS["primary_hover"],
                text_color=COLORS["primary_text"],
                text_color_disabled=COLORS["muted"],
            )

    def mark_applied(self, skin: Skin) -> None:
        self._update_apply_button()

    def _apply(self) -> None:
        if not self.current:
            self.status.configure(text="Сначала выберите скин.", text_color=COLORS["warning_text"])
            return
        if not self.current.png:
            self.status.configure(text="Скин ещё загружается…", text_color=COLORS["muted"])
            if self.current.nickname:
                self._request_skin(self.current)
            return
        self.app.apply_skin(self.current)
        self._update_apply_button()

    def on_show(self) -> None:
        if self.current:
            if self.current.png:
                self._render()
            elif self.current.nickname:
                self._request_skin(self.current)
        self._update_apply_button()
