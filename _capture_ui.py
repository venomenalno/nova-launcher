from __future__ import annotations

import ctypes
import sys
from pathlib import Path

SHOTS = Path(__file__).resolve().parent / "shots"
SHOTS.mkdir(exist_ok=True)

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

sys.path.insert(0, str(Path(__file__).resolve().parent))
from launcher.config import prepare_runtime, setup_logging

prepare_runtime()
setup_logging()

from PIL import ImageGrab

from launcher.app import NovaLauncher


def grab_window(window, name: str) -> None:
    try:
        window.update_idletasks()
        x = window.winfo_rootx()
        y = window.winfo_rooty()
        w = window.winfo_width()
        h = window.winfo_height()
        image = ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True)
        image.save(SHOTS / f"{name}.png")
        print(f"saved {name}: {w}x{h} at {x},{y}")
    except Exception as exc:
        print(f"failed {name}: {exc!r}")


app = NovaLauncher()
app.attributes("-topmost", True)


def home() -> None:
    app.show_page("home")
    app.lift()
    app.focus_force()


def versions() -> None:
    app.show_page("versions")
    app.versions_page.scroll._parent_canvas.yview_moveto(0.0)
    app.lift()


def settings_top() -> None:
    app.show_page("settings")
    app.settings_page.scroll._parent_canvas.yview_moveto(0.0)
    app.lift()


def settings_bottom() -> None:
    app.show_page("settings")
    app.settings_page.scroll._parent_canvas.yview_moveto(1.0)
    app.lift()


def open_loader() -> None:
    app.show_page("home")
    app.open_loader_dialog()
    dialog = app._loader_dialog
    if dialog:
        dialog.attributes("-topmost", True)
        dialog.lift()


def close_loader_open_error() -> None:
    try:
        if app._loader_dialog and app._loader_dialog.winfo_exists():
            app._loader_dialog._close()
    except Exception:
        pass
    app._show_error(
        "Не удалось запустить Minecraft",
        "Не хватило памяти для запуска игры. Уменьшите объём RAM в настройках и попробуйте снова.",
        "Traceback (most recent call last):\n"
        "  File \"launcher/service.py\", line 615, in build_command\n"
        "    command = mll.command.get_minecraft_command(...)\n"
        "MemoryError: Java heap space\n"
        "\nПроверьте настройки памяти и папку игры.",
    )
    if app._error_dialog:
        app._error_dialog.attributes("-topmost", True)
        app._error_dialog.lift()


app.after(1000, home)
app.after(1500, lambda: grab_window(app, "01_home"))
app.after(1900, versions)
app.after(2400, lambda: grab_window(app, "02_versions"))
app.after(2800, settings_top)
app.after(3300, lambda: grab_window(app, "03_settings_top"))
app.after(3700, settings_bottom)
app.after(4200, lambda: grab_window(app, "04_settings_bottom"))
app.after(4600, open_loader)
app.after(11000, lambda: grab_window(app._loader_dialog, "05_loader"))
app.after(11500, close_loader_open_error)
app.after(12100, lambda: grab_window(app._error_dialog, "06_error"))
app.after(12600, app.destroy)
app.mainloop()
