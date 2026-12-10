from __future__ import annotations

import ctypes
import sys
from pathlib import Path

SHOTS = Path(__file__).resolve().parent / "shots"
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


def grab(name):
    app.update_idletasks()
    x, y = app.winfo_rootx(), app.winfo_rooty()
    w, h = app.winfo_width(), app.winfo_height()
    ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True).save(SHOTS / f"{name}.png")
    print("saved", name)


app = NovaLauncher()
app.attributes("-topmost", True)
app.show_page("versions")
app.after(3000, lambda: grab("20_versions_3s"))
app.after(3500, lambda: (app.versions_page._render(), app.update()))
app.after(5000, lambda: grab("21_versions_rerender"))
app.after(5500, lambda: (app.versions_page.scroll._parent_canvas.yview_moveto(0.4), app.update()))
app.after(6500, lambda: grab("22_versions_scrolled"))
app.after(7000, app.destroy)
app.mainloop()
print("rows:", len(app.versions_page.rows_frame.winfo_children()) if app.winfo_exists() else "destroyed")
