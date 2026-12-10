"""Single entry point that installs all non-invasive NOVA extensions.

Called from main.py after prepare_runtime() and BEFORE launcher.web_app /
launcher.web_bridge are imported (the bridge does ``from .skins import CATALOG``).
Each step is isolated: a failure in one never blocks the launcher.
"""

from __future__ import annotations

import logging

logger = logging.getLogger("nova.hooks")


def install_all() -> None:
    steps = []

    def net() -> None:
        from . import net_patch

        net_patch.install()

    def catalog() -> None:
        from . import skins_extra

        skins_extra.install()

    def csl_hook() -> None:
        from . import csl

        csl.install_launch_hook()

    steps.extend((("net_patch", net), ("skins_extra", catalog), ("csl", csl_hook)))
    for name, step in steps:
        try:
            step()
        except Exception:
            logger.exception("Расширение %s не установлено", name)
