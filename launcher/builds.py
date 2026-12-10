"""User builds (profiles): isolated mods, playtime and cover art."""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

from .config import (
    Config,
    ensure_plain_dir,
    is_reparse_point,
    is_traversable,
    remove_reparse_point,
    resource_path,
    safe_listdir,
)
from .service import COMBINED_BASE, InstalledProfile, LauncherService

logger = logging.getLogger("nova.builds")

LOADERS = (
    "vanilla",
    "fabric",
    "forge",
    "neoforge",
    "quilt",
    "optifine",
    "forgeoptifine",
    "fabricoptifine",
)
CONTENT_DIRS = {
    "mod": "mods",
    "shader": "shaderpacks",
    "resourcepack": "resourcepacks",
}
CONTENT_SUFFIXES = {
    "mod": (".jar", ".jar.disabled"),
    "shader": (".zip", ".zip.disabled"),
    "resourcepack": (".zip", ".zip.disabled"),
}
LOADER_NAMES = {
    "vanilla": "Vanilla",
    "fabric": "Fabric",
    "forge": "Forge",
    "neoforge": "NeoForge",
    "quilt": "Quilt",
    "optifine": "OptiFine",
    "forgeoptifine": "Forge + OptiFine",
    "fabricoptifine": "Fabric + OptiFine",
}

# A combined core installs the real loader profile and then drops its helper
# mods into the build's own mods folder, so every version lookup uses the base.
def base_loader(loader: str) -> str:
    lowered = (loader or "vanilla").strip().lower()
    return COMBINED_BASE.get(lowered, lowered)

# Official Mojang key art per Minecraft version bucket.  The bucket depends on
# the game version only -- never on the mod loader -- so Fabric 1.21.1 and
# Vanilla 1.21.1 share one cover while 26.3 and 1.21.1 differ.
_COVER_BUNDLES = {
    "modern": "modern-1.21.5plus.jpg",
    "1.21.4": "garden-awakens-1.21.4.jpg",
    "1.21": "tricky-trials-1.21.jpg",
    "1.20": "trails-tales-1.20.jpg",
    "1.19": "the-wild-1.19.jpg",
    "1.17": "caves-cliffs-1.17-1.18.jpg",
    "1.16": "nether-update-1.16.jpg",
    "1.15": "buzzy-bees-1.15.jpg",
    "1.14": "village-pillage-1.14.jpg",
    "1.13": "update-aquatic-1.13.jpg",
    "1.8": "classic-mojang-1.8-1.12.jpg",
    "1.0": "classic-landscape-1.0-1.7.jpg",
}
_KEY_ART_FILES: dict[str, tuple[str, ...]] = {
    "modern": (
        "File:26.1 banner.jpg",
        "File:1.21.11 banner.jpg",
        "File:1.21.9 banner.png",
        "File:1.21.5 banner.jpg",
    ),
    "1.21.4": ("File:1.21.4 banner.jpg", "File:Tricky Trials Key Art.png"),
    "1.21": ("File:Tricky Trials Key Art.png",),
    "1.20": ("File:Trails & Tales key art.png",),
    "1.19": ("File:Wild key art.png",),
    "1.17": ("File:Caves & Cliffs (Part II) Artwork.jpg",),
    "1.16": ("File:NetherUpdateArtwork.png",),
    "1.15": ("File:BuzzyBeesJava.jpg",),
    "1.14": ("File:Village & Pillage art.jpg",),
    "1.13": ("File:Update Aquatic.png",),
    "1.8": ("File:The Bountiful Update.png",),
    "1.0": ("File:Minecraft Horizontal.jpg",),
}
_WIKI_API = "https://minecraft.wiki/api.php"
_USER_AGENT = "NOVA-Launcher/1.0 (Minecraft launcher; official cover cache; low-volume desktop requests)"
_COVER_CACHE_DIR = "key-art-v3"
_COVER_MAX_BYTES = 8 * 1024 * 1024

# Marker written into a published content folder when Windows refused to create
# a junction, so a later activation can tell "copy of build X" from a folder
# that still belongs to nobody.  Minecraft ignores this extension-less file.
CONTENT_MARKER = ".nova-build"
_SNAPSHOT_BUCKET = (
    (26, "modern"),
    (25, "modern"),
    (24, "modern"),
    (23, "1.20"),
    (22, "1.19"),
    (21, "1.17"),
)


