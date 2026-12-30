from __future__ import annotations

import ctypes
import hashlib
import json
import logging
import os
import re
import stat
import sys
import tempfile
import threading
import time
import uuid
from datetime import datetime
from itertools import count
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

logger = logging.getLogger("nova.config")

_SAVE_SEQ = count()


APP_NAME = "NOVA Launcher"
APP_VERSION = "1.2.4"
MUTEX_NAME = "NOVA_Minecraft_Launcher_SingleInstance"

# ---------------------------------------------------------------------------
# Portable paths.  Everything the launcher owns lives next to the executable.
# When running from source, the project root is used instead.
# ---------------------------------------------------------------------------

def _app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


EXE_DIR = _app_dir()
CONFIG_FILE = EXE_DIR / "config.json"
VERSIONS_CACHE_FILE = EXE_DIR / "versions_cache.json"
LOG_FILE = EXE_DIR / "launcher.log"
TEMP_DIR = EXE_DIR / "temp"
LOGS_DIR = EXE_DIR / "logs"


def resource_path(relative: str) -> Path:
    """Path to a bundled asset (works both from source and PyInstaller)."""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / relative
    return EXE_DIR / relative


ASSETS_DIR = resource_path("assets")


def human_size(value: float) -> str:
    for unit in ("Б", "КБ", "МБ", "ГБ", "ТБ"):
        if abs(value) < 1024 or unit == "ТБ":
            return f"{value:.1f} {unit}".replace(".0 ", " ")
        value /= 1024
    return f"{value:.1f} ТБ"

# ---------------------------------------------------------------------------
# Reparse points (junctions / directory symlinks).
#
# Build content folders are published into .minecraft by `mklink /J` (see
# launcher.builds).  Copied onto another computer such a link points nowhere or
# is not trusted, and every access to it fails with WinError 448/1920 instead
# of FileExistsError -- which used to abort the launcher before the window even
# appeared.  Such a link is deleted *as a link* (its target data is never
# touched) and replaced by an ordinary local folder.
# ---------------------------------------------------------------------------

_REPARSE_ATTR = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x00000400)

# Folders published into .minecraft as junctions, one per active build.
CONTENT_DIR_NAMES = ("mods", "shaderpacks", "resourcepacks")

# WinError 448: untrusted mount point, 1920: reparse point cannot be read,
# 1/2/3/21/53: the junction target is gone or its path cannot be resolved,
# 183: "already exists" for a folder that cannot be stated -- a dead link.
_LINK_WINERRORS = frozenset({448, 1920, 1, 2, 3, 21, 53, 183})


def _is_link_error(exc: OSError) -> bool:
    return getattr(exc, "winerror", None) in _LINK_WINERRORS


def is_reparse_point(path: Path | str) -> bool:
    """True only when *path* itself is provably a junction/symlink."""
    target = str(path)
    try:
        info = os.lstat(target)
    except OSError:
        return False
    if getattr(info, "st_file_attributes", 0) & _REPARSE_ATTR:
        return True
    try:
        return bool(os.path.islink(target))
    except OSError:
        return False


def is_traversable(path: Path | str) -> bool:
    """Whether the folder can really be walked.

    ``listdir`` is used instead of ``scandir`` because a junction leading
    nowhere still opens; only reading its entries reports WinError 3/448.
    """
    try:
        os.listdir(str(path))
        return True
    except OSError:
        return False


def remove_reparse_point(path: Path | str) -> bool:
    """Delete the link entry itself.

    ``os.rmdir`` refuses a real folder that holds files, so ordinary data can
    never be removed through this helper.
    """
    target = Path(path)
    for remover in (os.rmdir, os.unlink):
        try:
            remover(str(target))
            logger.info("Точка подключения удалена: %s", target)
            return True
        except OSError:
            continue
    # Some untrusted mount points refuse to be deleted outright.  Moving the
    # link entry aside does not traverse it, so the folder can be recreated.
    # Only a proven, unusable reparse point may be moved this way.
    if not (is_reparse_point(target) and not is_traversable(target)):
        return False
    try:
        backup = target.with_name(f"{target.name}.broken-link-{datetime.now():%Y%m%d-%H%M%S}")
        os.replace(str(target), str(backup))
        logger.warning("Недоверенная точка подключения перенесена в %s", backup.name)
        return True
    except OSError:
        return False


def _remove_ancestor_link(path: Path) -> bool:
    """Repair the closest junction above *path* (never above the drive root)."""
    for parent in list(path.parents)[:-1]:
        if is_reparse_point(parent) and remove_reparse_point(parent):
            return True
    return False


def ensure_plain_dir(path: Path | str) -> bool:
    """Guarantee that *path* is a usable folder; never raises.

    A junction that can be walked is kept -- that is how the active build's
    content is published into .minecraft -- so a link is removed only when it
    cannot actually be listed, which is what a copied install leaves behind.
    """
    target = Path(path)
    for _ in range(3):
        if is_reparse_point(target):
            if is_traversable(target):
                return True
            logger.warning("Недоверенная точка подключения %s: создаётся обычная папка", target)
            if not remove_reparse_point(target):
                logger.error("Не удалось удалить точку подключения %s", target)
                return False
            continue
        try:
            os.makedirs(str(target), exist_ok=True)
            return is_traversable(target)
        except OSError as exc:
            if _is_link_error(exc) and _remove_ancestor_link(target):
                continue
            logger.error("Не удалось подготовить папку %s: %s", target, exc)
            return False
    return False


