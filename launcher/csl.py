"""CustomSkinLoader auto-install + local ExtraList config.

Why: Mojang's session server only serves skins for licensed accounts, so an
offline nickname shows Steve/Alex on public servers.  CustomSkinLoader is a
client-side mod (Fabric / Forge / NeoForge / Quilt) that loads the skin on the
client from local files, so the applied skin is shown in single player and on
any public or local server.

What this module does right before every launch of a modded profile:
1. downloads the latest compatible CustomSkinLoader jar from Modrinth into
   <game>/mods (once);
2. writes <game>/CustomSkinLoader/LocalSkin/skins/<nickname>.png with the
   currently applied skin (downloaded from Mojang by catalog nickname, cached);
3. writes <game>/CustomSkinLoader/ExtraList/nova_localskin.json (a Legacy
   "LocalSkin" loader entry) and, if missing, a CustomSkinLoader.json whose
   load list starts with that local entry.

The hook never breaks a launch: every failure is logged and ignored.
Disable with "csl_enabled": false in config.json.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests

from .config import CONFIG_FILE, EXE_DIR, ensure_plain_dir

logger = logging.getLogger("nova.csl")

MODRINTH_API = "https://api.modrinth.com/v2"
PROJECT = "customskinloader"
USER_AGENT = "NOVA-Launcher/1.0"
SKIN_CACHE = EXE_DIR / "skins_cache"
SKIN_CACHE_TTL = 7 * 24 * 3600

LOCAL_ENTRY_NAME = "NOVA-LocalSkin"


# ---------------------------------------------------------------- detection
def detect_loader(version_id: str) -> str:
    low = (version_id or "").lower()
    for key in ("neoforge", "quilt", "fabric", "forge"):
        if key in low:
            return key
    return "vanilla"


def base_mc_version(mc_dir: Path, version_id: str) -> str:
    try:
        path = mc_dir / "versions" / version_id / f"{version_id}.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        return str(data.get("inheritsFrom") or data.get("id") or version_id)
    except Exception:
        return version_id


def _read_config() -> dict[str, Any]:
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


# ---------------------------------------------------------------- mod jar
def _has_mod(mods_dir: Path) -> bool:
    try:
        return any("customskinloader" in p.name.lower() for p in mods_dir.glob("*.jar"))
    except OSError:
        return False


def _download_mod(mods_dir: Path, loader: str, mc_version: str) -> Path | None:
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    loaders = ["quilt", "fabric"] if loader == "quilt" else [loader]
    for item in loaders:
        response = requests.get(
            f"{MODRINTH_API}/project/{PROJECT}/version",
            params={"loaders": json.dumps([item]), "game_versions": json.dumps([mc_version])},
            headers=headers,
            timeout=15,
        )
        response.raise_for_status()
        versions = response.json() or []
        if not versions:
            continue
        versions.sort(
            key=lambda v: (v.get("version_type") == "release", v.get("date_published", "")),
            reverse=True,
        )
        files = versions[0].get("files") or []
        if not files:
            continue
        info = next((f for f in files if f.get("primary")), files[0])
        target = mods_dir / info["filename"]
        if not ensure_plain_dir(mods_dir):
            return None
        tmp = target.with_suffix(".jar.part")
        digest = hashlib.sha1()
        with requests.get(info["url"], headers=headers, timeout=(15, 60), stream=True) as stream:
            stream.raise_for_status()
            with open(tmp, "wb") as handle:
                for chunk in stream.iter_content(65536):
                    handle.write(chunk)
                    digest.update(chunk)
        expected = (info.get("hashes") or {}).get("sha1")
        if expected and expected.lower() != digest.hexdigest():
            tmp.unlink(missing_ok=True)
            raise RuntimeError("CustomSkinLoader: контрольная сумма не совпала")
        tmp.replace(target)
        logger.info("CustomSkinLoader установлен: %s", target.name)
        return target
    logger.warning("CustomSkinLoader не найден для %s / %s", loader, mc_version)
    return None


# ---------------------------------------------------------------- skin PNG
def _fetch_skin_png(nickname: str) -> tuple[bytes, str] | None:
    """Return (png, model) for a Mojang account nickname, with a disk cache."""
    SKIN_CACHE.mkdir(parents=True, exist_ok=True)
    key = "".join(ch for ch in nickname.lower() if ch.isalnum() or ch == "_")
    png_file = SKIN_CACHE / f"csl_{key}.png"
    meta_file = SKIN_CACHE / f"csl_{key}.json"
    if png_file.is_file() and time.time() - png_file.stat().st_mtime < SKIN_CACHE_TTL:
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8")) if meta_file.is_file() else {}
            return png_file.read_bytes(), str(meta.get("model", "default"))
        except Exception:
            pass
    headers = {"User-Agent": USER_AGENT}
    try:
        profile = requests.get(
            f"https://api.mojang.com/users/profiles/minecraft/{quote(nickname)}",
            headers=headers,
            timeout=15,
        )
        profile.raise_for_status()
        uid = profile.json()["id"]
        session = requests.get(
            f"https://sessionserver.mojang.com/session/minecraft/profile/{uid}",
            headers=headers,
            timeout=15,
        )
        session.raise_for_status()
        props = session.json().get("properties", [])
        raw = next(p["value"] for p in props if p.get("name") == "textures")
        skin = json.loads(base64.b64decode(raw))["textures"]["SKIN"]
        model = "slim" if (skin.get("metadata") or {}).get("model") == "slim" else "default"
        png = requests.get(skin["url"], headers=headers, timeout=15)
        png.raise_for_status()
        png_file.write_bytes(png.content)
        meta_file.write_text(json.dumps({"model": model}), encoding="utf-8")
        return png.content, model
    except Exception as exc:
        logger.warning("Не удалось скачать скин %s: %s", nickname, exc)
        if png_file.is_file():  # stale cache is better than nothing
            return png_file.read_bytes(), "default"
        return None


def _applied_skin_png(applied: dict[str, Any]) -> tuple[bytes, str] | None:
    skin_id = str(applied.get("id") or "")
    if skin_id:
        try:  # imported local PNGs / already cached cards
            from . import skins

            cached = skins.cached_skin_by_id(skin_id)
            png = getattr(cached, "png", b"") if cached else b""
            if png:
                model = "slim" if str(getattr(cached, "model", "")) in ("slim", "alex") else "default"
                return png, model
        except Exception:
            logger.debug("cached_skin_by_id недоступен", exc_info=True)
    nick = str(applied.get("nickname") or "").strip()
    if nick:
        return _fetch_skin_png(nick)
    return None


# ---------------------------------------------------------------- CSL config
def _local_entry(model: str) -> dict[str, Any]:
    return {
        "name": LOCAL_ENTRY_NAME,
        "type": "Legacy",
        "checkPNG": False,
        "skin": "LocalSkin/skins/{USERNAME}.png",
        "model": model,
        "cape": "LocalSkin/capes/{USERNAME}.png",
        "elytra": "LocalSkin/elytras/{USERNAME}.png",
    }


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def _write_csl_config(csl_dir: Path, model: str) -> None:
    entry = _local_entry(model)
    _write_json(csl_dir / "ExtraList" / "nova_localskin.json", entry)

    main = csl_dir / "CustomSkinLoader.json"
    if main.is_file():
        try:
            data = json.loads(main.read_text(encoding="utf-8-sig"))
            loadlist = [e for e in data.get("loadlist", []) if e.get("name") != LOCAL_ENTRY_NAME]
            data["loadlist"] = [entry] + loadlist
            data["enable"] = True
            _write_json(main, data)
        except Exception:
            logger.debug("Не удалось обновить CustomSkinLoader.json", exc_info=True)
        return
    _write_json(
        main,
        {
            "enable": True,
            "enableSkull": True,
            "enableDynamicSkull": True,
            "enableTransparentSkin": True,
            "ignoreHttpsCertificate": False,
            "enableCape": True,
            "threadPoolSize": 8,
            "cacheExpiry": 30,
            "loadlist": [
                entry,
                {"name": "Mojang", "type": "MojangAPI"},
                {"name": "ElyBy", "type": "ElyByAPI"},
                {"name": "LittleSkin", "type": "CustomSkinAPI", "root": "https://littleskin.cn/csl/"},
            ],
        },
    )


# ---------------------------------------------------------------- public API
def prepare_for_launch(version_id: str, mc_dir: Path, options: dict[str, Any]) -> None:
    config = _read_config()
    if config.get("csl_enabled", True) is False or config.get("skins_enabled", True) is False:
        return
    loader = detect_loader(version_id)
    if loader == "vanilla":
        return  # CustomSkinLoader needs a mod loader

    game_dir = Path(str(options.get("gameDirectory") or mc_dir))
    mc_version = base_mc_version(Path(mc_dir), version_id)

    try:
        if not _has_mod(game_dir / "mods"):
            _download_mod(game_dir / "mods", loader, mc_version)
    except Exception as exc:
        logger.warning("Установка CustomSkinLoader не удалась: %s", exc)

    username = str(options.get("username") or config.get("nickname") or "").strip()
    applied = config.get("applied_skin") or {}
    model = "auto"
    csl_dir = game_dir / "CustomSkinLoader"
    try:
        if username and isinstance(applied, dict):
            result = _applied_skin_png(applied)
            if result:
                png, model = result
                target = csl_dir / "LocalSkin" / "skins" / f"{username}.png"
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(png)
        _write_csl_config(csl_dir, model)
    except Exception:
        logger.warning("Не удалось записать локальный скин CustomSkinLoader", exc_info=True)


def install_launch_hook() -> None:
    """Wrap minecraft_launcher_lib.command.get_minecraft_command."""
    import minecraft_launcher_lib as mll
    from minecraft_launcher_lib import command as command_module

    original = command_module.get_minecraft_command
    if getattr(original, "_nova_csl", False):
        return

    def wrapped(*args, **kwargs):  # type: ignore[no-untyped-def]
        try:
            version = kwargs.get("version", args[0] if len(args) > 0 else "")
            mc_dir = kwargs.get("minecraft_directory", args[1] if len(args) > 1 else "")
            options = kwargs.get("options", args[2] if len(args) > 2 else {}) or {}
            prepare_for_launch(str(version), Path(str(mc_dir)), dict(options))
        except Exception:
            logger.warning("CustomSkinLoader: подготовка пропущена", exc_info=True)
        return original(*args, **kwargs)

    wrapped._nova_csl = True  # type: ignore[attr-defined]
    command_module.get_minecraft_command = wrapped
    if hasattr(mll, "get_minecraft_command"):
        mll.get_minecraft_command = wrapped
    logger.info("CustomSkinLoader: хук запуска установлен")
