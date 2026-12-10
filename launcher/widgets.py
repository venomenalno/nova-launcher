from __future__ import annotations

import tkinter as tk
from datetime import datetime
from pathlib import Path
from typing import Callable

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageFont, ImageTk

from .service import InstalledProfile, VersionEntry
from .theme import COLORS, R_BUTTON, R_CARD, R_CHIP, R_NAV, font


class Card(ctk.CTkFrame):
    def __init__(self, master, **kwargs):
        kwargs.setdefault("fg_color", COLORS["card"])
        kwargs.setdefault("corner_radius", R_CARD)
        kwargs.setdefault("border_width", 1)
        kwargs.setdefault("border_color", COLORS["border"])
        super().__init__(master, **kwargs)


class NavButton(ctk.CTkButton):
    def __init__(self, master, text: str, command: Callable[[], None], **kwargs):
        super().__init__(
            master,
            text="   " + text,
            command=command,
            anchor="w",
            height=44,
            corner_radius=R_NAV,
            border_spacing=0,
            fg_color="transparent",
            hover_color=COLORS["sidebar_hover"],
            text_color=COLORS["muted"],
            font=font(14),
            **kwargs,
        )
        self._active = False

    def set_active(self, active: bool) -> None:
        if active == self._active:
            return
        self._active = active
        self.configure(
            fg_color=COLORS["accent_soft"] if active else "transparent",
            text_color=COLORS["accent_text"] if active else COLORS["muted"],
            hover_color=COLORS["sidebar_hover"] if active else COLORS["card_hover"],
        )


class PlayButton(tk.Canvas):
    """Strict rectangular primary CTA rendered once per state into a cached image.

    No per-pixel glow/gradient loops: a flat white rectangle with black text,
    redrawn only when the state or label changes.
    """

    SIZE = 200

    def __init__(self, master, command: Callable[[], None], size: int = SIZE, **kwargs):
        self._width = size
        self._height = max(48, int(size * 0.30))
        super().__init__(
            master,
            width=self._width,
            height=self._height,
            bg=COLORS["card"],
            highlightthickness=0,
            bd=0,
            cursor="hand2",
            **kwargs,
        )
        self._command = command
        self._state = "normal"
        self._text = "ИГРАТЬ"
        self._images: dict[tuple[str, str], ImageTk.PhotoImage] = {}
        self._image_id = self.create_image(0, 0, anchor="nw")
        self.bind("<Button-1>", self._on_click)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self._render()

    def _colors(self) -> tuple[str, str, str]:
        if self._state == "game":
            return COLORS["success_soft"], COLORS["success"], COLORS["success_text"]
        if self._state in ("busy", "disabled"):
            return COLORS["card_hover"], COLORS["border"], COLORS["muted"]
        if self._state == "hover":
            return COLORS["primary_hover"], COLORS["primary_hover"], COLORS["primary_text"]
        return COLORS["primary"], COLORS["primary"], COLORS["primary_text"]

    @staticmethod
    def _rgb(hex_color: str) -> tuple[int, int, int]:
        value = hex_color.lstrip("#")
        return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]

    def _render(self) -> None:
        key = (self._state, self._text)
        image = self._images.get(key)
        if image is None:
            image = self._make_image(*self._colors())
            self._images[key] = image
        self.itemconfigure(self._image_id, image=image)

    def _make_image(self, background: str, border: str, text_color: str) -> ImageTk.PhotoImage:
        scale = 3
        w, h = self._width * scale, self._height * scale
        image = Image.new("RGB", (w, h), self._rgb(COLORS["card"]))
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle(
            (0, 0, w - 1, h - 1),
            radius=R_BUTTON * scale,
            fill=self._rgb(background),
            outline=self._rgb(border),
            width=max(1, scale),
        )
        font_path = Path(r"C:\Windows\Fonts\segoeuib.ttf")
        try:
            text_font = ImageFont.truetype(str(font_path), int(self._height * 0.34 * scale))
        except OSError:
            text_font = ImageFont.load_default()
        draw.text((w / 2, h / 2), self._text, font=text_font, fill=self._rgb(text_color), anchor="mm")
        image = image.resize((self._width, self._height), Image.LANCZOS)
        return ImageTk.PhotoImage(image)

    def set_state(self, state: str, text: str | None = None) -> None:
        if text is not None:
            self._text = text
        self._state = state
        self.configure(cursor="hand2" if state == "normal" else "arrow")
        self._render()

    def _on_click(self, _event=None) -> None:
        if self._state in ("normal", "hover"):
            self._command()

    def _on_enter(self, _event=None) -> None:
        if self._state == "normal":
            self._state = "hover"
            self._render()

    def _on_leave(self, _event=None) -> None:
        if self._state == "hover":
            self._state = "normal"
            self._render()


