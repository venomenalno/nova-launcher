from __future__ import annotations

import ctypes
import os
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

app = NovaLauncher()
app.update()
print("geometry:", app.geometry())
print("winfo_geometry:", app.winfo_geometry())
print("size:", app.winfo_width(), app.winfo_height())
print("root:", app.winfo_rootx(), app.winfo_rooty())
print("screen:", app.winfo_screenwidth(), app.winfo_screenheight())
print("scaling:", app._get_window_scaling() if hasattr(app, "_get_window_scaling") else "n/a")
print("page:", app._current_page)
print("state:", app.state())


def shot(name, window=app):
    window.update_idletasks()
    x, y = window.winfo_rootx(), window.winfo_rooty()
    w, h = window.winfo_width(), window.winfo_height()
    ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True).save(SHOTS / f"{name}.png")
    print("shot", name, w, h, x, y)


app.show_page("versions")
app.update_idletasks()
app.update()
print("after versions page:", app._current_page, "mapped:", app.versions_page.winfo_ismapped())
print("version rows:", len(app.versions_page.rows_frame.winfo_children()))
shot("10_versions_debug")

app.show_page("settings")
app.update_idletasks()
app.update()
print("after settings page:", app._current_page, "scroll yview:", app.settings_page.scroll._parent_canvas.yview())
shot("11_settings_debug")

app.destroy()
