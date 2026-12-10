"""Safe pythonnet / WebView bootstrap for NOVA Launcher (Windows, PyInstaller).

MUST be imported and initialised at the very top of main.py, BEFORE anything
imports ``webview`` or ``clr``.

Problem solved
--------------
When the launcher is unpacked into a folder with non-ASCII characters
(``D:\\Пользователи\\...``, Russian Desktop), pythonnet fails with::

    RuntimeError: Failed to resolve Python.Runtime.Loader.Initialize from
    ...\\_internal\\pythonnet\\runtime\\Python.Runtime.dll

What we do:
1. Convert python3XX.dll and pythonnet\\runtime to 8.3 short (ASCII) paths with
   ``GetShortPathNameW``.
2. If 8.3 names are disabled on the volume and the path is still non-ASCII,
   copy the minimal runtime (pythonnet + python3XX.dll) into a clean Latin
   folder (``%LOCALAPPDATA%\\NOVA-Launcher\\runtime`` or a fallback) and point
   PYTHONNET_PYDLL and ``pythonnet`` (its ``__file__``, from which
   ``Python.Runtime.dll`` is resolved) to it.
3. Show a clear dialog when .NET Framework 4.8 is missing.
"""

from __future__ import annotations

import ctypes
import hashlib
import os
import shutil
import sys
from pathlib import Path

_IS_WIN = os.name == "nt"
_TITLE = "NOVA Launcher"
NET48_RELEASE = 528040
NET48_URL = "https://dotnet.microsoft.com/download/dotnet-framework/net48"


# ----------------------------------------------------------------- helpers
def _is_ascii(value) -> bool:
    try:
        str(value).encode("ascii")
        return True
    except UnicodeEncodeError:
        return False


def _log(message: str) -> None:
    try:
        base = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
        with open(base / "bootstrap.log", "a", encoding="utf-8") as handle:
            handle.write(message + "\n")
    except Exception:
        pass


def _message_box(text: str, flags: int = 0x40) -> int:
    if not _IS_WIN:
        print(text, file=sys.stderr)
        return 0
    try:
        return int(ctypes.windll.user32.MessageBoxW(None, text, _TITLE, flags))
    except Exception:
        return 0


def short_path(path) -> str:
    """Return the 8.3 short path (or the original one if unavailable)."""
    text = str(path)
    if not _IS_WIN or _is_ascii(text):
        return text
    try:
        fn = ctypes.windll.kernel32.GetShortPathNameW
        fn.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint]
        fn.restype = ctypes.c_uint
        buf = ctypes.create_unicode_buffer(32768)
        size = fn(text, buf, len(buf))
        if 0 < size < len(buf):
            return buf.value
    except Exception as exc:  # pragma: no cover
        _log(f"GetShortPathNameW failed: {exc!r}")
    return text


def _unblock(root: Path) -> None:
    """Remove the Mark-of-the-Web (Zone.Identifier) from downloaded DLLs."""
    try:
        files = [root] if root.is_file() else [p for p in root.rglob("*") if p.is_file()]
        for item in files:
            if item.suffix.lower() in (".dll", ".pyd", ".exe"):
                try:
                    os.remove(str(item) + ":Zone.Identifier")
                except OSError:
                    pass
    except Exception:
        pass


# ------------------------------------------------------------------ .NET
def dotnet_release() -> int:
    if not _IS_WIN:
        return NET48_RELEASE
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full",
        ) as key:
            return int(winreg.QueryValueEx(key, "Release")[0])
    except OSError:
        return 0


def _check_dotnet() -> bool:
    release = dotnet_release()
    if release >= NET48_RELEASE:
        return True
    state = "не найден" if release == 0 else "устарел (нужна версия 4.8 или новее)"
    answer = _message_box(
        "Для работы окна NOVA Launcher нужен Microsoft .NET Framework 4.8.\n"
        f"На этом компьютере он {state}.\n\n"
        "Да — открыть страницу загрузки и закрыть лаунчер.\n"
        "Нет — всё равно попробовать запустить.\n\n"
        "После установки .NET Framework 4.8 перезагрузите Windows и запустите лаунчер снова.\n"
        "(Если у вас Windows 10/11 с обновлениями, обычно он уже установлен.)",
        0x24,  # MB_YESNO | MB_ICONWARNING
    )
    if answer == 6:  # IDYES
        try:
            os.startfile(NET48_URL)  # type: ignore[attr-defined]
        except Exception:
            pass
        return False
    return True


# -------------------------------------------------------- latin runtime copy
def _runtime_candidates() -> list[Path]:
    result: list[Path] = []
    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        result.append(Path(local) / "NOVA-Launcher" / "runtime")
        result.append(Path(short_path(local)) / "NOVA-Launcher" / "runtime")
    for env in ("PROGRAMDATA", "PUBLIC"):
        value = os.environ.get(env, "")
        if value:
            result.append(Path(value) / "NOVA-Launcher" / "runtime")
    drive = os.environ.get("SYSTEMDRIVE", "C:")
    result.append(Path(drive + "\\") / "NOVA-Launcher-runtime")
    return result


def _writable_latin_runtime() -> Path | None:
    for candidate in _runtime_candidates():
        if not _is_ascii(candidate):
            continue
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            probe = candidate / ".write-test"
            probe.write_text("ok", encoding="ascii")
            probe.unlink()
            return candidate
        except OSError:
            continue
    return None


