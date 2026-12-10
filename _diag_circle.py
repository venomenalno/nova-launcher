from __future__ import annotations

import ctypes
import sys
from pathlib import Path

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass
sys.path.insert(0, str(Path(__file__).resolve().parent))
from launcher.config import prepare_runtime, setup_logging

prepare_runtime()
setup_logging()

from customtkinter.windows.widgets.core_rendering import DrawEngine

DrawEngine.preferred_drawing_method = "circle_shapes"

from PIL import ImageGrab

from launcher.app import NovaLauncher


def grab(window, name):
    window.update_idletasks()
    x, y = window.winfo_rootx(), window.winfo_rooty()
    w, h = window.winfo_width(), window.winfo_height()
    ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True).save(Path(__file__).parent / "shots" / f"{name}.png")
    print("saved", name)


app = NovaLauncher()
app.attributes("-topmost", True)
app.after(2000, lambda: grab(app, "30_home_circle"))
app.after(2400, lambda: app.show_page("versions"))
app.after(3400, lambda: grab(app, "31_versions_circle"))
app.after(3800, app.destroy)
app.mainloop()
