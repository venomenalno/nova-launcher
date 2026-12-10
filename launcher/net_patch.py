"""Network hardening for Modrinth.

Every ``requests`` call to *.modrinth.com (search, versions, downloads) gets:
* ``User-Agent: NOVA-Launcher/1.0`` (Modrinth rejects anonymous clients),
* a default timeout of 15 s (so the UI never hangs on "Ищу..."),
* one automatic retry for transient connection errors on GET requests,
* a readable error in the log.

It works as a ``requests.Session.request`` wrapper, so it also covers the
existing code in launcher/web_bridge.py without touching it.
"""

from __future__ import annotations

import logging
import time
from urllib.parse import urlparse

logger = logging.getLogger("nova.net")

MODRINTH_USER_AGENT = "NOVA-Launcher/1.0"
MODRINTH_TIMEOUT = 15


def _is_modrinth(url: object) -> bool:
    try:
        host = (urlparse(str(url)).hostname or "").lower()
    except ValueError:
        return False
    return host == "modrinth.com" or host.endswith(".modrinth.com")


def install() -> None:
    import requests

    original = requests.Session.request
    if getattr(original, "_nova_patched", False):
        return

    def request(self, method, url, **kwargs):  # type: ignore[no-untyped-def]
        if not _is_modrinth(url):
            return original(self, method, url, **kwargs)

        headers = dict(kwargs.get("headers") or {})
        for key in [k for k in headers if k.lower() == "user-agent"]:
            headers.pop(key)
        headers["User-Agent"] = MODRINTH_USER_AGENT
        headers.setdefault("Accept", "application/json")
        kwargs["headers"] = headers
        if kwargs.get("timeout") is None:
            kwargs["timeout"] = MODRINTH_TIMEOUT

        attempts = 2 if str(method).upper() == "GET" else 1
        last_error: Exception | None = None
        for attempt in range(attempts):
            try:
                return original(self, method, url, **kwargs)
            except (requests.ConnectionError, requests.Timeout) as exc:
                last_error = exc
                logger.warning("Modrinth: %s (попытка %d/%d): %s", url, attempt + 1, attempts, exc)
                if attempt + 1 < attempts:
                    time.sleep(1.0)
        assert last_error is not None
        raise last_error

    request._nova_patched = True  # type: ignore[attr-defined]
    requests.Session.request = request  # type: ignore[assignment]
    logger.info("Modrinth: User-Agent %s и таймаут %s с включены", MODRINTH_USER_AGENT, MODRINTH_TIMEOUT)
