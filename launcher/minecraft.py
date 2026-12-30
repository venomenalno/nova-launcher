"""Cross-platform process primitives shared by every launcher module.

One source of truth for the three OS families (Windows / Linux / macOS):
which Java binary to use, how to hide console windows, how to make a
downloaded executable runnable, how to stop a process and how to reveal a
file in the user's default application.  Every other module imports these
helpers instead of duplicating ``os.name == "nt"`` branches.
"""

from __future__ import annotations

import io
import logging
import os
import platform
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path

logger = logging.getLogger("nova.minecraft")

IS_WINDOWS = os.name == "nt"
IS_MACOS = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")


def current_platform() -> str:
    """Normalized OS id used across configs, tunnels and the web UI."""
    if IS_WINDOWS:
        return "windows"
    if IS_MACOS:
        return "macos"
    return "linux"


def machine_arch() -> str:
    """Normalized CPU architecture: ``x86_64`` or ``aarch64``."""
    raw = (platform.machine() or "").lower()
    if raw in ("amd64", "x86_64", "x64"):
        return "x86_64"
    if raw in ("arm64", "aarch64"):
        return "aarch64"
    return raw or "x86_64"


# --------------------------------------------------------------------- java

def java_names() -> tuple[str, ...]:
    """Java executables to prefer on the current OS.

    Windows has ``javaw.exe`` (no console window) and ``java.exe``; every
    Unix-like system ships a single ``java`` launcher.
    """
    if IS_WINDOWS:
        return ("javaw.exe", "java.exe")
    return ("java",)


def find_system_java() -> str:
    """Locate a ``java``/``javaw`` installed on the system PATH (or None)."""
    for name in java_names():
        found = shutil.which(name)
        if found:
            return found
    return ""


def creation_flags() -> int:
    """``CREATE_NO_WINDOW`` for child processes on Windows, 0 elsewhere."""
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if IS_WINDOWS else 0


# --------------------------------------------------------------- executables

def make_executable(path: Path | str) -> None:
    """Grant ``0o755`` to a freshly downloaded binary on Unix systems."""
    if IS_WINDOWS:
        return
    try:
        os.chmod(str(path), 0o755)
        logger.info("Права на запуск выданы: %s", path)
    except OSError:
        logger.debug("Не удалось выставить права на %s", path, exc_info=True)


def chmod_runtime_tree(runtime_dir: Path | str) -> int:
    """Make every ``bin/`` executable of an unpacked JRE runnable.

    tar extraction of Mojang runtimes can drop the execute bit when the
    archive was produced on Windows.  Returns how many files were touched.
    """
    if IS_WINDOWS:
        return 0
    fixed = 0
    root = Path(runtime_dir)
    try:
        bins = [p for p in root.rglob("bin") if p.is_dir()]
    except OSError:
        return 0
    for bin_dir in bins:
        try:
            for child in bin_dir.iterdir():
                if child.is_file():
                    make_executable(child)
                    fixed += 1
        except OSError:
            logger.debug("Не удалось пройти %s", bin_dir, exc_info=True)
    return fixed


# ----------------------------------------------------------------- processes

def stop_process(
    process: subprocess.Popen | None,
    grace: float = 5.0,
    stdin_command: str = "",
) -> None:
    """Stop a child process on every OS: optional stdin command, terminate, kill."""
    if process is None:
        return
    if process.poll() is not None:
        return
    if stdin_command:
        # A Minecraft server stops gracefully when "stop" reaches its stdin,
        # so the world is saved instead of being forced to recover next boot.
        try:
            if process.stdin:
                data = stdin_command if stdin_command.endswith("\n") else stdin_command + "\n"
                stream = process.stdin
                try:
                    stream.write(data.encode("utf-8"))  # binary pipe (default Popen)
                except TypeError:
                    stream.write(data)  # text-mode pipe
                stream.flush()
        except (OSError, ValueError):
            logger.debug("Не удалось отправить '%s' в stdin процесса", stdin_command, exc_info=True)
        try:
            process.wait(timeout=grace)
            return
        except subprocess.TimeoutExpired:
            pass
    try:
        process.terminate()
    except OSError:
        logger.debug("terminate() не сработал", exc_info=True)
    try:
        process.wait(timeout=grace)
        return
    except subprocess.TimeoutExpired:
        pass
    try:
        process.kill()
        process.wait(timeout=grace)
    except (OSError, subprocess.TimeoutExpired):
        logger.warning("Процесс %s не остановлен полностью", getattr(process, "pid", "?"))


# ------------------------------------------------------------- shell helpers

def open_path(target: Path | str) -> None:
    """Reveal a file or folder in the OS default handler (startfile/open/xdg-open)."""
    path = str(Path(target))
    if IS_WINDOWS:
        os.startfile(path)  # type: ignore[attr-defined]
        return
    opener = "open" if IS_MACOS else "xdg-open"
    if shutil.which(opener):
        subprocess.Popen([opener, path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return
    raise OSError(f"Не найден способ открыть папку ({opener} отсутствует в PATH)")


def open_url(url: str) -> None:
    try:
        webbrowser.open(url)
    except Exception:
        logger.debug("Не удалось открыть ссылку %s", url, exc_info=True)


def home_dir() -> Path:
    return Path(os.path.expanduser("~"))


# ------------------------------------------------------- mod java requirements

def _java_major_from_meta(meta: object) -> int:
    import re

    depends = meta.get("depends") if isinstance(meta, dict) else None
    if not isinstance(depends, dict):
        return 0
    entry = depends.get("java")
    values = entry if isinstance(entry, list) else [entry]
    required = 0
    for value in values:
        match = re.search(r">=\s*(\d+)", str(value or ""))
        if match:
            required = max(required, int(match.group(1)))
    return required


def java_major_required_by_mods(mods_dir: Path | str) -> int:
    """Highest Java feature version requested by Fabric mods in a mods folder.

    Optimizers such as c2me declare ``"java": ">=22"`` in fabric.mod.json —
    sometimes only in a jar nested under META-INF/jars.  Starting them on the
    stock Java 21 runtime aborts with "Incompatible mods found".
    """
    import json
    import zipfile

    required = 0
    try:
        jars = sorted(Path(mods_dir).glob("*.jar"))
    except OSError:
        return 0
    for jar in jars:
        try:
            with zipfile.ZipFile(jar) as archive:
                candidates = ["fabric.mod.json"]
                candidates += [name for name in archive.namelist() if name.startswith("META-INF/jars/") and name.endswith(".jar")]
                for name in candidates:
                    if name == "fabric.mod.json":
                        try:
                            raw = archive.read(name)
                        except KeyError:
                            continue
                        try:
                            required = max(required, _java_major_from_meta(json.loads(raw.decode("utf-8", "replace"))))
                        except ValueError:
                            continue
                    else:
                        try:
                            nested = archive.read(name)
                        except KeyError:
                            continue
                        try:
                            with zipfile.ZipFile(io.BytesIO(nested)) as inner:
                                meta = json.loads(inner.read("fabric.mod.json").decode("utf-8", "replace"))
                        except (KeyError, ValueError, zipfile.BadZipFile):
                            continue
                        required = max(required, _java_major_from_meta(meta))
        except (OSError, zipfile.BadZipFile):
            continue
    return required
