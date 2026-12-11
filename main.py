from __future__ import annotations

# ---------------------------------------------------------------------------
# MUST stay at the very top: safe pythonnet / .NET initialisation for folders
# with non-ASCII names.  Nothing that imports `webview` or `clr` may run before.
# ---------------------------------------------------------------------------
import sys

import nova_bootstrap

if not nova_bootstrap.init_runtime():
    sys.exit(1)
# ---------------------------------------------------------------------------

import ctypes
import logging
import os

from launcher.config import (
    APP_NAME,
    APP_VERSION,
    acquire_single_instance,
    message_box,
    prepare_runtime,
    setup_logging,
)

_MUTEX_HANDLE = None


def run_tk() -> int:
    """Legacy customtkinter UI, kept as a fallback (``--tk``)."""
    from launcher.app import NovaLauncher

    app = NovaLauncher()
    if "--smoke-test" in sys.argv:
        app.after(5000, app.destroy)
    app.mainloop()
    return 0


def run_web() -> int:
    from launcher.web_app import run

    return run()


def main() -> int:
    global _MUTEX_HANDLE

    # Must happen before importing minecraft-launcher-lib: all temporary files
    # (including Fabric/Forge installers) go to ...\temp, not C:\Users\...\Temp.
    prepare_runtime()
    setup_logging(debug="--debug" in sys.argv)
    logger = logging.getLogger("nova.main")
    logger.info("Запуск %s %s, Python %s", APP_NAME, APP_VERSION, sys.version.split()[0])

    if os.name == "nt":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("NOVA.Launcher.1")
        except Exception:
            pass

    _MUTEX_HANDLE = acquire_single_instance()
    if _MUTEX_HANDLE is None:
        message_box("NOVA Launcher уже запущен.\nЗакройте вторую копию и попробуйте снова.")
        return 0

    # First run without config.json -> clean config with a brand-new friend code.
    try:
        from launcher.first_run import ensure_config

        ensure_config()
    except Exception:
        logger.exception("Не удалось подготовить config.json")

    # Network patch (Modrinth UA/timeout), extended skin catalog and the
    # CustomSkinLoader launch hook.  Must run before launcher.web_bridge import.
    try:
        from launcher.hooks import install_all

        install_all()
    except Exception:
        logger.exception("Не удалось установить расширения лаунчера")

    try:
        if "--tk" in sys.argv:
            return run_tk()
        return run_web()
    except Exception as exc:
        logger.exception("Критическая ошибка")
        if getattr(sys, "frozen", False):
            fallback = "Резервный интерфейс: запустите «NOVA Launcher.exe» --tk"
        else:
            fallback = "Резервный интерфейс: python main.py --tk"
        message_box(
            "Лаунчер не смог запуститься.\n\n"
            f"{type(exc).__name__}: {exc}"
            f"{nova_bootstrap.describe_runtime_error(exc)}\n\n"
            f"Подробности: launcher.log рядом с программой.\n{fallback}",
            error=True,
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