def _family(mc_version: str) -> str:
    """Version bucket used for cover art, independent of the mod loader."""
    raw = (mc_version or "").strip().lower().lstrip("v")
    if re.match(r"^[ab]1\.", raw):  # alpha/beta releases
        return "1.0"
    snapshot = re.match(r"^(\d{2})w\d{2}[a-z]$", raw)
    if snapshot:
        year = int(snapshot.group(1))
        for minimum, bucket in _SNAPSHOT_BUCKET:
            if year >= minimum:
                return bucket
        return "1.8"
    match = re.match(r"^(\d{1,2})\.(\d{1,2})(?:\.(\d{1,3}))?", raw)
    if not match:
        return raw or "latest"
    major, minor, patch = int(match.group(1)), int(match.group(2)), int(match.group(3) or 0)
    if major > 1:  # 26.x date-based releases introduced after 1.21
        return "modern"
    if minor > 21:
        return "modern"
    if minor == 21:
        if patch >= 5:
            return "modern"
        if patch == 4:
            return "1.21.4"
        return "1.21"
    if minor == 20:
        return "1.20"
    if minor == 19:
        return "1.19"
    if minor in (17, 18):
        return "1.17"
    if minor == 16:
        return "1.16"
    if minor == 15:
        return "1.15"
    if minor == 14:
        return "1.14"
    if minor == 13:
        return "1.13"
    if minor >= 8:
        return "1.8"
    return "1.0"


def _bundled_cover(mc_version: str) -> Path | None:
    filename = _COVER_BUNDLES.get(_family(mc_version))
    if not filename:
        return None
    path = resource_path(f"web/assets/covers/{filename}")
    return path if path.is_file() else None


def _optimize_cover(data: bytes) -> bytes | None:
    if len(data) < 1024 or len(data) > _COVER_MAX_BYTES:
        return None
    try:
        with Image.open(io.BytesIO(data)) as opened:
            if opened.width < 640 or opened.height < 360 or opened.width <= opened.height * 1.3:
                return None
            image = ImageOps.exif_transpose(opened).convert("RGB")
            image.thumbnail((1600, 1120), Image.Resampling.LANCZOS)
            output = io.BytesIO()
            image.save(output, format="JPEG", quality=90, optimize=True, progressive=True)
            return output.getvalue()
    except Exception:
        return None


def _pretty_loader(loader: str) -> str:
    return LOADER_NAMES.get((loader or "").lower(), (loader or "Vanilla").title())


