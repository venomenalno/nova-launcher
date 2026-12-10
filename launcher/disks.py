"""Local disks and safe relocation of Minecraft data between drives.

A move is two-phase on purpose: everything is copied and verified first, the
config is switched to the new location, and only then the old files are
removed.  A crash or a locked file therefore never loses a build.
"""

from __future__ import annotations

import ctypes
import logging
import os
import re
import shutil
from pathlib import Path
from typing import Any, Callable

from .config import (
    ensure_plain_dir,
    human_size,
    is_reparse_point,
    remove_reparse_point,
)

logger = logging.getLogger("nova.disks")

DRIVE_FIXED = 3  # GetDriveTypeW
_MARGIN_BYTES = 256 * 1024 * 1024
_DRIVE_RE = re.compile(r"^[A-Z]:$")
_POSIX_MOUNT_RE = re.compile(r"^(/[A-Za-z0-9][A-Za-z0-9 ._@+\-]{0,120})$")

StatusFn = Callable[[str], None]


def _human(value: int | float) -> str:
    return human_size(float(value))


def _win32_disks() -> list[dict[str, Any]]:
    kernel32 = ctypes.windll.kernel32
    mask = int(kernel32.GetLogicalDrives())
    free_bytes = ctypes.c_ulonglong(0)
    total_bytes = ctypes.c_ulonglong(0)
    total_free = ctypes.c_ulonglong(0)
    disks: list[dict[str, Any]] = []
    for index in range(26):
        if not mask & (1 << index):
            continue
        drive = f"{chr(65 + index)}:"
        root = drive + "\\"
        try:
            if int(kernel32.GetDriveTypeW(ctypes.c_wchar_p(root))) != DRIVE_FIXED:
                continue
            ok = kernel32.GetDiskFreeSpaceExW(
                ctypes.c_wchar_p(root),
                ctypes.byref(free_bytes),
                ctypes.byref(total_bytes),
                ctypes.byref(total_free),
            )
            if not ok:
                continue
        except Exception:
            logger.debug("Диск %s недоступен", drive, exc_info=True)
            continue
        free, total = int(free_bytes.value), int(total_bytes.value)
        disks.append(
            {
                "drive": drive,
                "root": root,
                "free": free,
                "total": total,
                "free_label": _human(free),
                "total_label": _human(total),
            }
        )
    return disks


def _posix_disks() -> list[dict[str, Any]]:
    """Home directory + mounted volumes (/mnt, /media, /Volumes) via shutil.disk_usage.

    Entries keep the same shape as the Windows ones: ``drive`` is the label the
    UI shows and later sends back to :func:`normalize_drive`, ``root`` the real
    path.  Volumes on the same device (bind mounts, merged /home) are skipped.
    """
    from .config import POSIX_GAME_DIR_NAME
    from .minecraft import IS_MACOS

    home = Path(os.path.expanduser("~"))
    candidates: list[tuple[str, Path]] = [("~", home)]
    mount_bases = ("/Volumes",) if IS_MACOS else ("/mnt", "/media")
    for base in mount_bases:
        try:
            with os.scandir(base) as entries:
                for entry in entries:
                    if entry.is_dir():
                        candidates.append((entry.path, Path(entry.path)))
        except OSError:
            continue

    disks: list[dict[str, Any]] = []
    seen_devices: set[int] = set()
    for label, root in candidates:
        try:
            usage = shutil.disk_usage(root)
            device = os.stat(root).st_dev
        except OSError:
            logger.debug("Раздел %s недоступен", root, exc_info=True)
            continue
        if device in seen_devices:
            continue
        # Small tmpfs mounts (/run, /media/…/tmp) are useless for game data;
        # the home entry is always kept, it is the launcher's safe default.
        if label != "~" and usage.total < 2 * 1024 * 1024 * 1024:
            continue
        seen_devices.add(device)
        disks.append(
            {
                "drive": label,
                "root": str(root),
                "free": usage.free,
                "total": usage.total,
                "free_label": _human(usage.free),
                "total_label": _human(usage.total),
                "folder": POSIX_GAME_DIR_NAME if label == "~" else "NOVA-Minecraft",
            }
        )
    return disks