class Chip(ctk.CTkFrame):
    def __init__(
        self,
        master,
        text: str,
        fg_color: str = COLORS["card_alt"],
        text_color: str = COLORS["muted"],
        **kwargs,
    ):
        kwargs.setdefault("corner_radius", R_CHIP)
        kwargs.setdefault("border_width", 1)
        kwargs.setdefault("border_color", COLORS["border"])
        super().__init__(master, fg_color=fg_color, **kwargs)
        self.label = ctk.CTkLabel(
            self,
            text=text,
            font=font(10, "bold"),
            text_color=text_color,
            height=18,
        )
        self.label.grid(row=0, column=0, padx=10, pady=2)
        self.grid_propagate(True)

    def set_text(self, text: str, fg_color: str | None = None, text_color: str | None = None) -> None:
        self.label.configure(text=text)
        if fg_color:
            self.configure(fg_color=fg_color)
        if text_color:
            self.label.configure(text_color=text_color)


class Dot(ctk.CTkLabel):
    def __init__(self, master, color: str = COLORS["success"], size: int = 10, **kwargs):
        super().__init__(master, text="●", font=font(size, "bold"), text_color=color, width=12, **kwargs)

    def set_color(self, color: str) -> None:
        self.configure(text_color=color)


class VersionRow(ctk.CTkFrame):
    def __init__(
        self,
        master,
        entry: VersionEntry,
        installed: bool,
        selected: bool,
        on_choose: Callable[[VersionEntry], None],
        on_install: Callable[[VersionEntry], None],
        favorite: bool = False,
        on_favorite: Callable[[VersionEntry], None] | None = None,
        build_label: str = "",
    ):
        super().__init__(
            master,
            fg_color=COLORS["card_alt"] if selected else COLORS["card"],
            corner_radius=12,
            border_width=1,
            border_color=COLORS["focus"] if selected else COLORS["border"],
        )
        self.entry = entry
        self.installed = installed
        self.on_choose = on_choose
        self.on_install = on_install

        self.grid_columnconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=0)

        left = ctk.CTkFrame(self, fg_color="transparent")
        left.grid(row=0, column=0, sticky="w", padx=(16, 8), pady=11)
        title = f"{entry.id} {build_label}".strip() if build_label else entry.id
        ctk.CTkLabel(
            left,
            text=title,
            font=font(14, "bold"),
            text_color=COLORS["text"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            left,
            text=entry.date_label,
            font=font(10),
            text_color=COLORS["dim"],
            anchor="w",
        ).grid(row=1, column=0, sticky="w", pady=(2, 0))

        chips = ctk.CTkFrame(self, fg_color="transparent")
        chips.grid(row=0, column=1, sticky="e", padx=8)
        chip_column = 0
        if on_favorite is not None:
            ctk.CTkButton(
                chips,
                text="♥" if favorite else "♡",
                width=26,
                height=26,
                corner_radius=8,
                fg_color="transparent",
                hover_color=COLORS["card_hover"],
                text_color=COLORS["danger_text"] if favorite else COLORS["dim"],
                font=font(14),
                command=lambda: on_favorite(entry),
            ).grid(row=0, column=0, padx=(0, 6))
            chip_column = 1
        color, soft, text_color = type_colors(entry.type)
        Chip(chips, type_label(entry.type), fg_color=soft, text_color=text_color).grid(
            row=0, column=chip_column, padx=(0, 6)
        )
        if installed:
            Chip(chips, "Установлена", fg_color=COLORS["success_soft"], text_color=COLORS["success_text"]).grid(
                row=0, column=chip_column + 1
            )

        action_text = "Выбрана" if selected else ("Выбрать" if installed else "Установить")
        action_color = COLORS["success_soft"] if selected else (
            COLORS["card_hover"] if installed else COLORS["accent"]
        )
        action_hover = COLORS["success_soft"] if selected else (
            COLORS["card_alt"] if installed else COLORS["accent_hover"]
        )
        action_text_color = COLORS["success_text"] if selected else COLORS["text"]

        self.action = ctk.CTkButton(
            self,
            text=action_text,
            width=112,
            height=34,
            corner_radius=R_BUTTON,
            border_width=1,
            border_color=COLORS["border"],
            fg_color=action_color,
            hover_color=action_hover,
            text_color=action_text_color,
            font=font(12, "bold"),
            command=self._action,
            state="disabled" if selected else "normal",
        )
        if selected:
            self.action.configure(text_color_disabled=COLORS["success_text"])
        self.action.grid(row=0, column=2, padx=(0, 12), pady=12)

    def _action(self) -> None:
        if self.installed:
            self.on_choose(self.entry)
        else:
            self.on_install(self.entry)


class InstalledRow(ctk.CTkFrame):
    def __init__(
        self,
        master,
        profile: InstalledProfile,
        selected: bool,
        on_choose: Callable[[InstalledProfile], None],
        favorite: bool = False,
        on_favorite: Callable[[InstalledProfile], None] | None = None,
    ):
        super().__init__(
            master,
            fg_color=COLORS["card_alt"] if selected else COLORS["card"],
            corner_radius=12,
            border_width=1,
            border_color=COLORS["focus"] if selected else COLORS["border"],
        )
        self.grid_columnconfigure(0, weight=1)
        self.profile = profile

        left = ctk.CTkFrame(self, fg_color="transparent")
        left.grid(row=0, column=0, sticky="w", padx=(16, 8), pady=11)
        title = profile.label or profile.installed_id
        if profile.loader == "vanilla":
            title = f"{profile.mc_version or profile.installed_id} Vanilla"
        ctk.CTkLabel(
            left,
            text=title,
            font=font(14, "bold"),
            text_color=COLORS["text"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            left,
            text=profile.installed_id,
            font=font(10, family="Consolas"),
            text_color=COLORS["dim"],
            anchor="w",
        ).grid(row=1, column=0, sticky="w", pady=(2, 0))

        chips = ctk.CTkFrame(self, fg_color="transparent")
        chips.grid(row=0, column=1, sticky="e", padx=8)
        chip_column = 0
        if on_favorite is not None:
            ctk.CTkButton(
                chips,
                text="♥" if favorite else "♡",
                width=26,
                height=26,
                corner_radius=8,
                fg_color="transparent",
                hover_color=COLORS["card_hover"],
                text_color=COLORS["danger_text"] if favorite else COLORS["dim"],
                font=font(14),
                command=lambda: on_favorite(profile),
            ).grid(row=0, column=0, padx=(0, 6))
            chip_column = 1
        loader_name = loaders_label(profile.loader)
        Chip(chips, loader_name, fg_color=COLORS["accent_soft"], text_color=COLORS["accent_text"]).grid(
            row=0, column=chip_column, padx=(0, 6)
        )
        Chip(chips, "Установлена", fg_color=COLORS["success_soft"], text_color=COLORS["success_text"]).grid(
            row=0, column=chip_column + 1
        )

        self.action = ctk.CTkButton(
            self,
            text="Выбрана" if selected else "Выбрать",
            width=112,
            height=34,
            corner_radius=R_BUTTON,
            border_width=1,
            border_color=COLORS["border"],
            fg_color=COLORS["success_soft"] if selected else COLORS["card_hover"],
            hover_color=COLORS["success_soft"] if selected else COLORS["card_alt"],
            text_color=COLORS["success_text"] if selected else COLORS["text"],
            text_color_disabled=COLORS["success_text"],
            font=font(12, "bold"),
            state="disabled" if selected else "normal",
            command=lambda: on_choose(profile),
        )
        self.action.grid(row=0, column=2, padx=(0, 12), pady=12)


class EmptyState(ctk.CTkFrame):
    def __init__(
        self,
        master,
        glyph: str,
        title: str,
        text: str,
        button_text: str | None = None,
        command: Callable[[], None] | None = None,
    ):
        super().__init__(master, fg_color="transparent")
        ctk.CTkLabel(
            self,
            text=glyph,
            font=font(38),
            text_color=COLORS["muted"],
        ).pack(pady=(28, 6))
        ctk.CTkLabel(
            self,
            text=title,
            font=font(16, "bold"),
            text_color=COLORS["text"],
        ).pack()
        ctk.CTkLabel(
            self,
            text=text,
            font=font(12),
            text_color=COLORS["muted"],
            wraplength=460,
            justify="center",
        ).pack(pady=(6, 16), padx=20)
        if button_text and command:
            ctk.CTkButton(
                self,
                text=button_text,
                height=36,
                corner_radius=R_BUTTON,
                border_width=1,
                border_color=COLORS["border"],
                fg_color=COLORS["accent"],
                hover_color=COLORS["accent_hover"],
                text_color=COLORS["text"],
                font=font(12, "bold"),
                command=command,
            ).pack(pady=(0, 24))


def type_label(version_type: str) -> str:
    return {
        "release": "Релиз",
        "snapshot": "Снапшот",
        "old_beta": "Beta",
        "old_alpha": "Alpha",
    }.get(version_type, version_type)


def type_colors(version_type: str) -> tuple[str, str, str]:
    if version_type == "release":
        return COLORS["accent"], COLORS["accent_soft"], COLORS["accent_text"]
    if version_type == "snapshot":
        return COLORS["warning"], COLORS["warning_soft"], COLORS["warning_text"]
    return COLORS["blue"], COLORS["blue_soft"], COLORS["blue_text"]


def loaders_label(loader: str) -> str:
    return {
        "vanilla": "VANILLA",
        "fabric": "FABRIC",
        "forge": "FORGE",
        "quilt": "QUILT",
        "neoforge": "NEOFORGE",
    }.get(loader.lower(), loader.upper() or "CUSTOM")


def friendly_date(value: str) -> str:
    if not value:
        return ""
    try:
        dt = datetime.fromisoformat(value)
        return dt.strftime("%d.%m.%Y")
    except ValueError:
        return value[:10]