class BuildStore:
    def __init__(self, config: Config, service: LauncherService) -> None:
        self.config = config
        self.service = service
        self._cover_lock = threading.Lock()
        self._cover_attempts: dict[str, float] = {}

    # ------------------------------------------------------------------ paths

    @property
    def root(self) -> Path:
        return self.config.game_dir / "profiles"

    def profile_dir(self, build_id: str) -> Path:
        """Folder of one build, honouring a per-build disk selected by the user."""
        build = self.get(build_id)
        if build:
            stored = str(build.get("profile_dir") or "").strip()
            if stored:
                try:
                    return Path(stored)
                except (OSError, ValueError):
                    logger.warning("Некорректный profile_dir у сборки %s", build_id)
            game_dir = str(build.get("game_dir") or "").strip()
            if game_dir:
                try:
                    return Path(game_dir) / "profiles" / str(build_id)
                except (OSError, ValueError):
                    logger.warning("Некорректный game_dir у сборки %s", build_id)
        return self.root / str(build_id)

    def mods_dir(self, build_id: str, content_type: str = "mod") -> Path:
        folder = CONTENT_DIRS.get(str(content_type), "mods")
        path = self.profile_dir(build_id) / folder
        ensure_plain_dir(path)
        return path

    def covers_dir(self) -> Path:
        # Earlier cache files were page screenshots; validated key art uses a new directory.
        path = self.root / ".covers" / _COVER_CACHE_DIR
        ensure_plain_dir(path)
        return path

    # ------------------------------------------------------------------- data

    def list(self) -> list[dict[str, Any]]:
        return [dict(item) for item in self.config.builds]

    def get(self, build_id: str) -> dict[str, Any] | None:
        for item in self.config.builds:
            if item.get("id") == build_id:
                return dict(item)
        return None

    def active(self) -> dict[str, Any] | None:
        active_id = self.config.active_build_id
        if active_id:
            found = self.get(active_id)
            if found:
                return found
        builds = self.list()
        return builds[0] if builds else None

    def _save(self) -> None:
        try:
            self.config.save()
        except OSError:
            logger.exception("Не удалось сохранить список сборок")

    def _write(self, builds: list[dict[str, Any]], active_id: str | None = None) -> None:
        self.config.builds = builds
        if active_id is not None:
            self.config.active_build_id = active_id
        self._save()

    # --------------------------------------------------------------- mutations

    def create(
        self,
        name: str,
        mc_version: str,
        loader: str,
        loader_version: str = "",
        installed_id: str = "",
        cover: str = "",
        data_root: str = "",
        pack_project: str = "",
    ) -> dict[str, Any]:
        mc_version = (mc_version or "").strip()
        loader = (loader or "vanilla").strip().lower()
        if loader not in LOADERS:
            loader = "vanilla"
        if not installed_id:
            if loader == "vanilla":
                installed_id = mc_version
            else:
                found = self.find_installed(mc_version, loader)
                if found:
                    installed_id = found.installed_id
                    loader_version = loader_version or found.loader_version
        if loader == "vanilla":
            installed_id = mc_version
        build_id = "b_" + hashlib.sha1(
            f"{installed_id}|{mc_version}|{loader}|{time.time_ns()}".encode("utf-8")
        ).hexdigest()[:10]
        build = {
            "id": build_id,
            "name": (name or "").strip()[:80] or f"{_pretty_loader(loader)} {mc_version}".strip(),
            "mc_version": mc_version,
            "loader": loader,
            "loader_version": (loader_version or "").strip(),
            "installed_id": (installed_id or "").strip(),
            "cover": (cover or "").strip(),
            "playtime": 0,
            "created": datetime.now().isoformat(timespec="seconds"),
        }
        if data_root:
            root = Path(data_root)
            build["game_dir"] = str(root)
            build["profile_dir"] = str(root / "profiles" / build_id)
        if pack_project:
            build["pack_project"] = str(pack_project).strip()[:40]
        builds = self.list()
        builds.append(build)
        self._write(builds, build_id)
        for content_type in CONTENT_DIRS:
            self.mods_dir(build_id, content_type)
        self.sync_selected(build)
        return dict(build)

    def update(self, build_id: str, **fields: Any) -> dict[str, Any] | None:
        builds = self.list()
        updated: dict[str, Any] | None = None
        version_changed = "mc_version" in fields or "loader" in fields
        for index, item in enumerate(builds):
            if item.get("id") != build_id:
                continue
            for key in ("name", "mc_version", "loader", "loader_version", "installed_id", "cover"):
                if key in fields and fields[key] is not None:
                    item[key] = str(fields[key]).strip()
            if item.get("loader") not in LOADERS:
                item["loader"] = "vanilla"
            if item.get("loader") == "vanilla":
                item["installed_id"] = item.get("mc_version", "")
            elif version_changed:
                found = self.find_installed(item.get("mc_version", ""), item.get("loader", ""))
                item["installed_id"] = found.installed_id if found else ""
                if found and "loader_version" not in fields:
                    item["loader_version"] = found.loader_version
            item["name"] = (item.get("name") or "").strip()[:80] or (
                f"{_pretty_loader(item.get('loader', 'vanilla'))} {item.get('mc_version', '')}".strip()
            )
            builds[index] = item
            updated = dict(item)
            break
        if updated is None:
            return None
        self._write(builds)
        if self.config.active_build_id == build_id:
            self.sync_selected(updated)
        for content_type in CONTENT_DIRS:
            self.mods_dir(build_id, content_type)
        return updated

    def delete(self, build_id: str) -> bool:
        builds = [item for item in self.list() if item.get("id") != build_id]
        if len(builds) == len(self.config.builds):
            return False
        active_id = self.config.active_build_id
        if active_id == build_id:
            active_id = builds[0]["id"] if builds else ""
        self._write(builds, active_id)
        try:
            shutil.rmtree(self.profile_dir(build_id), ignore_errors=True)
        except OSError:
            logger.warning("Не удалось удалить папку сборки %s", build_id)
        if active_id:
            active = self.get(active_id)
            if active:
                self.sync_selected(active)
        return True

    def set_active(self, build_id: str) -> dict[str, Any] | None:
        build = self.get(build_id)
        if not build:
            return None
        self.config.active_build_id = build_id
        self.sync_selected(build)
        self._save()
        return build

    def sync_selected(self, build: dict[str, Any]) -> None:
        self.config.selected_profile = {
            "installed_id": str(build.get("installed_id") or build.get("mc_version") or ""),
            "mc_version": str(build.get("mc_version") or ""),
            "loader": str(build.get("loader") or "vanilla"),
            "loader_version": str(build.get("loader_version") or ""),
            "label": str(build.get("name") or ""),
        }

    def add_playtime(self, build_id: str, seconds: int) -> None:
        seconds = max(0, int(seconds))
        if not seconds:
            return
        builds = self.list()
        for item in builds:
            if item.get("id") == build_id:
                item["playtime"] = int(item.get("playtime") or 0) + seconds
                self._write(builds)
                return

    # ------------------------------------------------------------------ lookup

    def builds_using(self, installed_id: str, mc_version: str = "", loader: str = "") -> list[dict[str, Any]]:
        """Cards that run on this exact installed version (or its vanilla base)."""
        installed_id = (installed_id or "").strip()
        mc_version = (mc_version or "").strip().lower()
        loader = (loader or "").strip().lower()
        found = []
        for build in self.list():
            same_id = str(build.get("installed_id") or "") == installed_id
            orphan = (
                not str(build.get("installed_id") or "")
                and mc_version
                and str(build.get("mc_version") or "").lower() == mc_version
                and str(build.get("loader") or "vanilla").lower() == (loader or "vanilla")
            )
            if same_id or orphan:
                found.append(dict(build))
        return found

    def find_installed(self, mc_version: str, loader: str) -> InstalledProfile | None:
        mc_version = (mc_version or "").lower()
        loader = base_loader(loader)
        try:
            profiles = self.service.installed_profiles()
        except Exception:
            return None
        for profile in profiles:
            if profile.loader.lower() != loader:
                continue
            if profile.mc_version.lower() == mc_version:
                return profile
        return None

    def installed_profile(self, build: dict[str, Any]) -> InstalledProfile | None:
        installed_id = str(build.get("installed_id") or "")
        if installed_id:
            try:
                if self.service.is_installed(installed_id):
                    return self.service.profile_from_installed(
                        installed_id, fallback_base=str(build.get("mc_version") or "")
                    )
            except Exception:
                logger.debug("Не удалось прочитать профиль %s", installed_id, exc_info=True)
        return self.find_installed(str(build.get("mc_version") or ""), str(build.get("loader") or "vanilla"))

    def with_state(self) -> list[dict[str, Any]]:
        result = []
        for build in self.list():
            item = dict(build)
            profile = self.installed_profile(build)
            item["installed"] = profile is not None
            if profile is not None and not item.get("installed_id"):
                item["installed_id"] = profile.installed_id
            item["loader_name"] = _pretty_loader(str(build.get("loader") or "vanilla"))
            item["cover_url"] = self.cached_cover_url(build) or self.bundled_cover_url(build)
            result.append(item)
        return result

    # ------------------------------------------------------------- mods folder

    def ensure_content_dirs(self) -> None:
        """Repair every build content folder at once, before the first page."""
        for build in self.list():
            build_id = str(build.get("id") or "")
            if not build_id:
                continue
            for content_type in CONTENT_DIRS:
                self.mods_dir(build_id, content_type)

    def activate_content(self, build_id: str) -> bool:
        """Expose the active build content folders through the game directory."""
        results = [
            self._activate_content_folder(build_id, content_type)
            for content_type in CONTENT_DIRS
        ]
        return all(results)

    def activate_mods(self, build_id: str) -> bool:
        return self._activate_content_folder(build_id, "mod")

    # ---------------------------------------------------- publishing helpers

    @staticmethod
    def _marker(link: Path) -> Path:
        return link / CONTENT_MARKER

    @staticmethod
    def _read_marker(link: Path) -> str:
        try:
            return link.joinpath(CONTENT_MARKER).read_text(encoding="utf-8").strip()
        except (OSError, ValueError):
            return ""

    @staticmethod
    def _write_marker(link: Path, build_id: str) -> None:
        try:
            path = BuildStore._marker(link)
            if not path.is_file() or path.read_text(encoding="utf-8").strip() != build_id:
                path.write_text(build_id, encoding="utf-8")
        except OSError:
            logger.debug("Не удалось записать метку папки контента", exc_info=True)

    def _junction_matches(self, link: Path, target: Path) -> bool:
        if not is_reparse_point(link) or not is_traversable(link):
            return False
        try:
            return link.resolve() == target.resolve()
        except OSError:
            return False

    @staticmethod
    def _same_file(src: Path, dst: Path) -> bool:
        try:
            left, right = src.stat(), dst.stat()
        except OSError:
            return False
        return left.st_size == right.st_size and int(left.st_mtime) == int(right.st_mtime)

    @staticmethod
    def _harvest(src: Path, dst: Path) -> int:
        """Copy entries of *src* into *dst* without ever overwriting a name."""
        ensure_plain_dir(dst)
        moved = 0
        for child in safe_listdir(src):
            if child.name == CONTENT_MARKER:
                continue
            dest = dst / child.name
            if dest.exists():
                continue
            try:
                if child.is_dir():
                    shutil.copytree(child, dest, dirs_exist_ok=True)
                else:
                    shutil.copy2(child, dest)
                moved += 1
            except OSError:
                logger.warning("Не удалось перенести %s", child, exc_info=True)
        return moved

    def _mirror(self, src: Path, dst: Path) -> bool:
        """Publish *src* into *dst* with plain copies: no link, no elevation.

        Files found only in *dst* are first taken back into *src*, so switching
        builds can never discard what the player dropped into .minecraft.
        """
        if not ensure_plain_dir(dst):
            return False
        entries = [child for child in safe_listdir(src) if child.name != CONTENT_MARKER]
        names = {child.name for child in entries}
        failed = False
        for extra in safe_listdir(dst):
            if extra.name in names or extra.name == CONTENT_MARKER:
                continue
            back = src / extra.name
            try:
                if not back.exists():
                    if extra.is_dir():
                        shutil.copytree(extra, back, dirs_exist_ok=True)
                    else:
                        shutil.copy2(extra, back)
                if extra.is_dir():
                    shutil.rmtree(extra, ignore_errors=True)
                else:
                    extra.unlink(missing_ok=True)
            except OSError:
                failed = True
                logger.debug("Лишний файл %s оставлен на месте", extra, exc_info=True)
                continue
            names.add(back.name)
            entries.append(back)
        for child in entries:
            target = dst / child.name
            try:
                if child.is_dir():
                    shutil.copytree(child, target, dirs_exist_ok=True)
                elif target.is_file() and self._same_file(child, target):
                    continue
                else:
                    shutil.copy2(child, target)
            except OSError:
                failed = True
                logger.warning("Не удалось скопировать %s", target, exc_info=True)
        return not failed

    def refresh_published(self, build_id: str, removed: tuple[str, ...] = ()) -> None:
        """Re-publish a build whose folders are copies instead of junctions.

        *removed* are names that left the build folder (deleted or renamed);
        dropping them from the published copy first stops _mirror from
        harvesting the stale file back into the build.
        """
        for content_type, folder in CONTENT_DIRS.items():
            link = self.config.game_dir / folder
            if not link.is_dir() or is_reparse_point(link):
                continue
            if self._read_marker(link) != build_id:
                continue
            for name in removed:
                try:
                    (link / name).unlink(missing_ok=True)
                except OSError:
                    logger.debug("Не удалось убрать %s из %s", name, link, exc_info=True)
            self._mirror(self.mods_dir(build_id, content_type), link)

    def _activate_content_folder(self, build_id: str, content_type: str) -> bool:
        folder = CONTENT_DIRS[content_type]
        target = self.mods_dir(build_id, content_type)
        link = self.config.game_dir / folder
        try:
            if is_reparse_point(link):
                # The previous junction (possibly a broken one from a copied
                # install) is dropped as a link before the new one is made.
                if self._junction_matches(link, target):
                    return True
                remove_reparse_point(link)
            if link.exists() and not link.is_dir():
                backup = link.with_name(f"{folder}.shared-backup-{int(time.time())}")
                link.rename(backup)
            if link.is_dir():
                owner = self._read_marker(link)
                if owner == build_id:
                    # Already published as a copy -- refresh in place, which also
                    # works while the game is running.
                    return self._mirror(target, link)
                if owner:
                    self._harvest(link, self.mods_dir(owner, content_type))
                    shutil.rmtree(link, ignore_errors=True)
                contents = safe_listdir(link)
                if contents:
                    self._harvest(link, target)
                    contents = safe_listdir(link)
                if not contents:
                    link.rmdir()
                else:
                    # Something could not be copied (the game is holding it):
                    # keep the folder where it is and publish by copy instead.
                    logger.warning("Папка %s занята, используется прямая синхронизация", folder)
                    self._write_marker(link, build_id)
                    return self._mirror(target, link)
            from .minecraft import IS_WINDOWS, creation_flags

            if IS_WINDOWS:
                completed = subprocess.run(
                    ["cmd", "/c", "mklink", "/J", str(link), str(target)],
                    capture_output=True,
                    text=True,
                    errors="replace",
                    creationflags=creation_flags(),
                )
                if completed.returncode != 0:
                    # cmd answers in the console codepage, so the result is checked
                    # on the filesystem: the link may already exist from a parallel
                    # activation, which is just as good as creating it here.
                    logger.debug(
                        "mklink %s: %s", folder, (completed.stderr or completed.stdout or "").strip()
                    )
            else:
                # Unix: an ordinary directory symlink plays the junction's role.
                try:
                    os.symlink(str(target), str(link))
                except OSError as exc:
                    logger.debug("symlink %s: %s", folder, exc)
            if is_reparse_point(link) and is_traversable(link):
                self._marker(link).unlink(missing_ok=True)
                return True
            # A junction is unavailable (rights, filesystem or a busy folder).
            # Isolation then works through ordinary copies -- the launch must
            # never be blocked by it.
            ensure_plain_dir(link)
            synced = self._mirror(target, link)
            self._write_marker(link, build_id)
            logger.info("Точка подключения %s недоступна: содержимое скопировано", folder)
            return synced
        except Exception:
            logger.warning("Не удалось опубликовать папку %s", folder, exc_info=True)
            try:
                ensure_plain_dir(link)
                self._write_marker(link, build_id)
                return self._mirror(target, link)
            except Exception:
                logger.warning("Папка %s осталась без изоляции", folder, exc_info=True)
                return False

    # ------------------------------------------------------------------ covers

    def _cover_file(self, family: str) -> Path | None:
        for suffix in (".jpg", ".jpeg", ".png", ".webp"):
            candidate = self.covers_dir() / f"{family}{suffix}"
            if candidate.is_file() and candidate.stat().st_size > 1024:
                return candidate
        return None

    def bundled_cover_url(self, build: dict[str, Any]) -> str:
        path = _bundled_cover(str(build.get("mc_version") or ""))
        return f"assets/covers/{path.name}" if path else ""

    def cached_cover_url(self, build: dict[str, Any]) -> str:
        custom = str(build.get("cover") or "")
        if custom:
            path = Path(custom)
            if path.is_file():
                return path.resolve().as_uri()
        cached = self._cover_file(_family(str(build.get("mc_version") or "")))
        return cached.resolve().as_uri() if cached else ""

    def ensure_cover(self, build: dict[str, Any]) -> str:
        cached = self.cached_cover_url(build)
        if cached:
            return cached
        fallback = self.bundled_cover_url(build)
        mc_version = str(build.get("mc_version") or "")
        family = _family(mc_version)
        with self._cover_lock:
            cached = self._cover_file(family)
            if cached:
                return cached.resolve().as_uri()
            if time.time() - self._cover_attempts.get(family, 0.0) < 600:
                return fallback
            self._cover_attempts[family] = time.time()
            pages = _KEY_ART_FILES.get(family) or ()
            if not pages:
                return fallback
            try:
                url = self._wiki_image(pages)
                data = self._download_cover(url) if url else None
                if not data:
                    return fallback
                dest = self.covers_dir() / f"{family}.jpg"
                tmp = dest.with_name(dest.name + f".{os.getpid()}.{threading.get_ident()}.tmp")
                try:
                    tmp.write_bytes(data)
                    os.replace(tmp, dest)
                finally:
                    tmp.unlink(missing_ok=True)
                logger.info("Обложка %s сохранена: %s", family, dest)
                return dest.resolve().as_uri()
            except Exception:
                logger.debug("Не удалось скачать обложку %s", family, exc_info=True)
                return fallback

    @staticmethod
    def _wiki_image(pages: tuple[str, ...] | list[str]) -> str:
        """First resolvable key art among *pages* (kept in the requested order)."""
        query = urllib.parse.urlencode(
            {
                "action": "query",
                "titles": "|".join(pages),
                "prop": "imageinfo",
                "iiprop": "url|size",
                "iiurlwidth": "1600",
                "format": "json",
                "redirects": "1",
            }
        )
        request = urllib.request.Request(
            f"{_WIKI_API}?{query}",
            headers={"User-Agent": _USER_AGENT, "Accept": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=12) as response:
            data = json.loads(response.read().decode("utf-8"))
        found: dict[str, str] = {}
        for item in (data.get("query") or {}).get("pages", {}).values():
            info = (item.get("imageinfo") or [{}])[0]
            url = (info.get("thumburl") or info.get("url") or "").strip()
            if url:
                found[str(item.get("title", "")).lower()] = str(url)
        for page in pages:
            url = found.get(page.lower())
            if url:
                return url
        return ""

    @staticmethod
    def _download_cover(url: str) -> bytes | None:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme != "https" or parsed.hostname != "minecraft.wiki":
            return None
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": _USER_AGENT,
                "Accept": "image/avif,image/webp,image/png,image/jpeg,*/*;q=0.8",
            },
        )
        with urllib.request.urlopen(request, timeout=15) as response:
            if urllib.parse.urlparse(response.geturl()).hostname != "minecraft.wiki":
                return None
            data = response.read(_COVER_MAX_BYTES + 1)
        return _optimize_cover(data)

    def set_cover(self, build_id: str, source: Path | str) -> str:
        build = self.get(build_id)
        if not build:
            return ""
        source_path = Path(source)
        if not source_path.is_file():
            return ""
        suffix = source_path.suffix.lower()
        if suffix not in (".png", ".jpg", ".jpeg", ".webp"):
            suffix = ".png"
        target = self.profile_dir(build_id) / f"cover{suffix}"
        if not ensure_plain_dir(target.parent):
            return ""
        shutil.copy2(source_path, target)
        self.update(build_id, cover=str(target))
        return target.resolve().as_uri()

    # --------------------------------------------------------------- migration

    def migrate(self, initial_profile: InstalledProfile | None = None) -> None:
        """Create the first build from the selected profile and import installs."""
        if self.list():
            active = self.active()
            if active:
                self.config.active_build_id = str(active.get("id") or "")
                self.sync_selected(active)
                self._save()
            return
        builds: list[dict[str, Any]] = []
        seen: set[str] = set()
        try:
            profiles = self.service.installed_profiles()
        except Exception:
            profiles = []
        for profile in profiles:
            key = profile.installed_id or f"{profile.loader}:{profile.mc_version}"
            if key in seen:
                continue
            seen.add(key)
            builds.append(
                {
                    "id": "b_" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:10],
                    "name": f"{_pretty_loader(profile.loader)} {profile.mc_version}".strip()
                    if profile.loader != "vanilla"
                    else f"Vanilla {profile.mc_version}".strip(),
                    "mc_version": profile.mc_version,
                    "loader": profile.loader,
                    "loader_version": profile.loader_version,
                    "installed_id": profile.installed_id,
                    "cover": "",
                    "playtime": 0,
                    "created": datetime.now().isoformat(timespec="seconds"),
                }
            )
        initial = initial_profile
        if initial and (initial.installed_id or initial.mc_version):
            key = initial.installed_id or f"{initial.loader}:{initial.mc_version}"
            if key not in seen:
                builds.append(
                    {
                        "id": "b_" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:10],
                        "name": initial.label
                        or f"{_pretty_loader(initial.loader)} {initial.mc_version}".strip(),
                        "mc_version": initial.mc_version or initial.installed_id,
                        "loader": initial.loader or "vanilla",
                        "loader_version": initial.loader_version,
                        "installed_id": initial.installed_id or initial.mc_version,
                        "cover": "",
                        "playtime": 0,
                        "created": datetime.now().isoformat(timespec="seconds"),
                    }
                )
        if not builds:
            return
        active_id = builds[0]["id"]
        if initial:
            for item in builds:
                if initial.installed_id and item.get("installed_id") == initial.installed_id:
                    active_id = item["id"]
                    break
                if (
                    item.get("mc_version") == initial.mc_version
                    and item.get("loader") == (initial.loader or "vanilla")
                ):
                    active_id = item["id"]
                    break
        self.config.builds = builds
        self.config.active_build_id = active_id
        active = next((item for item in builds if item["id"] == active_id), builds[0])
        self.sync_selected(active)
        self._save()
        for item in builds:
            self.mods_dir(str(item["id"]))
        logger.info("Импортировано сборок: %s", len(builds))
