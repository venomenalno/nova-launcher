"""Playit.gg tunnel agent: per-OS / per-architecture binary resolution.

The launcher ships no tunnel binaries; the correct one is downloaded from the
official playit-cloud GitHub releases the first time a tunnel starts.  The
asset names follow the upstream release convention exactly, one per OS and
CPU family, so a single code base covers Windows, Linux and macOS:

    playit-windows-x86_64.exe   playit-linux-amd64 / playit-linux-aarch64
    playit-darwin-amd64         playit-darwin-arm64

On Unix-like systems the downloaded file additionally gets ``0o755``.
"""

from __future__ import annotations

import logging
from pathlib import Path

from .minecraft import IS_WINDOWS, current_platform, machine_arch, make_executable

logger = logging.getLogger("nova.server.tunnel")

PLAYIT_RELEASE_BASE = "https://github.com/playit-cloud/playit-agent/releases/latest/download"

#: (platform, arch) -> official release asset name
PLAYIT_ASSETS: dict[tuple[str, str], str] = {
    ("windows", "x86_64"): "playit-windows-x86_64.exe",
    # 32-bit Windows still runs the x86_64 asset only from v2; fall back to it.
    ("windows", "x86"): "playit-windows-x86_64.exe",
    ("linux", "x86_64"): "playit-linux-amd64",
    ("linux", "aarch64"): "playit-linux-aarch64",
    ("macos", "x86_64"): "playit-darwin-amd64",
    ("macos", "aarch64"): "playit-darwin-arm64",
}


def playit_binary_name(os_name: str = "", arch: str = "") -> str:
    """Release asset for the current (or explicitly given) platform."""
    os_id = (os_name or current_platform()).strip().lower()
    cpu = (arch or machine_arch()).strip().lower()
    name = PLAYIT_ASSETS.get((os_id, cpu))
    if name is None:
        # Unknown CPU family: pick the x86_64 asset of this OS, which covers
        # the overwhelming majority of desktop machines.
        name = PLAYIT_ASSETS.get((os_id, "x86_64"))
    if name is None:
        raise RuntimeError(f"Playit.gg не выпускается для платформы {os_id}/{cpu}.")
    return name


def playit_binary_url(os_name: str = "", arch: str = "") -> str:
    return f"{PLAYIT_RELEASE_BASE}/{playit_binary_name(os_name, arch)}"


def playit_binary_path(tools_dir: Path | str) -> Path:
    return Path(tools_dir) / playit_binary_name()


def prepare_playit_binary(path: Path) -> Path:
    """Right after a download: on Unix the agent must be executable."""
    make_executable(path)
    return path


def is_windows() -> bool:
    return IS_WINDOWS
