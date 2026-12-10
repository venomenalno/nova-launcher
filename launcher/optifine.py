"""OptiFine: список сборок через BMCLAPI и автоматическая установка официальным установщиком."""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import threading
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable

from .config import TEMP_DIR

logger = logging.getLogger("nova.optifine")

BMCL_BASE = "https://bmclapi2.bangbang93.com"
OFFICIAL_BASE = "https://optifine.net"
_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)
_CACHE_TTL = 24 * 3600
_LIST_TIMEOUT = 25
_INSTALL_TIMEOUT = 900

_cache_lock = threading.Lock()
_cache: dict[str, Any] = {"fetched_at": 0.0, "entries": []}


def _cache_file() -> Path:
    return TEMP_DIR / "optifine_versions.json"


def _request(url: str, timeout: float = _LIST_TIMEOUT) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def _entry(mc_version: str, type_name: str, patch: str, filename: str) -> dict[str, Any] | None:
    mc_version = (mc_version or "").strip()
    type_name = (type_name or "").strip()
    patch = (patch or "").strip()
    if not mc_version or not type_name or not patch:
        return None
    if not filename:
        filename = f"OptiFine_{mc_version}_{type_name}_{patch}.jar"
    label = f"{type_name.replace('_', ' ')} {patch}".strip()
    return {
        "id": f"{mc_version}_{type_name}_{patch}",
        "mc_version": mc_version,
        "type": type_name,
        "patch": patch,
        "label": label,
        "filename": filename,
        "preview": "pre" in patch.lower() or filename.lower().startswith("preview_"),
        "download": f"{BMCL_BASE}/optifine/{urllib.parse.quote(mc_version)}/"
        f"{urllib.parse.quote(type_name)}/{urllib.parse.quote(patch)}",
        "fallback": f"{OFFICIAL_BASE}/download?f={urllib.parse.quote(filename)}",
    }


def _sort_key(entry: dict[str, Any]) -> tuple[str, int, int]:
    tail = f"{entry.get('type', '')}_{entry.get('patch', '')}".upper()
    match = re.search(r"([A-Z])(\d+)", tail)
    letter = match.group(1) if match else "A"
    number = int(match.group(2)) if match else 0
    pre = re.search(r"PRE(\d+)", tail)
    return letter, number, int(pre.group(1)) if pre else 999


def _from_bmcl(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, list):
        return []
    entries: list[dict[str, Any]] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        entry = _entry(
            str(item.get("mcversion") or ""),
            str(item.get("type") or ""),
            str(item.get("patch") or ""),
            str(item.get("filename") or ""),
        )
        if entry:
            entries.append(entry)
    return entries


def _from_official_site(html: str) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    seen: set[str] = set()
    pattern = re.compile(
        r"((?:preview_)?OptiFine_([0-9][0-9A-Za-z.]*)_(?:HD_U_)?([A-Z][0-9]+(?:_pre[0-9]+)?)\.jar)"
    )
    for match in pattern.finditer(html):
        filename, mc_version, tail = match.group(1), match.group(2), match.group(3)
        if "_pre" in tail:
            edition, number = tail.split("_pre", 1)
            type_name, patch = f"HD_U_{edition}", f"pre{number}"
        else:
            type_name, patch = "HD_U", tail
        key = f"{mc_version}|{type_name}|{patch}"
        if key in seen:
            continue
        seen.add(key)
        entry = _entry(mc_version, type_name, patch, filename)
        if entry:
            entries.append(entry)
    return entries


def _load_cache() -> list[dict[str, Any]]:
    global _cache
    if _cache["entries"]:
        return _cache["entries"]
    try:
        raw = json.loads(_cache_file().read_text(encoding="utf-8"))
        entries = [item for item in raw.get("entries", []) if isinstance(item, dict)]
        if entries:
            _cache = {
                "fetched_at": float(raw.get("fetched_at") or 0.0),
                "entries": entries,
            }
    except (OSError, ValueError, TypeError):
        pass
    return _cache["entries"]


