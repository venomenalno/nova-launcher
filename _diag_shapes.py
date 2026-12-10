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

print("before", DrawEngine.preferred_drawing_method)
DrawEngine.preferred_drawing_method = "circle_shapes"

from launcher.app import NovaLauncher

app = NovaLauncher()
print("after", DrawEngine.preferred_drawing_method)
print("button radius", app.home.play_button.cget("corner_radius"))
print("button wanted", app.home.play_button._desired_width, app.home.play_button._desired_height)
print("button current", app.home.play_button._current_width, app.home.play_button._current_height)
print("ring radius", app.home.play_button.master.cget("corner_radius"))
print("ring current", app.home.play_button.master._current_width, app.home.play_button.master._current_height)
app.update()
print("after update")
print("button radius", app.home.play_button.cget("corner_radius"))
print("button current", app.home.play_button._current_width, app.home.play_button._current_height)
print("button canvas items:")
for item in app.home.play_button._canvas.find_all():
    print(" ", app.home.play_button._canvas.type(item), app.home.play_button._canvas.gettags(item), app.home.play_button._canvas.coords(item)[:8])
print("ring canvas items:")
for item in app.home.play_button.master._canvas.find_all():
    print(" ", app.home.play_button.master._canvas.type(item), app.home.play_button.master._canvas.gettags(item), app.home.play_button.master._canvas.coords(item)[:8])
app.destroy()