def local_disks() -> list[dict[str, Any]]:
    """Every writable local fixed disk with its free space."""
    from .minecraft import IS_WINDOWS

    disks = _win32_disks() if IS_WINDOWS else _posix_disks()
    if IS_WINDOWS:
        disks.sort(key=lambda item: item["drive"])
    else:
        # Home first (it is the guaranteed default), then by free space desc.
        disks.sort(key=lambda item: (item["drive"] != "~", -item["free"]))
    return disks


def best_drive(disks: list[dict[str, Any]] | None = None) -> str:
    disks = local_disks() if disks is None else disks
    if not disks:
        return ""
    return max(disks, key=lambda item: item["free"])["drive"]


def normalize_drive(value: str) -> str:
    """Validate a disk label: ``D:`` on Windows, ``~`` / ``/mnt/Games`` on Unix."""
    from .minecraft import IS_WINDOWS

    drive = str(value or "").strip().rstrip("\\/") if IS_WINDOWS else str(value or "").strip().rstrip("/")
    if IS_WINDOWS:
        drive = drive.upper()
        if len(drive) == 1:
            drive += ":"
        if not _DRIVE_RE.fullmatch(drive):
            raise ValueError("Некорректная буква диска.")
        return drive
    if drive in ("", "~"):
        return "~"
    if not _POSIX_MOUNT_RE.fullmatch(drive):
        raise ValueError("Некорректный путь раздела.")
    return drive


def data_root_for_drive(drive: str) -> Path:
    """``D:`` -> ``D:\\NOVA-Minecraft``; on Unix the folder sits on the volume."""
    from .config import POSIX_GAME_DIR_NAME
    from .minecraft import IS_WINDOWS

    label = normalize_drive(drive)
    if IS_WINDOWS:
        return Path(f"{label}\\NOVA-Minecraft")
    if label == "~":
        return Path(os.path.expanduser("~")) / POSIX_GAME_DIR_NAME
    return Path(label) / "NOVA-Minecraft"


# ---------------------------------------------------------------------------
# Filesystem helpers (junction-aware: a link is removed, its data never walked)
# ---------------------------------------------------------------------------


def _children(path: Path) -> list[Path]:
    try:
        with os.scandir(str(path)) as entries:
            return [Path(entry.path) for entry in entries]
    except OSError:
        logger.debug("Не удалось прочитать %s", path, exc_info=True)
        return []


def _walk_files(root: Path):
    for child in _children(root):
        if is_reparse_point(child):
            continue
        if child.is_dir():
            yield from _walk_files(child)
        else:
            yield child


def _walk_dirs(root: Path):
    for child in _children(root):
        if is_reparse_point(child) or not child.is_dir():
            continue
        yield child
        yield from _walk_dirs(child)


def entry_stats(path: Path) -> tuple[int, int]:
    """(regular file count, total bytes) without walking junctions."""
    if is_reparse_point(path):
        return 0, 0
    try:
        if path.is_file():
            return 1, path.stat().st_size
    except OSError:
        return 0, 0
    files = size = 0
    for child in _walk_files(path):
        try:
            files += 1
            size += child.stat().st_size
        except OSError:
            pass
    return files, size


def _copy_file(src: Path, dst: Path) -> None:
    if dst.exists():
        try:
            if dst.is_file() and dst.stat().st_size == src.stat().st_size:
                return
        except OSError:
            pass
        raise RuntimeError(f"На новом диске уже есть файл {dst}")
    ensure_plain_dir(dst.parent)
    shutil.copy2(src, dst)


def _copy_tree(src: Path, dst: Path) -> None:
    if is_reparse_point(src):
        return
    if src.is_file():
        _copy_file(src, dst)
        return
    ensure_plain_dir(dst)
    for child in _children(src):
        if is_reparse_point(child):
            continue
        target = dst / child.name
        if child.is_dir():
            _copy_tree(child, target)
        else:
            _copy_file(child, target)


