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
from PIL import ImageGrab
from launcher.app import NovaLauncher


def grab(name):
    app.update_idletasks()
    x, y = app.winfo_rootx(), app.winfo_rooty()
    w, h = app.winfo_width(), app.winfo_height()
    ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True).save(Path(__file__).parent / "shots" / f"{name}.png")
    print("saved", name)


app = NovaLauncher()
app.attributes("-topmost", True)
app.show_page("settings")
app.update_idletasks()
print("scroll", app.settings_page.scroll._parent_canvas.yview())
app.after(2000, lambda: grab("50_settings_top"))
app.after(2400, lambda: (app.settings_page.scroll._parent_canvas.yview_moveto(1.0), app.update_idletasks()))
app.after(3200, lambda: grab("51_settings_bottom"))
app.after(3600, app.destroy)
app.mainloop()