def refresh(force: bool = False) -> list[dict[str, Any]]:
    """Загружает список OptiFine: BMCLAPI, при недоступности — сайт optifine.net, затем кэш."""
    with _cache_lock:
        cached = _load_cache()
        fresh = cached and (time.time() - float(_cache.get("fetched_at") or 0.0)) < _CACHE_TTL
        if fresh and not force:
            return cached
        for loader in (
            lambda: _from_bmcl(json.loads(_request(f"{BMCL_BASE}/optifine/versionList").decode("utf-8"))),
            lambda: _from_official_site(_request(f"{OFFICIAL_BASE}/downloads").decode("utf-8", "replace")),
        ):
            try:
                entries = loader()
            except Exception:
                logger.debug("Список OptiFine недоступен", exc_info=True)
                continue
            if entries:
                _cache["entries"] = entries
                _cache["fetched_at"] = time.time()
                try:
                    TEMP_DIR.mkdir(parents=True, exist_ok=True)
                    _cache_file().write_text(
                        json.dumps(
                            {"fetched_at": _cache["fetched_at"], "entries": entries},
                            ensure_ascii=False,
                        ),
                        encoding="utf-8",
                    )
                except OSError:
                    logger.debug("Кэш OptiFine не сохранён", exc_info=True)
                return entries
        if cached:
            logger.warning("Использую устаревший кэш списка OptiFine")
            return cached
        raise RuntimeError(
            "Не удалось получить список версий OptiFine. Проверьте интернет и попробуйте ещё раз."
        )


def versions_for(mc_version: str, force: bool = False) -> list[dict[str, Any]]:
    mc_version = (mc_version or "").strip()
    if not mc_version:
        return []
    entries = [item for item in refresh(force=force) if item.get("mc_version") == mc_version]
    entries.sort(key=_sort_key, reverse=True)
    return entries


def resolve(mc_version: str, wanted: str = "") -> dict[str, Any]:
    """Ищет нужную сборку OptiFine; без wanted возвращает последнюю стабильную."""
    entries = versions_for(mc_version)
    if not entries:
        raise RuntimeError(f"OptiFine не найден для Minecraft {mc_version}.")
    wanted = (wanted or "").strip()
    if wanted:
        lowered = wanted.lower()
        for entry in entries:
            if lowered in {
                str(entry.get("id", "")).lower(),
                str(entry.get("label", "")).lower(),
                str(entry.get("filename", "")).lower(),
            }:
                return entry
        for entry in entries:
            if lowered == str(entry.get("patch", "")).lower():
                return entry
    stable = [entry for entry in entries if not entry.get("preview")]
    return (stable or entries)[0]


def _appdata_root(game_dir: Path) -> tuple[Path, Path, bool]:
    """Корень APPDATA, в котором .minecraft указывает на нужную папку игры.

    Windows: junction ``mklink /J``.  Linux/macOS: симлинк + перенаправление
    HOME установщика (Java-установщик OptiFine берёт ~/.minecraft на Unix).
    """
    from .minecraft import IS_WINDOWS, creation_flags

    if game_dir.name.lower() == ".minecraft":
        return game_dir.parent, game_dir, False
    root = TEMP_DIR / f"optifine-{uuid.uuid4().hex[:8]}"
    root.mkdir(parents=True, exist_ok=True)
    link = root / ".minecraft"
    if IS_WINDOWS:
        completed = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(game_dir)],
            capture_output=True,
            text=True,
            creationflags=creation_flags(),
        )
        ok = completed.returncode == 0 and os.path.isjunction(link)
        detail = (completed.stderr or completed.stdout or "").strip()
    else:
        try:
            os.symlink(str(game_dir), str(link))
            completed = None
            ok = link.is_symlink()
            detail = ""
        except OSError as exc:
            completed = None
            ok = False
            detail = str(exc)
    if not ok:
        raise RuntimeError(
            "Не удалось подготовить папку для установщика OptiFine: " + detail
        )
    return root, link, True


