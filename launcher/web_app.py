"""pywebview application shell for NOVA Launcher."""

from __future__ import annotations

import logging
import socket
import sys
import threading

from .config import APP_NAME, APP_VERSION, resource_path
from .web_bridge import NovaBridge

logger = logging.getLogger("nova.web")

WINDOW_WIDTH = 1280
WINDOW_HEIGHT = 820


def _index_path() -> str:
    return str(resource_path("web/index.html"))


def _icon_path() -> str:
    icon = resource_path("assets/icon.ico")
    return str(icon) if icon.is_file() else ""


def _free_local_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _disable_asset_caching() -> None:
    """Force WebView2 to revalidate UI files on every launch.

    pywebview's static_file() returns an HTTPResponse that drops the route's
    Cache-Control header, so the browser heuristically caches index.html/app.js
    and can show the previous interface after an update.
    """
    try:
        import bottle
    except Exception:
        return
    original = getattr(bottle, "static_file", None)
    if original is None or getattr(original, "_nova_no_store", False):
        return

    def static_file(*args, **kwargs):
        response = original(*args, **kwargs)
        try:
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        except Exception:
            logger.debug("Не удалось отключить кэш статики", exc_info=True)
        return response

    static_file._nova_no_store = True
    bottle.static_file = static_file


def _inject_extension(window) -> None:
    """Inject web/nova_ext.js (disclaimer, Modrinth watchdog) after page load."""
    try:
        script = resource_path("web/nova_ext.js")
        if script.is_file():
            window.evaluate_js(script.read_text(encoding="utf-8"))
    except Exception:
        logger.debug("Не удалось внедрить nova_ext.js", exc_info=True)


def run() -> int:
    import webview

    _disable_asset_caching()
    bridge = NovaBridge()

    window = webview.create_window(
        f"{APP_NAME} — Minecraft",
        url=_index_path(),
        js_api=bridge,
        width=WINDOW_WIDTH,
        height=WINDOW_HEIGHT,
        min_size=(1120, 720),
        background_color="#0A0E16",
        text_select=False,
        confirm_close=False,
    )
    bridge.attach(window)

    def on_closing() -> bool:
        if bridge._busy:
            try:
                return bool(
                    window.create_confirmation_dialog(
                        "Идёт загрузка",
                        "Установка или запуск ещё не завершены. Если выйти сейчас, загрузка прервётся.\n\nВыйти?",
                    )
                )
            except Exception:
                logger.debug("Не удалось показать подтверждение закрытия", exc_info=True)
        return True

    def on_closed() -> None:
        bridge.shutdown()

    def on_loaded() -> None:
        _inject_extension(window)

    try:
        window.events.closing += on_closing
        window.events.closed += on_closed
        window.events.loaded += on_loaded
    except Exception:
        logger.debug("Не удалось подписаться на события окна", exc_info=True)

    try:
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    except Exception:
        pass

    if "--smoke-test" in sys.argv:
        def _close() -> None:
            try:
                window.destroy()
            except Exception:
                logger.debug("Не удалось закрыть окно smoke-теста", exc_info=True)

        timer = threading.Timer(6.0, _close)
        timer.daemon = True
        timer.start()

    logger.info("Запуск WebView: %s, версия %s", _index_path(), APP_VERSION)
    # A fresh port changes the origin on every launch, so WebView2 can never
    # serve UI files from a previous version's heuristic cache.
    webview.start(
        debug="--debug" in sys.argv,
        private_mode=False,
        http_port=_free_local_port(),
        icon=_icon_path() or None,
    )
    bridge.shutdown()
    return 0
