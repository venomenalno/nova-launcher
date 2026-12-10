from __future__ import annotations

import queue
import threading
from typing import Callable

import customtkinter as ctk

from .service import LauncherService, friendly_error
from .theme import COLORS, font, set_window_icon
from .widgets import Card


class LoaderDialog(ctk.CTkToplevel):
    def __init__(
        self,
        parent,
        service: LauncherService,
        releases: list[str],
        base_version: str,
        current_loader: str,
        on_install: Callable[[str, str, str | None], None],
    ):
        super().__init__(parent, fg_color=COLORS["bg"])
        self.service = service
        self.on_install = on_install
        self._queue: queue.Queue = queue.Queue()
        self._request_id = 0
        self._closed = False
        self._can_install = False
        self._versions: list[str] = []

        self.title("Мод-лоадеры")
        self.geometry("570x570")
        self.resizable(False, False)
        self.transient(parent)
        set_window_icon(self)
        self.protocol("WM_DELETE_WINDOW", self._close)

        values = list(dict.fromkeys(releases))
        if base_version and base_version not in values:
            values.insert(0, base_version)
        if not values:
            values = [base_version or "1.21.4"]

        ctk.CTkLabel(
            self,
            text="Установить мод-лоадер",
            font=font(24, "bold"),
            text_color=COLORS["text"],
            anchor="w",
        ).pack(fill="x", padx=26, pady=(24, 2))
        ctk.CTkLabel(
            self,
            text="Fabric или Forge будет установлен поверх выбранной версии Minecraft.",
            font=font(11),
            text_color=COLORS["muted"],
            anchor="w",
        ).pack(fill="x", padx=26, pady=(0, 16))

        card = Card(self, corner_radius=14)
        card.pack(fill="both", expand=True, padx=26, pady=(0, 14))
        card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            card,
            text="Базовая версия Minecraft",
            font=font(10, "bold"),
            text_color=COLORS["muted"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=18, pady=(16, 4))
        self.base_var = ctk.StringVar(value=base_version if base_version in values else values[0])
        self.base_combo = ctk.CTkComboBox(
            card,
            variable=self.base_var,
            values=values,
            height=38,
            corner_radius=10,
            fg_color=COLORS["card_alt"],
            border_color=COLORS["border"],
            button_color=COLORS["border"],
            button_hover_color=COLORS["focus"],
            dropdown_fg_color=COLORS["card_alt"],
            dropdown_hover_color=COLORS["card_hover"],
            dropdown_text_color=COLORS["text"],
            text_color=COLORS["text"],
            font=font(12),
            dropdown_font=font(11),
            command=lambda _value: self._reload(),
        )
        self.base_combo.grid(row=1, column=0, sticky="ew", padx=18)

        ctk.CTkLabel(
            card,
            text="Мод-лоадер",
            font=font(10, "bold"),
            text_color=COLORS["muted"],
            anchor="w",
        ).grid(row=2, column=0, sticky="w", padx=18, pady=(16, 4))
        initial_loader = current_loader.title() if current_loader.lower() in ("fabric", "forge") else "Fabric"
        self.loader_seg = ctk.CTkSegmentedButton(
            card,
            values=["Fabric", "Forge"],
            height=38,
            corner_radius=10,
            font=font(11, "bold"),
            fg_color=COLORS["card_alt"],
            selected_color=COLORS["card_hover"],
            selected_hover_color=COLORS["card_hover"],
            unselected_color=COLORS["card_alt"],
            unselected_hover_color=COLORS["card_hover"],
            text_color=COLORS["text"],
            command=lambda _value: self._reload(),
        )
        self.loader_seg.grid(row=3, column=0, sticky="ew", padx=18)
        self.loader_seg.set(initial_loader)

        ctk.CTkLabel(
            card,
            text="Версия лоадера",
            font=font(10, "bold"),
            text_color=COLORS["muted"],
            anchor="w",
        ).grid(row=4, column=0, sticky="w", padx=18, pady=(16, 4))
        self.version_var = ctk.StringVar(value="Последняя (авто)")
        self.version_combo = ctk.CTkComboBox(
            card,
            variable=self.version_var,
            values=["Последняя (авто)"],
            height=38,
            corner_radius=10,
            fg_color=COLORS["card_alt"],
            border_color=COLORS["border"],
            button_color=COLORS["border"],
            button_hover_color=COLORS["focus"],
            dropdown_fg_color=COLORS["card_alt"],
            dropdown_hover_color=COLORS["card_hover"],
            dropdown_text_color=COLORS["text"],
            text_color=COLORS["text"],
            font=font(12),
            dropdown_font=font(11),
        )
        self.version_combo.grid(row=5, column=0, sticky="ew", padx=18)

        status_row = ctk.CTkFrame(card, fg_color="transparent")
        status_row.grid(row=6, column=0, sticky="ew", padx=18, pady=(14, 0))
        status_row.grid_columnconfigure(0, weight=1)
        self.status = ctk.CTkLabel(
            status_row,
            text="Загрузка версий…",
            font=font(10),
            text_color=COLORS["muted"],
            anchor="w",
        )
        self.status.grid(row=0, column=0, sticky="w")
        self.retry_button = ctk.CTkButton(
            status_row,
            text="Повторить",
            width=84,
            height=26,
            corner_radius=10,
            fg_color=COLORS["card_alt"],
            hover_color=COLORS["card_hover"],
            text_color=COLORS["text"],
            font=font(9, "bold"),
            command=self._reload,
        )
        self.retry_button.grid(row=0, column=1, sticky="e")
        self.retry_button.grid_remove()

        self.progress = ctk.CTkProgressBar(
            card,
            height=4,
            corner_radius=2,
            mode="indeterminate",
            fg_color=COLORS["border_soft"],
            progress_color=COLORS["muted"],
        )
        self.progress.grid(row=7, column=0, sticky="ew", padx=18, pady=(8, 0))
        self.progress.start()

        ctk.CTkLabel(
            card,
            text="Для Forge установщик запускает Java — это может занять несколько минут.",
            font=font(9),
            text_color=COLORS["dim"],
            anchor="w",
            justify="left",
            wraplength=470,
        ).grid(row=8, column=0, sticky="w", padx=18, pady=(10, 16))

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(fill="x", padx=26, pady=(0, 22))
        footer.grid_columnconfigure(0, weight=1)
        ctk.CTkButton(
            footer,
            text="Отмена",
            height=40,
            corner_radius=10,
            fg_color=COLORS["card_alt"],
            hover_color=COLORS["card_hover"],
            border_width=1,
            border_color=COLORS["border"],
            text_color=COLORS["text"],
            font=font(11, "bold"),
            command=self._close,
        ).grid(row=0, column=0, sticky="w")
        self.install_button = ctk.CTkButton(
            footer,
            text="Установить",
            height=40,
            width=160,
            corner_radius=10,
            border_width=1,
            border_color=COLORS["border"],
            fg_color=COLORS["accent"],
            hover_color=COLORS["accent_hover"],
            text_color=COLORS["text"],
            text_color_disabled=COLORS["muted"],
            font=font(11, "bold"),
            state="disabled",
            command=self._install,
        )
        self.install_button.grid(row=0, column=1, sticky="e")

        self.after(80, self._activate)
        self.after(100, self._poll)
        self.after(120, self._center)
        self._reload()

    # ------------------------------------------------------------------ window

    def _activate(self) -> None:
        if self._closed:
            return
        try:
            self.grab_set()
            self.focus_force()
        except Exception:
            pass

    def _center(self) -> None:
        self.update_idletasks()
        parent = self.master
        px, py = parent.winfo_rootx(), parent.winfo_rooty()
        pw, ph = parent.winfo_width(), parent.winfo_height()
        w, h = self.winfo_width(), self.winfo_height()
        self.geometry(f"+{px + (pw - w) // 2}+{py + (ph - h) // 2}")

    def _close(self) -> None:
        self._closed = True
        try:
            self.grab_release()
        except Exception:
            pass
        self.destroy()

    # ------------------------------------------------------------------- data

    def _reload(self) -> None:
        if self._closed:
            return
        base = self.base_var.get().strip()
        loader = self.loader_seg.get().strip().lower()
        self._request_id += 1
        request_id = self._request_id
        self._can_install = False
        self.install_button.configure(state="disabled")
        self.retry_button.grid_remove()
        self.version_combo.configure(values=["Последняя (авто)"], state="disabled")
        self.version_var.set("Последняя (авто)")
        self.status.configure(text="Загрузка версий…", text_color=COLORS["muted"])
        self.progress.grid()
        self.progress.start()

        def worker() -> None:
            try:
                versions = self.service.available_loader_versions(loader, base)
                self._queue.put(("ok", request_id, versions))
            except Exception as exc:
                self._queue.put(("error", request_id, exc))

        threading.Thread(target=worker, name="loader-versions", daemon=True).start()

    def _poll(self) -> None:
        if self._closed:
            return
        try:
            while True:
                kind, request_id, payload = self._queue.get_nowait()
                if request_id != self._request_id:
                    continue
                self.progress.stop()
                self.progress.grid_remove()
                if kind == "ok":
                    self._versions = list(payload)
                    if self._versions:
                        values = ["Последняя (авто)"] + self._versions[:40]
                        self.version_combo.configure(values=values, state="normal")
                        self.version_var.set("Последняя (авто)")
                        self.status.configure(
                            text=f"Доступно версий: {len(self._versions)}",
                            text_color=COLORS["success_text"],
                        )
                        self._can_install = True
                        self.install_button.configure(state="normal")
                    else:
                        self.status.configure(
                            text="Для этой версии нет сборок лоадера.",
                            text_color=COLORS["warning_text"],
                        )
                        self.retry_button.grid()
                else:
                    self.status.configure(
                        text=friendly_error(payload),
                        text_color=COLORS["danger_text"],
                    )
                    self.retry_button.grid()
        except queue.Empty:
            pass
        except Exception:
            self.status.configure(text="Ошибка при получении версий.", text_color=COLORS["danger_text"])
        if self.winfo_exists():
            self.after(100, self._poll)

    def _install(self) -> None:
        if not self._can_install:
            return
        base = self.base_var.get().strip()
        loader = self.loader_seg.get().strip().lower()
        choice = self.version_var.get().strip()
        loader_version = None if choice.startswith("Последняя") else choice
        callback = self.on_install
        self._close()
        callback(loader, base, loader_version)