def _cleanup(root: Path, link: Path, linked: bool) -> None:
    try:
        if linked and (link.is_symlink() or (os.path.isjunction(link) if hasattr(os.path, "isjunction") else False)):
            link.unlink()
        root.rmdir()
    except OSError:
        logger.debug("Не удалён временный корень OptiFine %s", root, exc_info=True)


def download_installer(entry: dict[str, Any], dest_dir: Path) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    filename = str(entry.get("filename") or "OptiFine.jar")
    if not filename.lower().endswith(".jar"):
        filename += ".jar"
    target = dest_dir / filename
    last_error: Exception | None = None
    for url in (entry.get("download"), entry.get("fallback")):
        if not url:
            continue
        try:
            data = _request(str(url), timeout=180)
        except Exception as exc:
            last_error = exc
            logger.warning("Зеркало OptiFine не ответило: %s", url)
            continue
        if len(data) < 512_000 or data[:2] != b"PK":
            last_error = RuntimeError(f"{url}: получен не архив установщика")
            continue
        target.write_bytes(data)
        return target
    raise RuntimeError(f"Не удалось скачать установщик OptiFine: {last_error}")


def install(
    game_dir: Path,
    java_path: str,
    entry: dict[str, Any],
    jar: Path,
    on_status: Callable[[str], None] | None = None,
) -> str:
    """Запускает официальный установщик OptiFine в режиме без интерфейса."""
    game_dir = Path(game_dir)
    (game_dir / "versions").mkdir(parents=True, exist_ok=True)
    (game_dir / "libraries").mkdir(parents=True, exist_ok=True)
    root, link, linked = _appdata_root(game_dir)
    env = dict(os.environ)
    env["APPDATA"] = str(root)
    from .minecraft import IS_WINDOWS, creation_flags

    if not IS_WINDOWS:
        # The Unix OptiFine installer resolves ~/.minecraft through HOME.
        env["HOME"] = str(root)
    created: set[str] = set()
    if (game_dir / "versions").is_dir():
        created = {child.name for child in (game_dir / "versions").iterdir() if child.is_dir()}
    installed_id = ""
    patched = 0
    try:
        process = subprocess.Popen(
            [
                java_path,
                "-Djava.awt.headless=true",
                "-cp",
                str(jar),
                "optifine.Installer",
            ],
            cwd=str(game_dir),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creation_flags(),
        )
        assert process.stdout is not None
        started = time.time()
        for line in process.stdout:
            text = line.strip()
            if not text:
                continue
            if time.time() - started > _INSTALL_TIMEOUT:
                process.kill()
                raise RuntimeError("Установка OptiFine слишком долгая — прервано.")
            logger.info("OptiFine installer: %s", text)
            if text.startswith("Minecraft_OptiFine Version:"):
                installed_id = text.split(":", 1)[1].strip()
            elif text.startswith("Mod:") or text.startswith("Same:"):
                patched += 1
                if on_status and patched % 150 == 0:
                    on_status(f"OptiFine: применено классов {patched}")
            elif text.startswith("Dest:") and on_status:
                on_status("OptiFine: копирование библиотек…")
        code = process.wait(timeout=120)
        if code != 0 and not installed_id:
            raise RuntimeError(f"Установщик OptiFine завершился с кодом {code}. Подробности в launcher.log.")
    finally:
        _cleanup(root, link, linked)

    if not installed_id:
        new_dirs = {
            child.name
            for child in (game_dir / "versions").iterdir()
            if child.is_dir() and child.name not in created
        }
        optifine_dirs = [name for name in new_dirs if "optifine" in name.lower()]
        installed_id = (optifine_dirs or sorted(new_dirs))[0] if (optifine_dirs or new_dirs) else ""
    if not installed_id or not (game_dir / "versions" / installed_id / f"{installed_id}.json").is_file():
        raise RuntimeError(
            "Установщик OptiFine не создал профиль. Убедитесь, что базовая версия Minecraft установлена."
        )
    return installed_id
