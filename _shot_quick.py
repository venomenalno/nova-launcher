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
app.after(2200, lambda: grab("40_home_fixed"))
app.after(2600, lambda: app.show_page("versions"))
app.after(5000, lambda: grab("41_versions_fixed"))
app.after(5400, app.destroy)
app.mainloop()