class ErrorDialog(ctk.CTkToplevel):
    def __init__(self, parent, title: str, message: str, details: str = ""):
        super().__init__(parent, fg_color=COLORS["bg"])
        self.title(title)
        self.geometry("620x460" if details else "560x250")
        self.resizable(False, False)
        self.transient(parent)
        set_window_icon(self)

        ctk.CTkLabel(
            self,
            text="!",
            width=44,
            height=44,
            corner_radius=10,
            fg_color=COLORS["danger_soft"],
            text_color=COLORS["danger_text"],
            font=font(24, "bold"),
        ).pack(pady=(24, 10))
        ctk.CTkLabel(
            self,
            text=title,
            font=font(19, "bold"),
            text_color=COLORS["text"],
        ).pack(padx=26)
        ctk.CTkLabel(
            self,
            text=message,
            font=font(11),
            text_color=COLORS["muted"],
            wraplength=540,
            justify="center",
        ).pack(padx=26, pady=(8, 14))

        if details:
            box = ctk.CTkTextbox(
                self,
                fg_color=COLORS["card"],
                border_color=COLORS["border"],
                border_width=1,
                corner_radius=10,
                font=font(9, family="Consolas"),
                text_color=COLORS["muted"],
                height=190,
            )
            box.pack(fill="both", expand=True, padx=26, pady=(0, 12))
            box.insert("1.0", details)
            box.configure(state="disabled")

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(fill="x", padx=26, pady=(0, 22))
        footer.grid_columnconfigure(0, weight=1)
        if details:
            ctk.CTkButton(
                footer,
                text="Копировать детали",
                height=38,
                corner_radius=10,
                fg_color=COLORS["card_alt"],
                hover_color=COLORS["card_hover"],
                border_width=1,
                border_color=COLORS["border"],
                text_color=COLORS["text"],
                font=font(10, "bold"),
                command=lambda: self._copy(details),
            ).grid(row=0, column=0, sticky="w")
        ctk.CTkButton(
            footer,
            text="Закрыть",
            width=120,
            height=38,
            corner_radius=10,
            fg_color=COLORS["accent"],
            hover_color=COLORS["accent_hover"],
            text_color=COLORS["text"],
            font=font(10, "bold"),
            command=self.destroy,
        ).grid(row=0, column=1, sticky="e")

        self.after(80, self._activate)
        self.after(120, self._center)

    def _activate(self) -> None:
        try:
            self.grab_set()
            self.focus_force()
        except Exception:
            pass

    def _center(self) -> None:
        try:
            self.update_idletasks()
            parent = self.master
            px, py = parent.winfo_rootx(), parent.winfo_rooty()
            pw, ph = parent.winfo_width(), parent.winfo_height()
            w, h = self.winfo_width(), self.winfo_height()
            self.geometry(f"+{px + (pw - w) // 2}+{py + (ph - h) // 2}")
        except Exception:
            pass

    def _copy(self, details: str) -> None:
        self.clipboard_clear()
        self.clipboard_append(details)