def safe_listdir(path: Path | str) -> list[Path]:
    """List a folder, repairing an untrusted link first; never raises."""
    target = Path(path)
    try:
        return list(target.iterdir())
    except OSError as exc:
        if not _is_link_error(exc):
            logger.debug("Папка %s недоступна: %s", target, exc)
        if not ensure_plain_dir(target):
            return []
        try:
            return list(target.iterdir())
        except OSError:
            return []


def user_data_root() -> Path:
    """Per-user data folder used by a clean install without config.json."""
    from .minecraft import IS_MACOS, IS_WINDOWS

    if IS_WINDOWS:
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or str(Path.home())
        return Path(base) / "NOVA-Launcher"
    if IS_MACOS:
        return Path.home() / "Library" / "Application Support" / "NOVA-Launcher"
    xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(xdg) / "NOVA-Launcher"


# Default game folder on Linux / macOS: a dot-folder in the user's home, the
# same idea as the drive-rooted NOVA-Minecraft on Windows.
POSIX_GAME_DIR_NAME = ".nova-minecraft"


def posix_default_game_dir() -> Path:
    return Path(os.path.expanduser("~")) / POSIX_GAME_DIR_NAME


# The user asked for the game to live on D:.  Keep the default stable even if
# the built executable is inside dist\NOVA Launcher\.
def default_game_dir() -> Path:
    from .minecraft import IS_WINDOWS

    if not IS_WINDOWS:
        return posix_default_game_dir()
    # A freshly installed copy on another computer has no config.json next to
    # the exe and must not inherit the developer's D:\ paths: pick the fixed
    # disk with the most free space and keep the game data there.
    if getattr(sys, "frozen", False) and not CONFIG_FILE.exists():
        try:
            from .disks import best_drive, data_root_for_drive

            drive = best_drive()
            if drive:
                return data_root_for_drive(drive)
        except Exception:
            logger.debug("Не удалось выбрать диск по умолчанию", exc_info=True)
        return user_data_root() / ".minecraft"
    candidates = [Path(r"D:\MyMinecraftLauncher"), EXE_DIR]
    for candidate in candidates:
        try:
            if candidate.exists() and candidate.drive.upper() == "D:":
                return candidate / ".minecraft"
        except OSError:
            pass
    return EXE_DIR / ".minecraft"


DEFAULT_GAME_DIR = default_game_dir()

# Shared friends backend.  The publishable key is designed to be shipped in
# desktop clients; writes are allowed only through the RPC functions in
# supabase_schema.sql.  Per-user identity (id/secret/code) stays empty here and
# is generated locally on the first launch of every computer.
DEFAULT_SUPABASE_URL = "https://bzcqbadqjjzicbozqxor.supabase.co"
DEFAULT_SUPABASE_ANON_KEY = "sb_publishable_g-vvGI54Dzkq_w1Fek3N3Q_NgEXsbIm"


def normalize_supabase_url(value: str) -> str:
    """Trim junk around a project URL: whitespace, trailing slashes and a
    pasted ``/rest/v1`` suffix.  Anything that is not an http(s) URL yields the
    built-in shared project so an empty config never disables friends."""
    url = str(value or "").strip().strip('"').strip("'")
    url = url.rstrip("/")
    for suffix in ("/rest/v1", "/rest", "/auth/v1"):
        if url.lower().endswith(suffix):
            url = url[: -len(suffix)].rstrip("/")
    if not re.match(r"^https?://[^\s/]+\.[^\s/]+", url, re.IGNORECASE):
        return DEFAULT_SUPABASE_URL
    return url