def _verify_into(src: Path, dst: Path) -> None:
    if src.is_dir():
        for directory in _walk_dirs(src):
            target = dst / directory.relative_to(src)
            if not target.is_dir():
                raise RuntimeError(f"Папка не скопирована: {target}")
        for child in _walk_files(src):
            target = dst / child.relative_to(src)
            try:
                if not target.is_file() or target.stat().st_size != child.stat().st_size:
                    raise RuntimeError(f"Файл не скопирован: {target}")
            except OSError as exc:
                raise RuntimeError(f"Файл не скопирован: {target}") from exc
    else:
        if not dst.is_file() or dst.stat().st_size != src.stat().st_size:
            raise RuntimeError(f"Файл не скопирован: {dst}")


def _remove_path(path: Path) -> None:
    if is_reparse_point(path):
        remove_reparse_point(path)
        return
    if path.is_file() or path.is_symlink():
        path.unlink()
        return
    for child in _children(path):
        _remove_path(child)
    path.rmdir()


def _within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (OSError, ValueError):
        return False


def copy_game_data(
    old_root: Path, new_root: Path, on_status: StatusFn | None = None
) -> dict[str, Any]:
    """Copy every real entry of *old_root* into *new_root* and verify it.

    Junctions are skipped: their target data is copied separately and the
    links are recreated by the launcher after the paths change.
    """
    status = on_status or (lambda text: None)
    old_root = Path(old_root)
    new_root = Path(new_root)
    if not old_root.is_dir():
        raise RuntimeError("Текущая папка игры не найдена.")
    if old_root.anchor == str(old_root):
        raise RuntimeError("Нельзя переносить данные с корня диска.")
    if old_root.resolve() == new_root.resolve():
        return {"entries": [], "links": [], "files": 0, "bytes": 0}
    if _within(new_root, old_root) or _within(old_root, new_root):
        raise RuntimeError("Новая папка не должна находиться внутри старой.")

    entries: list[str] = []
    links: list[str] = []
    plan: list[tuple[Path, int, int]] = []
    total_files = total_bytes = 0
    for child in _children(old_root):
        if is_reparse_point(child):
            links.append(child.name)
            continue
        files, size = entry_stats(child)
        plan.append((child, files, size))
        entries.append(child.name)
        total_files += files
        total_bytes += size

    try:
        free = shutil.disk_usage(new_root.anchor or new_root).free
    except OSError:
        free = 0
    if total_bytes + _MARGIN_BYTES > free:
        raise RuntimeError(
            f"На выбранном диске недостаточно места: нужно {_human(total_bytes)}, "
            f"свободно {_human(free)}."
        )

    ensure_plain_dir(new_root)
    copied_files = copied_bytes = 0
    for child, files, size in plan:
        status(f"Перенос: {child.name}…")
        target = new_root / child.name
        if target.exists():
            raise RuntimeError(f"На новом диске уже есть папка {target}")
        _copy_tree(child, target)
        _verify_into(child, target)
        copied_files += files
        copied_bytes += size
    status("Проверка перенесённых файлов завершена")
    return {
        "entries": entries,
        "links": links,
        "files": copied_files,
        "bytes": copied_bytes,
    }


def remove_migrated(old_root: Path, plan: dict[str, Any]) -> list[str]:
    """Delete the old copies after the config points at the new location."""
    old_root = Path(old_root)
    warnings: list[str] = []
    for name in plan.get("links") or []:
        if not remove_reparse_point(old_root / str(name)):
            warnings.append(str(name))
    for name in plan.get("entries") or []:
        target = old_root / str(name)
        if not target.exists():
            continue
        try:
            _remove_path(target)
        except OSError:
            logger.warning("Не удалось удалить %s со старого диска", target, exc_info=True)
            warnings.append(str(name))
    try:
        if not _children(old_root):
            old_root.rmdir()
    except OSError:
        logger.debug("Старая папка игры не удалена: %s", old_root, exc_info=True)
    return warnings
