from __future__ import annotations

from typing import Any


def bind_mousewheel(scroll_frame: Any, pixels_per_notch: int = 10) -> None:
    """Make the mouse wheel work over every child of a CTkScrollableFrame.

    CustomTkinter's own ``bind_all`` handler is unreliable when the pointer is
    above labels, cards or chips.  Binding each child directly (and returning
    ``"break"``) gives predictable scrolling in the whole list area.
    """

    canvas = getattr(scroll_frame, "_parent_canvas", None)
    if canvas is None:
        return

    def _on_wheel(event):  # type: ignore[no-untyped-def]
        delta = int(getattr(event, "delta", 0) or 0)
        if delta == 0:
            return "break"
        # Windows reports 120 per notch; high-resolution touchpads use smaller
        # values.  Three canvas units per notch is smooth but still responsive.
        notches = max(1, abs(delta) // 120)
        step = max(1, pixels_per_notch // 3)
        amount = notches * step
        canvas.yview_scroll(-amount if delta > 0 else amount, "units")
        return "break"

    def _walk(widget: Any) -> None:
        if getattr(widget, "_nova_wheel_bound", False):
            return
        try:
            widget.bind("<MouseWheel>", _on_wheel, add="+")
            widget._nova_wheel_bound = True
        except Exception:
            pass
        try:
            children = widget.winfo_children()
        except Exception:
            return
        for child in children:
            _walk(child)

    try:
        # The scrollable frame itself is the inner content frame.  Its
        # children are cards, labels and buttons.  The internal canvas keeps
        # CustomTkinter's native handling for empty space.
        for child in scroll_frame.winfo_children():
            _walk(child)
    except Exception:
        pass