DEFAULT_CONFIG: dict[str, Any] = {
    "nickname": "Player",
    "nickname_history": [],
    "game_dir": str(DEFAULT_GAME_DIR),
    "ram_mb": 4096,
    "selected_profile": {
        "installed_id": "",
        "mc_version": "",
        "loader": "vanilla",
        "loader_version": "",
        "label": "",
    },
    "version_filter": "Релизы",
    "minimize_on_launch": True,
    "show_snapshots": True,
    "skins_enabled": True,
    # Interface language: ru / en / be / kk (see web/i18n.js).
    "language": "ru",
    # UI theme: dark (Aurora Midnight) / light (Aurora Daylight) / custom palette.
    "theme": "dark",
    "custom_theme": {
        "gradient_top": "#0b0b0d",
        "background": "#0b0b0d",
        "accent": "#ffffff",
    },
    # Curated palette tinting the active theme ("" = plain graphite / soft light).
    "palette": "",
    # Skin gallery state.  Favorites/added skins survive restarts; the applied
    # card is stored separately so the button can show "Применено ✓" again.
    "skin_favorites": [],
    "skin_added": [],
    "applied_skin": {
        "id": "",
        "name": "",
        "nickname": "",
        "model": "classic",
    },
    # Custom profile picture: a 128x128 JPEG/WebP data URL produced by the UI,
    # shown instead of the skin head and published to friends.
    "custom_avatar": "",
    # Concrete builds: "vanilla:1.21.1", "fabric:fabric-loader-...-1.21.1".
    "version_favorites": [],
    # User builds (profiles): isolated mods, playtime and cover art.
    "builds": [],
    "active_build_id": "",
    # Friends network (Supabase).  The publishable key is public by design;
    # the per-user secret below never leaves the local config and is hashed in DB.
    "supabase_url": DEFAULT_SUPABASE_URL,
    "supabase_anon_key": DEFAULT_SUPABASE_ANON_KEY,
    "friend_identity": {
        "id": "",
        "secret": "",
        "code": "",
        "auth_user_id": "",
        "auth_email": "",
        "recovery_saved": False,
    },
    # Credentials of every NOVA account this PC created or signed into, keyed by
    # lower-case nickname, so an account can be deleted (and its nickname freed)
    # even when it is not the active one.
    "account_identities": {},
    # Total in-game seconds ever played (sum of all builds, kept here so the
    # profile summary survives even if a build card is deleted).
    "total_playtime_seconds": 0,
    # Dedicated Minecraft server launched from the Friends page.
    "server": {
        "version": "",
        "core": "vanilla",
        "ram_mb": 2048,
        "eula": False,
        "port": 25565,
        "max_players": 10,
        "view_distance": 7,
        "tunnel_provider": "auto",
        "playit_region": "auto",
        "playit_secret": "",
    },
    # Friends chat: read marks per conversation and the last poll timestamp.
    "chat_state": {
        "last_read": {},
        "last_seen": "",
    },
}


def prepare_runtime() -> None:
    """Create portable folders and redirect all temp files to drive D:.

    minecraft-launcher-lib extracts Fabric/Forge installers into the system
    temp directory.  Redirecting tempfile before the library is imported (and
    setting the environment for child Java processes) keeps C: untouched.
    """
    for directory in (EXE_DIR, TEMP_DIR, LOGS_DIR):
        directory.mkdir(parents=True, exist_ok=True)

    temp = str(TEMP_DIR)
    os.environ["TEMP"] = temp
    os.environ["TMP"] = temp
    os.environ["TMPDIR"] = temp
    tempfile.tempdir = temp


def setup_logging(debug: bool = False) -> None:
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if debug else logging.INFO)
    if getattr(root, "_nova_configured", False):
        return
    root._nova_configured = True  # type: ignore[attr-defined]

    fmt = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%d.%m.%Y %H:%M:%S",
    )

    file_handler = RotatingFileHandler(
        LOG_FILE, maxBytes=1_500_000, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)
    root.addHandler(file_handler)

    if debug:
        stream = logging.StreamHandler()
        stream.setFormatter(fmt)
        root.addHandler(stream)


def acquire_single_instance() -> int | None:
    """Return a lock handle, or None if another launcher instance is open.

    Windows uses a named mutex; Linux/macOS use an advisory ``flock`` on a
    lock file next to the launcher.  The handle must stay referenced for the
    whole process lifetime (the caller keeps it in a global).
    """
    from .minecraft import IS_WINDOWS

    if IS_WINDOWS:
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
        if not handle:
            return 0
        if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            kernel32.CloseHandle(handle)
            return None
        return int(handle)
    try:
        import fcntl

        lock_path = EXE_DIR / "launcher.lock"
        handle = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o644)
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(handle)
            return None
        return handle
    except Exception:
        logger.debug("fcntl single-instance недоступен", exc_info=True)
        return 0


def message_box(text: str, title: str = APP_NAME, error: bool = False) -> None:
    if os.name == "nt":
        flags = 0x10 if error else 0x40  # MB_ICONERROR / MB_ICONINFORMATION
        ctypes.windll.user32.MessageBoxW(None, text, title, flags)
    else:
        print(f"{title}: {text}", file=sys.stderr)


# ---------------------------------------------------------------------------
# System information and validation
# ---------------------------------------------------------------------------