def _stamp(pythonnet_dir: Path, pydll: Path) -> str:
    digest = hashlib.sha1()
    for item in (pythonnet_dir / "runtime" / "Python.Runtime.dll", pydll):
        try:
            stat = item.stat()
            digest.update(f"{item.name}:{stat.st_size}:{int(stat.st_mtime)}".encode("ascii", "replace"))
        except OSError:
            digest.update(b"missing")
    return digest.hexdigest()


def _copy_runtime(pythonnet_dir: Path, pydll: Path) -> tuple[Path, Path] | None:
    target = _writable_latin_runtime()
    if target is None:
        return None
    stamp_file = target / ".stamp"
    stamp = _stamp(pythonnet_dir, pydll)
    dst_pynet = target / "pythonnet"
    dst_dll = target / pydll.name
    try:
        current = stamp_file.read_text(encoding="ascii").strip() if stamp_file.is_file() else ""
    except OSError:
        current = ""
    if current != stamp or not dst_dll.is_file() or not (dst_pynet / "runtime" / "Python.Runtime.dll").is_file():
        try:
            shutil.copytree(pythonnet_dir, dst_pynet, dirs_exist_ok=True)
            if pydll.is_file():
                shutil.copy2(pydll, dst_dll)
            stamp_file.write_text(stamp, encoding="ascii")
        except Exception as exc:
            # A previous copy may be locked by a running instance: reuse it.
            _log(f"runtime copy problem: {exc!r}")
            if not (dst_pynet / "runtime" / "Python.Runtime.dll").is_file():
                return None
    _unblock(target)
    return dst_pynet, dst_dll


# ------------------------------------------------------------------ main
def _apply(pythonnet_dir: str, pydll: str) -> bool:
    if pydll and os.path.isfile(pydll):
        os.environ["PYTHONNET_PYDLL"] = pydll
    import pythonnet

    # pythonnet.load() resolves "<dir of __file__>\\runtime\\Python.Runtime.dll".
    pythonnet.__file__ = str(Path(pythonnet_dir) / "__init__.py")
    _log(f"pythonnet dir -> {pythonnet_dir}; PYTHONNET_PYDLL -> {pydll}")
    try:
        import clr  # noqa: F401  (loads the .NET runtime)
    except Exception as exc:
        _log(f"import clr failed: {exc!r}")
        _message_box(
            "Не удалось запустить компонент .NET (pythonnet).\n\n"
            f"{type(exc).__name__}: {exc}\n\n"
            "Что сделать:\n"
            "1) Установите Microsoft .NET Framework 4.8 и перезагрузите Windows.\n"
            "2) Распакуйте лаунчер в папку без русских букв, например C:\\NOVA-Launcher.\n"
            "3) Правой кнопкой по zip-архиву → «Свойства» → «Разблокировать», затем распакуйте заново.",
            0x10,
        )
        return False
    return True


def _prepare_pythonnet_paths() -> bool:
    base = getattr(sys, "_MEIPASS", None)
    if not base:
        return True  # running from source: nothing to do
    base_path = Path(base)
    pydll = base_path / f"python{sys.version_info.major}{sys.version_info.minor}.dll"
    pynet = base_path / "pythonnet"
    if not pynet.is_dir():
        return True
    _unblock(pynet)
    _unblock(pydll)
    if _is_ascii(base_path):
        return True

    # 1) short 8.3 names
    short_dll = short_path(pydll)
    short_pynet = short_path(pynet)
    if _is_ascii(short_dll) and _is_ascii(short_pynet):
        return _apply(short_pynet, short_dll)

    # 2) copy to a clean latin folder
    copied = _copy_runtime(pynet, pydll)
    if copied is not None:
        return _apply(str(copied[0]), str(copied[1]))

    _message_box(
        "Лаунчер находится в папке с русскими буквами, а создать резервную копию\n"
        "рантайма в латинской папке не удалось.\n\n"
        "Переместите папку NOVA-Launcher в путь без русских букв, например C:\\NOVA-Launcher.",
        0x10,
    )
    return False


def init_runtime() -> bool:
    """Call first in main.py.  Returns False when the app must not continue."""
    if not _IS_WIN or "--tk" in sys.argv:
        return True
    try:
        if not _check_dotnet():
            return False
    except Exception as exc:
        _log(f"dotnet check failed: {exc!r}")
    try:
        return _prepare_pythonnet_paths()
    except Exception as exc:
        _log(f"bootstrap failed (ignored): {exc!r}")
        return True


def describe_runtime_error(exc: BaseException) -> str:
    text = f"{type(exc).__name__}: {exc}"
    if any(key in text for key in ("Python.Runtime", "pythonnet", "clr_loader", "Failed to resolve", "No module named 'clr'")):
        return (
            "\n\nПохоже на проблему .NET / pythonnet:\n"
            "• установите .NET Framework 4.8 и перезагрузите Windows;\n"
            "• распакуйте лаунчер в папку без русских букв (например C:\\NOVA-Launcher);\n"
            "• разблокируйте zip-файл (Свойства → Разблокировать) перед распаковкой."
        )
    return ""
