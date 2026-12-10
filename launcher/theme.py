from __future__ import annotations

from pathlib import Path
from typing import Literal

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageFont

from .config import ASSETS_DIR


# macOS Sonoma / Sequoia Dark: soft graphite surfaces, platinum primary CTA.
COLORS = {
    "bg": "#141416",
    "sidebar": "#19191C",
    "sidebar_hover": "#232328",
    "card": "#1E1E22",
    "card_alt": "#25252A",
    "card_hover": "#3A3A42",
    "border": "#2C2C32",
    "border_soft": "#26262B",
    "divider": "#26262B",
    "focus": "#0A84FF",
    "text": "#F5F5F7",
    "muted": "#98989F",
    "dim": "#6E6E76",
    # Secondary graphite buttons.
    "accent": "#28282E",
    "accent_hover": "#32323A",
    "accent_pressed": "#3A3A42",
    "accent_soft": "#25252A",
    "accent_text": "#F5F5F7",
    # Primary platinum buttons (ИГРАТЬ / Создать сервер / Применить скин).
    "primary": "#ECECEF",
    "primary_hover": "#FFFFFF",
    "primary_text": "#141416",
    "blue": "#0A84FF",
    "blue_soft": "#10243E",
    "blue_text": "#6FB6FF",
    "success": "#30D158",
    "success_soft": "#0F2A18",
    "success_text": "#6FE094",
    "warning": "#FFD60A",
    "warning_soft": "#2E2810",
    "warning_text": "#FFE066",
    "danger": "#FF453A",
    "danger_soft": "#2E1414",
    "danger_text": "#FF8A80",
    "white": "#FFFFFF",
}

# Soft macOS geometry.
R_CARD = 14
R_PANEL = 12
R_BUTTON = 10
R_INPUT = 8
R_NAV = 8
R_CHIP = 999

FONT_BODY = "Segoe UI"
FONT_DISPLAY = "Segoe UI Semibold"
FONT_MONO = "Consolas"

_IMAGE_CACHE: dict[tuple, ctk.CTkImage] = {}


def apply_theme() -> None:
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("dark-blue")


def font(size: int = 13, weight: Literal["normal", "bold"] = "normal", family: str = FONT_BODY) -> ctk.CTkFont:
    return ctk.CTkFont(family=family, size=size, weight=weight)


def _font_file(bold: bool = True) -> str | None:
    paths = [
        Path(r"C:\Windows\Fonts\seguisb.ttf" if not bold else r"C:\Windows\Fonts\segoeuib.ttf"),
        Path(r"C:\Windows\Fonts\segoeui.ttf"),
    ]
    for path in paths:
        if path.is_file():
            return str(path)
    return None


def _rgb(hex_color: str) -> tuple[int, int, int]:
    value = hex_color.lstrip("#")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def _squircle_mask(size: int, radius: int) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius=radius, fill=255)
    return mask


def _draw_letter(draw: ImageDraw.ImageDraw, size: int, letter: str, fill: tuple[int, int, int, int]) -> None:
    font_path = _font_file()
    try:
        f = ImageFont.truetype(font_path, int(size * 0.52)) if font_path else ImageFont.load_default()
    except OSError:
        f = ImageFont.load_default()
    box = draw.textbbox((0, 0), letter, font=f)
    tw, th = box[2] - box[0], box[3] - box[1]
    draw.text(((size - tw) / 2 - box[0], (size - th) / 2 - box[1]), letter, font=f, fill=fill)


def make_logo(size: int = 54) -> ctk.CTkImage:
    """macOS-style dark squircle with a soft gradient and a white N."""
    key = ("logo", size)
    if key in _IMAGE_CACHE:
        return _IMAGE_CACHE[key]

    scale = 4
    s = size * scale
    radius = int(s * 0.22)
    top, bottom = _rgb("#1C1C1E"), _rgb("#121214")
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    px = img.load()
    for y in range(s):
        t = y / max(1, s - 1)
        color = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
        for x in range(s):
            px[x, y] = (*color, 255)
    img.putalpha(_squircle_mask(s, radius))

    draw = ImageDraw.Draw(img)
    border = max(1, int(s * 0.012))
    draw.rounded_rectangle(
        (border // 2, border // 2, s - 1 - border // 2, s - 1 - border // 2),
        radius=radius,
        outline=(255, 255, 255, 46),
        width=border,
    )
    _draw_letter(draw, s, "N", (255, 255, 255, 255))

    img = img.resize((size, size), Image.LANCZOS)
    ctk_image = ctk.CTkImage(light_image=img, dark_image=img, size=(size, size))
    _IMAGE_CACHE[key] = ctk_image
    return ctk_image


def make_avatar(name: str, size: int = 40) -> ctk.CTkImage:
    letter = (name or "?")[0].upper()
    key = ("avatar", name.lower(), size)
    if key in _IMAGE_CACHE:
        return _IMAGE_CACHE[key]

    scale = 4
    s = size * scale
    radius = int(s * 0.22)
    img = Image.new("RGBA", (s, s), (*_rgb(COLORS["card_alt"]), 255))
    img.putalpha(_squircle_mask(s, radius))
    draw = ImageDraw.Draw(img)
    border = max(1, int(s * 0.02))
    draw.rounded_rectangle(
        (border // 2, border // 2, s - 1 - border // 2, s - 1 - border // 2),
        radius=radius,
        outline=(*_rgb(COLORS["border"]), 255),
        width=border,
    )
    _draw_letter(draw, s, letter, (*_rgb(COLORS["text"]), 255))

    img = img.resize((size, size), Image.LANCZOS)
    ctk_image = ctk.CTkImage(light_image=img, dark_image=img, size=(size, size))
    _IMAGE_CACHE[key] = ctk_image
    return ctk_image


def set_window_icon(window: ctk.CTk | ctk.CTkToplevel) -> None:
    icon = ASSETS_DIR / "icon.ico"
    try:
        if icon.is_file():
            window.iconbitmap(str(icon))
    except Exception:
        pass