class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def _posix_total_ram_mb() -> int:
    from .minecraft import IS_MACOS

    if not IS_MACOS:
        try:
            with open("/proc/meminfo", "r", encoding="ascii") as handle:
                for line in handle:
                    if line.startswith("MemTotal:"):
                        return max(2048, int(line.split()[1]) // 1024)
        except (OSError, ValueError, IndexError):
            pass
    try:
        import subprocess

        out = subprocess.run(
            ["sysctl", "-n", "hw.memsize"],
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout.strip()
        if out.isdigit():
            return max(2048, int(out) // (1024 * 1024))
    except Exception:
        logger.debug("sysctl hw.memsize недоступен", exc_info=True)
    return 8192


def total_ram_mb() -> int:
    from .minecraft import IS_WINDOWS

    if IS_WINDOWS:
        try:
            status = _MEMORYSTATUSEX()
            status.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return max(2048, int(status.ullTotalPhys // (1024 * 1024)))
        except Exception:
            pass
        return 8192
    return _posix_total_ram_mb()


def max_ram_mb() -> int:
    total = total_ram_mb()
    value = max(2048, min(32768, total - 2048))
    return max(2048, (value // 512) * 512)


def recommended_ram_mb() -> int:
    total = total_ram_mb()
    if total <= 8192:
        return 3072
    if total <= 16384:
        return 4096
    return 6144


def default_ram_mb() -> int:
    return max(1024, min(recommended_ram_mb(), max_ram_mb()))


def validate_nickname(name: str) -> tuple[bool, str]:
    name = (name or "").strip()
    if not name:
        return False, "Введите никнейм."
    if len(name) < 3:
        return False, "Никнейм должен содержать минимум 3 символа."
    if len(name) > 16:
        return False, "Никнейм не может быть длиннее 16 символов."
    if not re.fullmatch(r"[A-Za-z0-9_]+", name):
        return False, "Разрешены только латинские буквы, цифры и знак _."
    return True, ""


def _clean_identity(identity: Any) -> dict[str, Any]:
    """Normalize one NOVA cloud identity (active profile or saved account)."""
    identity = identity if isinstance(identity, dict) else {}
    profile_id = str(identity.get("id") or "").strip()
    try:
        profile_id = str(uuid.UUID(profile_id)) if profile_id else ""
    except (ValueError, TypeError, AttributeError):
        profile_id = ""
    secret = str(identity.get("secret") or "").strip()
    if len(secret) < 20:
        secret = ""
    auth_user_id = str(identity.get("auth_user_id") or "").strip()
    try:
        auth_user_id = str(uuid.UUID(auth_user_id)) if auth_user_id else ""
    except (ValueError, TypeError, AttributeError):
        auth_user_id = ""
    return {
        "id": profile_id,
        "secret": secret,
        "code": re.sub(r"[^A-Z0-9]", "", str(identity.get("code") or "").upper())[:12],
        "auth_user_id": auth_user_id,
        "auth_email": str(identity.get("auth_email") or "").strip()[:120],
        "recovery_saved": bool(identity.get("recovery_saved")),
        # Each saved account keeps its own picture so switching profiles never
        # leaks the previous account's custom avatar into the next one.
        "avatar": str(identity.get("avatar") or "").strip()[:300000],
    }


def offline_uuid(name: str) -> str:
    """UUID exactly as Java's UUID.nameUUIDFromBytes for offline players."""
    raw = hashlib.md5(("OfflinePlayer:" + name).encode("utf-8")).digest()
    data = bytearray(raw)
    data[6] = (data[6] & 0x0F) | 0x30  # version 3
    data[8] = (data[8] & 0x3F) | 0x80  # IETF variant
    return str(uuid.UUID(bytes=bytes(data)))


def format_free_space(path: Path) -> str:
    probe = path
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    try:
        usage = __import__("shutil").disk_usage(probe)
        return human_size(usage.free)
    except OSError:
        return "неизвестно"


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

def _clean_list(value: Any, limit: int, item_limit: int) -> list[str]:
    if not isinstance(value, list):
        return []
    result: list[str] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, str):
            continue
        item = item.strip()
        if not item or len(item) > item_limit:
            continue
        key = item.lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
        if len(result) >= limit:
            break
    return result


def _clean_builds(value: Any) -> list[dict[str, Any]]:
    """Sanitize the user's build list stored in config.json."""
    if not isinstance(value, list):
        return []
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, dict):
            continue
        build_id = str(item.get("id") or "").strip()
        if not build_id or build_id in seen or len(build_id) > 80:
            continue
        seen.add(build_id)
        try:
            playtime = max(0, int(item.get("playtime") or 0))
        except (TypeError, ValueError):
            playtime = 0
        result.append(
            {
                "id": build_id,
                "name": str(item.get("name") or "")[:80],
                "mc_version": str(item.get("mc_version") or "")[:40],
                "loader": str(item.get("loader") or "vanilla")[:20].lower(),
                "loader_version": str(item.get("loader_version") or "")[:40],
                "installed_id": str(item.get("installed_id") or "")[:120],
                "pack_project": str(item.get("pack_project") or "")[:40],
                "cover": str(item.get("cover") or "")[:500],
                "game_dir": str(item.get("game_dir") or "")[:260],
                "profile_dir": str(item.get("profile_dir") or "")[:260],
                "playtime": playtime,
                "created": str(item.get("created") or "")[:40],
            }
        )
        if len(result) >= 100:
            break
    return result


def _clean_avatar(value: Any) -> str:
    """Keep only a compact image data URL; anything else falls back to the skin."""
    raw = str(value or "").strip()
    if not raw.startswith("data:image/"):
        return ""
    head, _, payload = raw.partition(",")
    if not payload or len(raw) > 200_000 or len(head) > 64:
        return ""
    return raw


class Config:
    def __init__(self, data: dict[str, Any]):
        self.data = data

    @classmethod
    def load(cls) -> "Config":
        data = dict(DEFAULT_CONFIG)
        for key in ("selected_profile", "friend_identity", "server", "applied_skin"):
            data[key] = dict(DEFAULT_CONFIG[key])
        if CONFIG_FILE.is_file():
            try:
                loaded = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    for key, value in loaded.items():
                        if key in ("selected_profile", "friend_identity", "server", "applied_skin") and isinstance(value, dict):
                            data[key].update(value)
                        else:
                            data[key] = value
            except (OSError, ValueError):
                try:
                    CONFIG_FILE.replace(
                        CONFIG_FILE.with_name(
                            f"config.invalid-{datetime.now():%Y%m%d-%H%M%S}.json"
                        )
                    )
                except OSError:
                    pass

        config = cls(data)
        config.sanitize()
        try:
            config.save()
        except OSError:
            logger.exception("Не удалось сохранить config.json")
        return config

    def sanitize(self) -> None:
        nickname = str(self.data.get("nickname") or "").strip()
        if not validate_nickname(nickname)[0]:
            nickname = "Player"
        self.data["nickname"] = nickname

        history = self.data.get("nickname_history", [])
        if not isinstance(history, list):
            history = []
        seen: set[str] = set()
        clean_history: list[str] = []
        for item in history:
            if not isinstance(item, str):
                continue
            item = item.strip()
            if validate_nickname(item)[0] and item.lower() not in seen:
                seen.add(item.lower())
                clean_history.append(item)
        if nickname not in clean_history:
            clean_history.insert(0, nickname)
        self.data["nickname_history"] = clean_history[:15]

        game_dir = self.data.get("game_dir")
        if not isinstance(game_dir, str) or not game_dir.strip():
            game_dir = str(DEFAULT_GAME_DIR)
        try:
            game_dir = str(Path(game_dir).expanduser().resolve())
        except (OSError, ValueError):
            game_dir = str(DEFAULT_GAME_DIR)
        self.data["game_dir"] = game_dir

        try:
            ram = int(self.data.get("ram_mb", 4096))
        except (TypeError, ValueError):
            ram = 4096
        low = 1024
        high = max_ram_mb()
        ram = max(low, min(high, (ram // 512) * 512))
        self.data["ram_mb"] = ram

        profile = self.data.get("selected_profile")
        if not isinstance(profile, dict):
            profile = dict(DEFAULT_CONFIG["selected_profile"])
        self.data["selected_profile"] = {
            "installed_id": str(profile.get("installed_id", "")),
            "mc_version": str(profile.get("mc_version", "")),
            "loader": str(profile.get("loader", "vanilla")),
            "loader_version": str(profile.get("loader_version", "")),
            "label": str(profile.get("label", "")),
        }

        if self.data.get("version_filter") not in ("Релизы", "Снапшоты", "Все", "Установленные"):
            self.data["version_filter"] = "Релизы"
        self.data["minimize_on_launch"] = bool(self.data.get("minimize_on_launch", True))
        self.data["show_snapshots"] = bool(self.data.get("show_snapshots", True))
        self.data["skins_enabled"] = bool(self.data.get("skins_enabled", True))
        if str(self.data.get("language", "ru")).lower() not in ("ru", "en", "be", "kk"):
            self.data["language"] = "ru"
        else:
            self.data["language"] = str(self.data.get("language", "ru")).lower()

        if self.data.get("theme") not in ("dark", "light", "custom"):
            self.data["theme"] = "dark"
        colors = self.data.get("custom_theme")
        if not isinstance(colors, dict):
            colors = {}
        clean_colors: dict[str, str] = {}
        defaults = dict(DEFAULT_CONFIG["custom_theme"])
        for key, fallback in defaults.items():
            value = str(colors.get(key) or "").strip()
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
                value = fallback
            clean_colors[key] = value
        self.data["custom_theme"] = clean_colors
        self.data["palette"] = str(self.data.get("palette") or "").strip()[:16]

        self.data["skin_favorites"] = _clean_list(self.data.get("skin_favorites"), 300, 80)
        self.data["skin_added"] = _clean_list(self.data.get("skin_added"), 300, 80)
        self.data["version_favorites"] = _clean_list(self.data.get("version_favorites"), 100, 200)

        self.data["builds"] = _clean_builds(self.data.get("builds"))
        build_ids = {item["id"] for item in self.data["builds"]}
        active_build = str(self.data.get("active_build_id") or "")
        if active_build not in build_ids:
            active_build = self.data["builds"][0]["id"] if self.data["builds"] else ""
        self.data["active_build_id"] = active_build

        applied = self.data.get("applied_skin")
        if not isinstance(applied, dict):
            applied = {}
        applied_id = str(applied.get("id") or "").strip()[:120]
        self.data["applied_skin"] = {
            "id": applied_id,
            "name": str(applied.get("name") or "").strip()[:48],
            "nickname": str(applied.get("nickname") or "").strip()[:16],
            "model": "slim" if str(applied.get("model") or "").lower() == "slim" else "classic",
        } if applied_id else dict(DEFAULT_CONFIG["applied_skin"])

        self.data["custom_avatar"] = _clean_avatar(self.data.get("custom_avatar"))

        # Old configs (and hand-edited files) may have empty fields.  Fall back
        # to the built-in shared project so friends connect without setup.
        self.data["supabase_url"] = normalize_supabase_url(self.data.get("supabase_url"))
        self.data["supabase_anon_key"] = (
            str(self.data.get("supabase_anon_key") or "").strip()
            or DEFAULT_SUPABASE_ANON_KEY
        )

        identity = self.data.get("friend_identity")
        if not isinstance(identity, dict):
            identity = dict(DEFAULT_CONFIG["friend_identity"])
        self.data["friend_identity"] = _clean_identity(identity)

        accounts = self.data.get("account_identities")
        if not isinstance(accounts, dict):
            accounts = {}
        clean_accounts: dict[str, dict[str, Any]] = {}
        for key, value in accounts.items():
            nick = str(key or "").strip()
            if not validate_nickname(nick)[0] or not isinstance(value, dict):
                continue
            stored = _clean_identity(value)
            if not stored["id"]:
                continue
            clean_accounts[nick.lower()] = stored
        self.data["account_identities"] = dict(list(clean_accounts.items())[-15:])

        try:
            total_playtime = int(self.data.get("total_playtime_seconds") or 0)
        except (TypeError, ValueError):
            total_playtime = 0
        build_total = sum(int(item.get("playtime") or 0) for item in self.data["builds"])
        self.data["total_playtime_seconds"] = max(0, total_playtime, build_total)

        server = self.data.get("server")
        if not isinstance(server, dict):
            server = dict(DEFAULT_CONFIG["server"])
        try:
            server_port = int(server.get("port", 25565))
        except (TypeError, ValueError):
            server_port = 25565
        server_port = max(1024, min(65535, server_port))
        try:
            server_ram = int(server.get("ram_mb", 2048))
        except (TypeError, ValueError):
            server_ram = 2048
        server_ram = max(1024, min(max_ram_mb(), (server_ram // 512) * 512 or 2048))
        try:
            max_players = int(server.get("max_players", 10))
        except (TypeError, ValueError):
            max_players = 10
        try:
            view_distance = int(server.get("view_distance", 7))
        except (TypeError, ValueError):
            view_distance = 7
        view_distance = max(5, min(12, view_distance))
        core = str(server.get("core") or "vanilla").strip().lower()
        if core not in (
            "vanilla",
            "fabric",
            "forge",
            "paper",
            "purpur",
            "spigot",
            "neoforge",
            "quilt",
        ):
            core = "vanilla"
        tunnel_provider = str(server.get("tunnel_provider") or "auto").strip().lower()
        if tunnel_provider not in ("auto", "playit", "pinggy", "lan"):
            tunnel_provider = "auto"
        playit_region = str(server.get("playit_region") or "auto").strip().lower()
        if playit_region not in (
            "auto",
            "europe",
            "germany",
            "poland",
            "sweden",
            "united-kingdom",
            "romania",
            "global",
        ):
            playit_region = "auto"
        playit_secret = re.sub(r"[^0-9a-fA-F]", "", str(server.get("playit_secret") or "").strip())
        if len(playit_secret) < 16:
            playit_secret = ""
        self.data["server"] = {
            "version": str(server.get("version") or "").strip(),
            "core": core,
            "ram_mb": server_ram,
            "eula": bool(server.get("eula", False)),
            "port": server_port,
            "max_players": max(1, min(100, max_players)),
            "view_distance": view_distance,
            "tunnel_provider": tunnel_provider,
            "playit_region": playit_region,
            "playit_secret": playit_secret[:128],
        }

        chat = self.data.get("chat_state")
        if not isinstance(chat, dict):
            chat = {}
        last_read = chat.get("last_read")
        if not isinstance(last_read, dict):
            last_read = {}
        clean_read: dict[str, str] = {}
        for key, value in list(last_read.items())[:60]:
            if isinstance(key, str) and isinstance(value, str) and len(key) <= 80:
                clean_read[key] = value[:40]
        self.data["chat_state"] = {
            "last_read": clean_read,
            "last_seen": str(chat.get("last_seen") or "")[:40],
        }

    @property
    def nickname(self) -> str:
        return self.data["nickname"]

    @nickname.setter
    def nickname(self, value: str) -> None:
        self.data["nickname"] = value

    @property
    def nickname_history(self) -> list[str]:
        return list(self.data["nickname_history"])

    @property
    def account_nicknames(self) -> list[str]:
        """Saved accounts whose cloud profile this PC proved it owns."""
        return list(self.data.get("account_identities") or {})

    @property
    def game_dir(self) -> Path:
        return Path(self.data["game_dir"])

    @game_dir.setter
    def game_dir(self, value: Path | str) -> None:
        self.data["game_dir"] = str(Path(value).expanduser().resolve())

    @property
    def ram_mb(self) -> int:
        return int(self.data["ram_mb"])

    @ram_mb.setter
    def ram_mb(self, value: int) -> None:
        self.data["ram_mb"] = max(1024, min(max_ram_mb(), int(value)))

    @property
    def selected_profile(self) -> dict[str, Any]:
        return dict(self.data["selected_profile"])

    @selected_profile.setter
    def selected_profile(self, value: dict[str, Any]) -> None:
        self.data["selected_profile"] = dict(value)

    @property
    def builds(self) -> list[dict[str, Any]]:
        return list(self.data.get("builds") or [])

    @builds.setter
    def builds(self, value: list[dict[str, Any]]) -> None:
        self.data["builds"] = list(value)

    @property
    def active_build_id(self) -> str:
        return str(self.data.get("active_build_id") or "")

    @active_build_id.setter
    def active_build_id(self, value: str) -> None:
        self.data["active_build_id"] = str(value or "")

    @property
    def version_filter(self) -> str:
        return str(self.data["version_filter"])

    @version_filter.setter
    def version_filter(self, value: str) -> None:
        self.data["version_filter"] = value

    @property
    def minimize_on_launch(self) -> bool:
        return bool(self.data["minimize_on_launch"])

    @minimize_on_launch.setter
    def minimize_on_launch(self, value: bool) -> None:
        self.data["minimize_on_launch"] = bool(value)

    @property
    def skins_enabled(self) -> bool:
        return bool(self.data.get("skins_enabled", True))

    @skins_enabled.setter
    def skins_enabled(self, value: bool) -> None:
        self.data["skins_enabled"] = bool(value)

    @property
    def language(self) -> str:
        return str(self.data.get("language", "ru"))

    @language.setter
    def language(self, value: str) -> None:
        self.data["language"] = str(value or "ru").lower()

    @property
    def show_snapshots(self) -> bool:
        return bool(self.data.get("show_snapshots", True))

    @show_snapshots.setter
    def show_snapshots(self, value: bool) -> None:
        self.data["show_snapshots"] = bool(value)

    # -------------------------------------------------------------- skins
    # -------------------------------------------------------------- theme
    @property
    def theme(self) -> str:
        return str(self.data.get("theme") or "dark")

    @theme.setter
    def theme(self, value: str) -> None:
        self.data["theme"] = value if value in ("dark", "light", "custom") else "dark"

    @property
    def custom_theme(self) -> dict[str, str]:
        return dict(self.data.get("custom_theme") or {})

    @custom_theme.setter
    def custom_theme(self, value: dict[str, str]) -> None:
        colors = dict(value or {})
        for key, fallback in DEFAULT_CONFIG["custom_theme"].items():
            raw = str(colors.get(key) or "").strip()
            colors[key] = raw if re.fullmatch(r"#[0-9a-fA-F]{6}", raw) else fallback
        self.data["custom_theme"] = colors

    @property
    def palette(self) -> str:
        return str(self.data.get("palette") or "")

    @palette.setter
    def palette(self, value: str) -> None:
        cleaned = str(value or "").strip()[:16]
        self.data["palette"] = cleaned

    @property
    def skin_favorites(self) -> list[str]:
        return list(self.data.get("skin_favorites") or [])

    @skin_favorites.setter
    def skin_favorites(self, value: list[str]) -> None:
        self.data["skin_favorites"] = _clean_list(value, 300, 80)

    def is_skin_favorite(self, skin_id: str) -> bool:
        return skin_id.lower() in {item.lower() for item in self.skin_favorites}

    def toggle_skin_favorite(self, skin_id: str) -> bool:
        favorites = self.skin_favorites
        if skin_id.lower() in {item.lower() for item in favorites}:
            favorites = [item for item in favorites if item.lower() != skin_id.lower()]
            state = False
        else:
            favorites.append(skin_id)
            state = True
        self.skin_favorites = favorites
        return state

    @property
    def skin_added(self) -> list[str]:
        return list(self.data.get("skin_added") or [])

    @skin_added.setter
    def skin_added(self, value: list[str]) -> None:
        self.data["skin_added"] = _clean_list(value, 300, 80)

    def add_skin_to_general(self, skin_id: str) -> bool:
        added = self.skin_added
        if skin_id.lower() in {item.lower() for item in added}:
            return False
        added.append(skin_id)
        self.skin_added = added
        return True

    @property
    def applied_skin(self) -> dict[str, str]:
        return dict(self.data.get("applied_skin") or {})

    @applied_skin.setter
    def applied_skin(self, value: dict[str, str]) -> None:
        data = dict(value)
        skin_id = str(data.get("id") or "").strip()
        self.data["applied_skin"] = {
            "id": skin_id[:120],
            "name": str(data.get("name") or "").strip()[:48],
            "nickname": str(data.get("nickname") or "").strip()[:16],
            "model": "slim" if str(data.get("model") or "").lower() == "slim" else "classic",
        } if skin_id else dict(DEFAULT_CONFIG["applied_skin"])

    @property
    def custom_avatar(self) -> str:
        return _clean_avatar(self.data.get("custom_avatar"))

    @custom_avatar.setter
    def custom_avatar(self, value: str) -> None:
        self.data["custom_avatar"] = _clean_avatar(value)

    # ----------------------------------------------------------- versions
    @property
    def version_favorites(self) -> list[str]:
        return list(self.data.get("version_favorites") or [])

    @version_favorites.setter
    def version_favorites(self, value: list[str]) -> None:
        self.data["version_favorites"] = _clean_list(value, 100, 200)

    def is_version_favorite(self, key: str) -> bool:
        return key.lower() in {item.lower() for item in self.version_favorites}

    def toggle_version_favorite(self, key: str) -> bool:
        favorites = self.version_favorites
        if key.lower() in {item.lower() for item in favorites}:
            favorites = [item for item in favorites if item.lower() != key.lower()]
            state = False
        else:
            favorites.append(key)
            state = True
        self.version_favorites = favorites
        return state

    # ------------------------------------------------------------ friends
    @property
    def supabase_url(self) -> str:
        return normalize_supabase_url(self.data.get("supabase_url"))

    @supabase_url.setter
    def supabase_url(self, value: str) -> None:
        self.data["supabase_url"] = normalize_supabase_url(value)

    @property
    def supabase_anon_key(self) -> str:
        return str(self.data.get("supabase_anon_key") or "")

    @supabase_anon_key.setter
    def supabase_anon_key(self, value: str) -> None:
        self.data["supabase_anon_key"] = str(value or "").strip()

    @property
    def friend_identity(self) -> dict[str, str]:
        return dict(self.data["friend_identity"])

    @friend_identity.setter
    def friend_identity(self, value: dict[str, str]) -> None:
        self.data["friend_identity"] = dict(value)

    @property
    def total_playtime_seconds(self) -> int:
        try:
            return max(0, int(self.data.get("total_playtime_seconds") or 0))
        except (TypeError, ValueError):
            return 0

    @total_playtime_seconds.setter
    def total_playtime_seconds(self, value: int) -> None:
        self.data["total_playtime_seconds"] = max(0, int(value))

    # ------------------------------------------------------------- server
    @property
    def server_settings(self) -> dict[str, Any]:
        return dict(self.data["server"])

    @server_settings.setter
    def server_settings(self, value: dict[str, Any]) -> None:
        self.data["server"] = dict(value)

    def update_server_settings(self, **values: Any) -> None:
        settings = dict(self.data["server"])
        settings.update(values)
        self.data["server"] = settings

    # -------------------------------------------------------------- chat
    @property
    def chat_state(self) -> dict[str, Any]:
        state = self.data.get("chat_state")
        if not isinstance(state, dict):
            state = {}
        last_read = state.get("last_read")
        return {
            "last_read": dict(last_read) if isinstance(last_read, dict) else {},
            "last_seen": str(state.get("last_seen") or ""),
        }

    def chat_mark_read(self, conversation: str, iso: str) -> None:
        state = self.chat_state
        reads = state["last_read"]
        reads[conversation] = (iso or "")[:40]
        state["last_read"] = dict(list(reads.items())[-60:])
        self.data["chat_state"] = state

    def chat_set_last_seen(self, iso: str) -> None:
        state = self.chat_state
        state["last_seen"] = (iso or "")[:40]
        self.data["chat_state"] = state

    def add_nickname(self, nickname: str) -> None:
        history = [n for n in self.nickname_history if n.lower() != nickname.lower()]
        history.insert(0, nickname)
        self.data["nickname_history"] = history[:15]

    def remove_nickname(self, nickname: str) -> bool:
        """Drop a saved account from the list; the active nickname stays until reassigned."""
        name = (nickname or "").strip().lower()
        history = self.nickname_history
        kept = [n for n in history if n.strip().lower() != name]
        if len(kept) == len(history):
            return False
        self.data["nickname_history"] = kept[:15]
        return True

    def account_identity(self, nickname: str) -> dict[str, Any]:
        key = (nickname or "").strip().lower()
        return dict((self.data.get("account_identities") or {}).get(key) or {})

    def remember_account(
        self, nickname: str, identity: dict[str, Any], *, force: bool = False
    ) -> None:
        """Keep the cloud credentials of an account this PC just proved it owns.

        A nickname that already maps to another profile is never rewritten with
        its id/secret/code/auth_user_id (switching and parking must not clobber
        linked accounts).  Only an explicit login/restore that proved ownership
        of this nickname passes ``force``.
        """
        key = (nickname or "").strip().lower()
        stored = _clean_identity(identity)
        if not key or not stored["id"]:
            return
        accounts = dict(self.data.get("account_identities") or {})
        prev = _clean_identity(accounts.get(key) or {})
        if prev["id"] and prev["id"] != stored["id"] and not force:
            return
        accounts.pop(key, None)
        accounts[key] = stored
        self.data["account_identities"] = dict(list(accounts.items())[-15:])

    def forget_account(self, nickname: str) -> None:
        key = (nickname or "").strip().lower()
        accounts = dict(self.data.get("account_identities") or {})
        if accounts.pop(key, None) is not None:
            self.data["account_identities"] = accounts

    def save(self) -> None:
        CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
        # Bridge threads save concurrently; one shared temp name makes the
        # second writer hit WinError 32 while the first still holds the file.
        tmp = CONFIG_FILE.with_suffix(
            f".json.{os.getpid()}.{threading.get_ident()}.{next(_SAVE_SEQ)}.tmp"
        )
        try:
            tmp.write_text(
                json.dumps(self.data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            for attempt in range(4):
                try:
                    os.replace(tmp, CONFIG_FILE)
                    return
                except OSError:
                    if attempt == 3:
                        raise
                    time.sleep(0.1 * (attempt + 1))
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
