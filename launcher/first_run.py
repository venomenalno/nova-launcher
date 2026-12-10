"""First-run helper: guarantees a clean config.json with a new friend code."""

from __future__ import annotations

import copy
import json
import logging
import os
import secrets
import time
import uuid

logger = logging.getLogger("nova.firstrun")

# Same alphabet / length as FriendsService._new_friend_code().
FRIEND_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _new_identity() -> dict[str, str]:
    return {
        "id": str(uuid.uuid4()),
        "secret": secrets.token_urlsafe(36),
        "code": "".join(secrets.choice(FRIEND_CODE_ALPHABET) for _ in range(8)),
    }


def ensure_config() -> bool:
    """Create a clean config.json when it is missing or unreadable.

    Returns True when a new file was written.  A developer's/personal config is
    never touched; a corrupted one is kept as ``config.json.bad-<time>``.
    """
    from .config import CONFIG_FILE, DEFAULT_CONFIG, default_ram_mb

    if CONFIG_FILE.is_file() and CONFIG_FILE.stat().st_size > 0:
        try:
            if isinstance(json.loads(CONFIG_FILE.read_text(encoding="utf-8-sig")), dict):
                return False
        except (OSError, ValueError):
            backup = CONFIG_FILE.with_name(f"config.json.bad-{int(time.time())}")
            try:
                os.replace(CONFIG_FILE, backup)
                logger.warning("Повреждённый config.json сохранён как %s", backup.name)
            except OSError:
                pass

    data = copy.deepcopy(DEFAULT_CONFIG)
    try:
        data["ram_mb"] = int(default_ram_mb())
    except Exception:
        pass
    data["friend_identity"] = _new_identity()

    CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, CONFIG_FILE)
    logger.info("Создан новый config.json, код друга: %s", data["friend_identity"]["code"])
    return True
