from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
import traceback
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import minecraft_launcher_lib as mll
from minecraft_launcher_lib import install, mod_loader, runtime, utils

import requests

from . import optifine
from . import mods as modpack_catalog
from .minecraft import (
    IS_WINDOWS,
    chmod_runtime_tree,
    creation_flags,
    current_platform,
    find_system_java,
    java_major_required_by_mods,
    machine_arch,
    open_path,
)
from .config import (
    APP_NAME,
    APP_VERSION,
    CONTENT_DIR_NAMES,
    EXE_DIR,
    LOGS_DIR,
    TEMP_DIR,
    VERSIONS_CACHE_FILE,
    Config,
    ensure_plain_dir,
    is_reparse_point,
    offline_uuid,
    safe_listdir,
    validate_nickname,
)


logger = logging.getLogger("nova.service")

# Forge + OptiFine / Fabric + OptiFine install the base loader and keep the
# OptiFine side as helper mods inside the build (downloaded by the bridge).
COMBINED_BASE = {"forgeoptifine": "forge", "fabricoptifine": "fabric"}

# Adoptium ships portable JREs; they cover mods that demand Java 22+ while
# Mojang's own runtime catalogue stops at Java 21.
TEMURIN_BINARY_API = "https://api.adoptium.net/v3/binary/latest/{major}/ga/{os_name}/{arch}/jre/hotspot/normal/eclipse"
TEMURIN_MINIMUM_MAJOR = 22


class ServiceError(Exception):
    """An error with a message suitable for showing to the user."""


class DownloadCancelled(ServiceError):
    """Raised from a progress callback when the user presses Отменить."""


class ProgressReporter:
    """Thread-safe progress container polled by the Tk main loop."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.status = "Готово"
        self.current = 0
        self.maximum = 0
        self._cancel = threading.Event()

    # ------------------------------------------------------------- cancel
    def request_cancel(self) -> None:
        self._cancel.set()

    def clear_cancel(self) -> None:
        self._cancel.clear()

    @property
    def cancel_requested(self) -> bool:
        return self._cancel.is_set()

    def _guard(self) -> None:
        if self._cancel.is_set():
            raise DownloadCancelled("Загрузка отменена.")

    def reset(self, status: str = "Подготовка…") -> None:
        with self._lock:
            self.status = status
            self.current = 0
            self.maximum = 0
        self._cancel.clear()

    def set_status(self, value: str) -> None:
        self._guard()
        with self._lock:
            self.status = str(value)

    def set_progress(self, value: int) -> None:
        self._guard()
        with self._lock:
            self.current = max(0, int(value))

    def set_max(self, value: int) -> None:
        self._guard()
        with self._lock:
            self.maximum = max(0, int(value))

    def callbacks(self, prefix: str = "") -> dict[str, Callable]:
        def status(value: str) -> None:
            text = str(value)
            if prefix:
                text = f"{prefix}: {text}"
            self.set_status(text)

        return {
            "setStatus": status,
            "setProgress": self.set_progress,
            "setMax": self.set_max,
        }

    def snapshot(self) -> tuple[str, float, int, int]:
        with self._lock:
            percent = (self.current / self.maximum) if self.maximum > 0 else 0.0
            return self.status, min(1.0, max(0.0, percent)), self.current, self.maximum


@dataclass
class VersionEntry:
    id: str
    type: str
    release_time: str = ""
    installed: bool = False

    @property
    def date_label(self) -> str:
        raw = self.release_time
        if not raw:
            return "дата неизвестна"
        try:
            return datetime.fromisoformat(raw).strftime("%d.%m.%Y")
        except ValueError:
            return raw[:10]


@dataclass
class InstalledProfile:
    installed_id: str
    mc_version: str
    loader: str = "vanilla"
    loader_version: str = ""
    label: str = ""
    base_version: str = ""

    def __post_init__(self) -> None:
        if not self.base_version:
            self.base_version = self.mc_version or self.installed_id
        if not self.label:
            self.label = self.installed_id

    def to_dict(self) -> dict[str, str]:
        return {
            "installed_id": self.installed_id,
            "mc_version": self.mc_version,
            "loader": self.loader,
            "loader_version": self.loader_version,
            "label": self.label,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "InstalledProfile":
        installed_id = str(data.get("installed_id", "") or "")
        mc_version = str(data.get("mc_version", "") or "")
        return cls(
            installed_id=installed_id,
            mc_version=mc_version,
            loader=str(data.get("loader", "vanilla") or "vanilla"),
            loader_version=str(data.get("loader_version", "") or ""),
            label=str(data.get("label", "") or installed_id),
        )


@dataclass
class JavaRuntime:
    component: str
    path: str


class VersionCatalog:
    def __init__(self, cache_file: Path = VERSIONS_CACHE_FILE):
        self.cache_file = cache_file
        self.versions: list[VersionEntry] = []
        self.fetched_at: datetime | None = None
        self.load()

    def load(self) -> None:
        if not self.cache_file.is_file():
            return
        try:
            data = json.loads(self.cache_file.read_text(encoding="utf-8"))
            fetched = data.get("fetched_at", "")
            if fetched:
                self.fetched_at = datetime.fromisoformat(fetched)
            raw_versions = data.get("versions", [])
            if isinstance(raw_versions, list):
                self.versions = [
                    VersionEntry(
                        id=str(item.get("id", "")),
                        type=str(item.get("type", "release")),
                        release_time=str(item.get("release_time", "")),
                    )
                    for item in raw_versions
                    if isinstance(item, dict) and item.get("id")
                ]
        except (OSError, ValueError, TypeError):
            logger.exception("Не удалось прочитать кэш версий")
            self.versions = []
            self.fetched_at = None

    @property
    def is_stale(self) -> bool:
        if not self.versions or not self.fetched_at:
            return True
        fetched = self.fetched_at
        if fetched.tzinfo is None:
            fetched = fetched.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - fetched) > timedelta(hours=6)

    def refresh(self) -> list[VersionEntry]:
        logger.info("Загрузка списка версий Minecraft")
        raw = utils.get_version_list()
        versions: list[VersionEntry] = []
        for item in raw:
            release = item.get("releaseTime")
            if isinstance(release, datetime):
                release_text = release.isoformat()
            elif release is None:
                release_text = ""
            else:
                release_text = str(release)
            versions.append(
                VersionEntry(
                    id=str(item["id"]),
                    type=str(item.get("type", "release")),
                    release_time=release_text,
                )
            )
        self.versions = versions
        self.fetched_at = datetime.now(timezone.utc)
        self._save()
        logger.info("Получено версий: %s", len(versions))
        return versions

    def _save(self) -> None:
        payload = {
            "fetched_at": self.fetched_at.isoformat() if self.fetched_at else "",
            "versions": [
                {"id": v.id, "type": v.type, "release_time": v.release_time} for v in self.versions
            ],
        }
        try:
            tmp = self.cache_file.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.cache_file)
        except OSError:
            logger.exception("Не удалось сохранить кэш версий")

    def release_ids(self) -> list[str]:
        return [v.id for v in self.versions if v.type == "release"]

    def latest_release(self) -> VersionEntry | None:
        for version in self.versions:
            if version.type == "release":
                return version
        return self.versions[0] if self.versions else None


class LauncherService:
    def __init__(self, config: Config):
        self.config = config
        self.catalog = VersionCatalog()
        self.ensure_game_dir()

    # ------------------------------------------------------------------ paths

    @property
    def game_dir(self) -> Path:
        return self.config.game_dir

    def ensure_game_dir(self) -> Path:
        ensure_plain_dir(self.game_dir)
        for folder in (*CONTENT_DIR_NAMES, "versions"):
            ensure_plain_dir(self.game_dir / folder)
        ensure_plain_dir(LOGS_DIR)
        return self.game_dir

    def set_game_dir(self, path: Path | str) -> None:
        target = Path(path).expanduser().resolve()
        ensure_plain_dir(target)
        ensure_plain_dir(target / "mods")
        self.config.game_dir = target
        logger.info("Папка игры изменена: %s", target)

    def open_path(self, path: Path | str) -> None:
        target = Path(path)
        ensure_plain_dir(target)
        open_path(target)

    def open_latest_log(self) -> Path:
        logs = sorted(LOGS_DIR.glob("game-*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
        if logs:
            open_path(logs[0])
            return logs[0]
        open_path(EXE_DIR / "launcher.log")
        return EXE_DIR / "launcher.log"

    # -------------------------------------------------------------- installed

    def installed_profiles(self) -> list[InstalledProfile]:
        self.ensure_game_dir()
        profiles: list[InstalledProfile] = []
        versions_dir = self.game_dir / "versions"
        for child in safe_listdir(versions_dir):
            if not child.is_dir():
                continue
            if not (child / f"{child.name}.json").is_file():
                continue
            try:
                profiles.append(self.profile_from_installed(child.name))
            except Exception:
                logger.exception("Не удалось прочитать профиль %s", child.name)
        profiles.sort(
            key=lambda p: (
                0 if p.loader == "vanilla" else 1,
                p.mc_version.lower(),
                p.loader.lower(),
                p.loader_version.lower(),
            ),
            reverse=True,
        )
        return profiles

    def installed_ids(self) -> set[str]:
        return {p.installed_id for p in self.installed_profiles()}

    def is_installed(self, installed_id: str) -> bool:
        if not installed_id:
            return False
        return (self.game_dir / "versions" / installed_id / f"{installed_id}.json").is_file()

    def version_folder(self, installed_id: str) -> Path:
        """Resolve a version id to its folder, refusing anything outside versions/."""
        name = (installed_id or "").strip()
        if not name or name in (".", "..") or Path(name).name != name:
            raise ServiceError("Некорректное имя версии.")
        root = (self.game_dir / "versions").resolve()
        target = (self.game_dir / "versions" / name).resolve()
        if target.parent != root:
            raise ServiceError("Версия находится вне папки versions — удаление отменено.")
        return target

    def uninstall_version(self, installed_id: str) -> str:
        """Delete a whole installed version folder from .minecraft/versions."""
        self.ensure_game_dir()
        target = self.version_folder(installed_id)
        if not target.is_dir():
            raise ServiceError(f"Версия {installed_id} не найдена.")
        # Never walk into a junction: a link is unlinked, its data is left alone.
        if is_reparse_point(target):
            raise ServiceError(f"Папка {installed_id} является ссылкой — удалите её вручную.")
        for attempt in range(4):
            try:
                shutil.rmtree(target)
                break
            except FileNotFoundError:
                break
            except OSError as exc:
                if attempt == 3:
                    raise ServiceError(
                        f"Не удалось удалить папку версии {installed_id}: "
                        "возможно, Minecraft или лаунчер ещё использует её."
                    ) from exc
                time.sleep(0.4 * (attempt + 1))
        logger.info("Версия удалена: %s", installed_id)
        return installed_id

    def dependent_versions(self, installed_id: str) -> list[str]:
        """Loader profiles that inherit from this version and would break."""
        return [
            profile.installed_id
            for profile in self.installed_profiles()
            if profile.installed_id != installed_id
            and (profile.base_version or "") == installed_id
        ]

    def profile_from_installed(self, installed_id: str, fallback_base: str = "") -> InstalledProfile:
        base = fallback_base
        loader = "vanilla"
        loader_version = ""

        json_path = self.game_dir / "versions" / installed_id / f"{installed_id}.json"
        if json_path.is_file():
            try:
                data = json.loads(json_path.read_text(encoding="utf-8-sig"))
                base = str(data.get("inheritsFrom") or base or installed_id)
            except (OSError, ValueError):
                base = base or installed_id
        elif not base:
            base = installed_id

        lower = installed_id.lower()
        if lower.startswith("fabric-loader-"):
            loader = "fabric"
            rest = installed_id[len("fabric-loader-"):]
            if base and rest.endswith("-" + base):
                loader_version = rest[: -(len(base) + 1)]
            else:
                loader_version = rest
            if not base:
                base = installed_id
        elif lower.startswith("quilt-loader-"):
            loader = "quilt"
            rest = installed_id[len("quilt-loader-"):]
            if base and rest.endswith("-" + base):
                loader_version = rest[: -(len(base) + 1)]
            else:
                loader_version = rest
            if not base:
                base = installed_id
        elif "-neoforge-" in installed_id:
            loader = "neoforge"
            parts = installed_id.split("-neoforge-", 1)
            base, loader_version = parts[0], parts[1]
        elif "-forge-" in installed_id:
            loader = "forge"
            parts = installed_id.split("-forge-", 1)
            base, loader_version = parts[0], parts[1]
        elif "optifine" in lower:
            loader = "optifine"
            if not base:
                match = re.search(r"(\d+\.\d+(?:\.\d+)?)", installed_id)
                if match:
                    base = match.group(1)
            match = re.search(r"optifine[_\-\s]*(.+)$", installed_id, re.IGNORECASE)
            loader_version = match.group(1).strip("_- ") if match else ""
        elif base == installed_id:
            loader = "vanilla"

        if loader == "vanilla":
            label = installed_id
        elif base and loader_version:
            pretty = {
                "fabric": "Fabric",
                "forge": "Forge",
                "quilt": "Quilt",
                "neoforge": "NeoForge",
                "optifine": "OptiFine",
            }.get(loader, loader.title())
            label = f"{base} · {pretty} {loader_version}"
        else:
            label = installed_id

        return InstalledProfile(
            installed_id=installed_id,
            mc_version=base or installed_id,
            loader=loader,
            loader_version=loader_version,
            label=label,
            base_version=base or installed_id,
        )

    # ---------------------------------------------------------------- versions

    def refresh_versions(self) -> list[VersionEntry]:
        return self.catalog.refresh()

    def latest_release(self) -> VersionEntry | None:
        return self.catalog.latest_release()

    # ------------------------------------------------------------ java runtime

    def runtime_component(self, minecraft_version: str) -> str:
        try:
            info = runtime.get_version_runtime_information(minecraft_version, self.game_dir)
            if info and info.get("name"):
                return str(info["name"])
        except Exception:
            logger.debug("Нет runtime-информации для %s", minecraft_version, exc_info=True)
        return self.guess_runtime_component(minecraft_version)

    @staticmethod
    def guess_runtime_component(minecraft_version: str) -> str:
        import re

        match = re.match(r"^(\d+)\.(\d+)(?:\.(\d+))?", minecraft_version or "")
        if not match:
            return "java-runtime-gamma"
        major = int(match.group(1))
        minor = int(match.group(2))
        patch = int(match.group(3) or 0)
        if major > 1:
            return "java-runtime-delta"
        if (major, minor, patch) >= (1, 20, 5):
            return "java-runtime-delta"
        if (major, minor, patch) >= (1, 18, 0):
            return "java-runtime-gamma"
        if (major, minor, patch) >= (1, 17, 0):
            return "java-runtime-alpha"
        return "jre-legacy"

    def installed_java(self) -> JavaRuntime | None:
        try:
            components = runtime.get_installed_jvm_runtimes(self.game_dir)
        except Exception:
            return None
        for component in components:
            path = runtime.get_executable_path(component, self.game_dir)
            if path and Path(path).is_file():
                return JavaRuntime(component, path)
        return None

    def mods_java_major(self) -> int:
        """Highest Java feature version required by the active build's mods."""
        try:
            return java_major_required_by_mods(self.game_dir / "mods")
        except Exception:
            logger.debug("Не удалось прочитать требования модов к Java", exc_info=True)
            return 0

    def _temurin_root(self, major: int) -> Path:
        return self.game_dir / "runtime" / f"java-runtime-temurin-{major}"

    def temurin_java_path(self, major: int) -> str | None:
        root = self._temurin_root(major)
        if not root.is_dir():
            return None
        for name in ("javaw.exe", "java.exe", "java"):
            for candidate in list(root.glob(f"*/bin/{name}")) + list(root.glob(f"bin/{name}")) + list(root.glob(f"*/Contents/Home/bin/{name}")):
                if candidate.is_file():
                    return str(candidate)
        return None

    def ensure_temurin_java(self, major: int, reporter: ProgressReporter) -> str:
        """Portable Temurin JRE for mods that require Java 22 or newer."""
        existing = self.temurin_java_path(major)
        if existing:
            logger.info("Java %s уже установлена: %s", major, existing)
            return existing
        platform_key = current_platform()
        os_name = {"windows": "windows", "macos": "mac", "linux": "linux"}.get(platform_key, "linux")
        arch = {"x86_64": "x64", "aarch64": "aarch64"}.get(machine_arch(), "x64")
        url = TEMURIN_BINARY_API.format(major=major, os_name=os_name, arch=arch)
        root = self._temurin_root(major)
        reporter.set_status(f"Java {major}: скачивание…")
        logger.info("Скачивание Temurin JRE %s: %s", major, url)
        TEMP_DIR.mkdir(parents=True, exist_ok=True)
        archive = TEMP_DIR / f"temurin-{major}.zip"
        try:
            with requests.get(url, stream=True, timeout=(10, 180), headers={"User-Agent": APP_NAME}) as response:
                response.raise_for_status()
                with open(archive, "wb") as handle:
                    for chunk in response.iter_content(1 << 16):
                        handle.write(chunk)
            reporter.set_status(f"Java {major}: распаковка…")
            import zipfile

            staging = root.parent / f"{root.name}-unpack"
            shutil.rmtree(staging, ignore_errors=True)
            staging.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(archive) as bundle:
                bundle.extractall(staging)
            shutil.rmtree(root, ignore_errors=True)
            staging.rename(root)
            if not IS_WINDOWS:
                chmod_runtime_tree(root)
            found = self.temurin_java_path(major)
            if found:
                logger.info("Java %s установлена: %s", major, found)
                return found
            raise ServiceError(f"В архиве Java {major} не найден исполняемый файл.")
        finally:
            archive.unlink(missing_ok=True)

    def ensure_java(self, minecraft_version: str, reporter: ProgressReporter, required_major: int | None = None) -> str:
        if required_major is None:
            required_major = self.mods_java_major()
        if int(required_major or 0) >= TEMURIN_MINIMUM_MAJOR:
            try:
                return self.ensure_temurin_java(int(required_major), reporter)
            except DownloadCancelled:
                raise
            except Exception as exc:
                logger.warning(
                    "Java %s установить не удалось (%s) — пробую штатный рантайм",
                    required_major,
                    exc,
                )
        component = self.runtime_component(minecraft_version)
        existing = runtime.get_executable_path(component, self.game_dir)
        if existing and Path(existing).is_file():
            logger.info("Java найдена: %s", existing)
            return existing

        reporter.set_status(f"Java {component}: проверка…")
        download_error: Exception | None = None
        try:
            logger.info("Установка Java runtime %s в %s", component, self.game_dir)
            runtime.install_jvm_runtime(
                component,
                self.game_dir,
                callback=reporter.callbacks("Java"),
            )
            # Downloaded JREs unpack from archives that may have lost the
            # execute bit: chmod the runtime's bin/ on Linux/macOS.
            if not IS_WINDOWS:
                chmod_runtime_tree(self.game_dir / "runtime" / component)
            existing = runtime.get_executable_path(component, self.game_dir)
            if existing and Path(existing).is_file():
                logger.info("Java установлена: %s", existing)
                return existing
        except DownloadCancelled:
            if not runtime.get_executable_path(component, self.game_dir):
                shutil.rmtree(self.game_dir / "runtime" / component, ignore_errors=True)
            raise
        except Exception as exc:
            download_error = exc
            logger.exception("Автоскачивание Java %s не удалось", component)

        system_java = self._find_system_java()
        if system_java:
            reporter.set_status("Использую системную Java (автоскачивание не удалось)")
            logger.warning("Использую системную Java: %s", system_java)
            return system_java

        reason = f" ({download_error})" if download_error else ""
        raise ServiceError(
            "Не удалось установить Java автоматически"
            + reason
            + ". Проверьте интернет и свободное место, либо установите Java вручную."
        )

    @staticmethod
    def _find_system_java() -> str | None:
        # javaw.exe/java.exe on Windows, java on Linux/macOS.
        candidates: list[str] = []
        system = find_system_java()
        if system:
            candidates.append(system)
        found = shutil.which("java")
        if found:
            candidates.append(found)
        try:
            candidates.append(utils.get_java_executable())
        except Exception:
            pass
        for candidate in candidates:
            if not candidate:
                continue
            if Path(candidate).is_file():
                return candidate
            resolved = shutil.which(candidate)
            if resolved:
                return resolved
        return None

    # ------------------------------------------------------------- installation

    def _sweep_partials(self, *dirs: Path) -> None:
        """Delete half-downloaded install artifacts after a cancellation."""
        for directory in dirs:
            try:
                if directory.is_dir():
                    shutil.rmtree(directory, ignore_errors=True)
            except OSError:
                logger.debug("Не удалось убрать %s", directory, exc_info=True)
        root = self.game_dir / "versions"
        try:
            for tmp in root.glob("*/versions/*.tmp"):
                tmp.unlink(missing_ok=True)
        except OSError:
            logger.debug("Не удалось прочистить временные файлы установки", exc_info=True)

    def install_vanilla(self, version: str, reporter: ProgressReporter) -> str:
        self.ensure_game_dir()
        reporter.set_status(f"Minecraft {version}: установка…")
        logger.info("Установка vanilla %s", version)
        try:
            install.install_minecraft_version(
                version,
                self.game_dir,
                callback=reporter.callbacks(),
            )
        except DownloadCancelled:
            # minecraft-launcher-lib marks a version installed from its json
            # alone, so a cancelled client.jar has to disappear completely.
            self._sweep_partials(self.game_dir / "versions" / version)
            raise
        logger.info("Vanilla %s установлена", version)
        return version

    def install_loader(
        self,
        loader: str,
        minecraft_version: str,
        loader_version: str | None,
        reporter: ProgressReporter,
    ) -> str:
        if loader == "optifine":
            return self.install_optifine(minecraft_version, loader_version, reporter)
        # Forge + OptiFine and Fabric + OptiFine are real loader profiles; the
        # OptiFine side lives as a mod inside the build, added by the bridge.
        loader = COMBINED_BASE.get(loader, loader)
        try:
            ml = mod_loader.get_mod_loader(loader)
        except ValueError as exc:
            raise ServiceError(f"Неизвестный мод-лоадер: {loader}") from exc

        if not ml.is_minecraft_version_supported(minecraft_version):
            raise ServiceError(
                f"{ml.get_name()} пока не поддерживает Minecraft {minecraft_version}. "
                "Выберите другую версию игры."
            )

        if not self.is_installed(minecraft_version):
            self.install_vanilla(minecraft_version, reporter)

        if loader == "fabric" and not loader_version:
            loader_version = modpack_catalog.latest_stable_fabric_loader(minecraft_version) or None
        java = self.ensure_java(minecraft_version, reporter)
        reporter.set_status(f"{ml.get_name()} {loader_version or ''}: установка…".strip())
        logger.info(
            "Установка %s %s для Minecraft %s",
            ml.get_name(),
            loader_version or "(latest)",
            minecraft_version,
        )
        try:
            installed_id = ml.install(
                minecraft_version,
                self.game_dir,
                loader_version=loader_version or None,
                callback=reporter.callbacks(ml.get_name()),
                java=java,
            )
        except DownloadCancelled:
            self._sweep_partials()
            raise
        logger.info("Установлено: %s", installed_id)
        return installed_id

    def upgrade_fabric_loader(self, profile: InstalledProfile, reporter: ProgressReporter) -> InstalledProfile:
        """Bring an already installed Fabric build up to the newest stable loader."""
        if COMBINED_BASE.get(profile.loader, profile.loader) != "fabric":
            return profile
        base = profile.mc_version or profile.base_version
        if not base:
            return profile
        latest = modpack_catalog.latest_stable_fabric_loader(base)
        if not modpack_catalog.fabric_loader_outdated(profile.loader_version, latest):
            return profile
        logger.info(
            "Fabric Loader для Minecraft %s: %s → %s",
            base,
            profile.loader_version or "(неизвестно)",
            latest,
        )
        reporter.set_status(f"Fabric Loader {latest}: обновление…")
        try:
            installed_id = self.install_loader("fabric", base, latest, reporter)
        except DownloadCancelled:
            raise
        except Exception:
            logger.warning("Не удалось обновить Fabric Loader до %s", latest, exc_info=True)
            return profile
        return self.profile_from_installed(installed_id, fallback_base=base)

    def prepare_profile(self, profile: InstalledProfile, reporter: ProgressReporter) -> InstalledProfile:
        base = profile.mc_version or profile.base_version or profile.installed_id
        installed = self.is_installed(profile.installed_id)

        if not installed:
            if profile.loader == "optifine":
                installed_id = self.install_optifine(
                    base, profile.loader_version or None, reporter
                )
                return self.profile_from_installed(installed_id, fallback_base=base)
            if profile.loader in ("fabric", "forge", "quilt", "neoforge") and base:
                installed_id = self.install_loader(
                    profile.loader,
                    base,
                    profile.loader_version or None,
                    reporter,
                )
                return self.profile_from_installed(installed_id, fallback_base=base)
            if base:
                self.install_vanilla(base, reporter)
                profile = InstalledProfile(
                    installed_id=base,
                    mc_version=base,
                    loader="vanilla",
                    loader_version="",
                    label=base,
                )
            else:
                raise ServiceError("Не выбрана версия Minecraft.")

        profile = self.upgrade_fabric_loader(profile, reporter)
        reporter.set_status("Проверка Java…")
        self.ensure_java(base or profile.installed_id, reporter)
        return profile

    def available_loader_versions(self, loader: str, minecraft_version: str) -> list[str]:
        loader = COMBINED_BASE.get(loader, loader)
        if loader == "optifine":
            return [str(item.get("label") or "") for item in self.optifine_versions(minecraft_version)]
        loader = COMBINED_BASE.get(loader, loader)
        ml = mod_loader.get_mod_loader(loader)
        if not ml.is_minecraft_version_supported(minecraft_version):
            raise ServiceError(
                f"{ml.get_name()} не поддерживает Minecraft {minecraft_version}."
            )
        versions = ml.get_loader_versions(minecraft_version, True)
        return [v for v in versions if v]

    def optifine_versions(self, minecraft_version: str, force: bool = False) -> list[dict[str, Any]]:
        try:
            return optifine.versions_for(minecraft_version, force=force)
        except Exception as exc:
            raise ServiceError(friendly_error(exc)) from exc

    def install_optifine(
        self,
        minecraft_version: str,
        optifine_version: str | None,
        reporter: ProgressReporter,
    ) -> str:
        self.ensure_game_dir()
        versions = self.optifine_versions(minecraft_version)
        if not versions:
            raise ServiceError(
                f"OptiFine не выпускается для Minecraft {minecraft_version}. Выберите другую версию."
            )
        try:
            entry = optifine.resolve(minecraft_version, optifine_version or "")
        except Exception as exc:
            raise ServiceError(friendly_error(exc)) from exc

        if not self.is_installed(minecraft_version):
            self.install_vanilla(minecraft_version, reporter)
        java = self.ensure_java(minecraft_version, reporter)

        reporter.set_status(f"OptiFine {entry['label']}: загрузка установщика…")
        work_dir = TEMP_DIR / f"optifine-{int(time.time())}"
        try:
            jar = optifine.download_installer(entry, work_dir)
            reporter.set_status(f"OptiFine {entry['label']}: установка…")
            installed_id = optifine.install(self.game_dir, java, entry, jar, reporter.set_status)
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)
        logger.info("OptiFine установлен: %s", installed_id)
        return installed_id

    def latest_loader_version(self, loader: str, minecraft_version: str) -> str:
        ml = mod_loader.get_mod_loader(loader)
        return ml.get_latest_loader_version(minecraft_version)

    # ------------------------------------------------------------------ launch

    def build_command(
        self,
        profile: InstalledProfile,
        nickname: str,
        ram_mb: int,
        java_path: str,
        server: str = "",
        server_port: int | str | None = None,
        javaagent: str = "",
        extra_jvm: list[str] | None = None,
    ) -> list[str]:
        valid, error = validate_nickname(nickname)
        if not valid:
            raise ServiceError(error)

        if not self.is_installed(profile.installed_id):
            raise ServiceError(
                f"Версия {profile.installed_id or profile.mc_version} не установлена. "
                "Нажмите «Играть» ещё раз, чтобы лаунчер установил её."
            )

        ram_mb = max(1024, int(ram_mb))
        xms = min(1024, ram_mb // 2)
        options: dict[str, Any] = {
            "username": nickname,
            "uuid": offline_uuid(nickname),
            "token": "0",
            "executablePath": java_path,
            "defaultExecutablePath": java_path,
            "launcherName": APP_NAME,
            "launcherVersion": APP_VERSION,
            "gameDirectory": str(self.game_dir),
            "jvmArguments": [
                *([javaagent] if javaagent else []),
                *(extra_jvm or []),
                f"-Xmx{ram_mb}M",
                f"-Xms{xms}M",
                "-XX:+UseG1GC",
                "-XX:+ParallelRefProcEnabled",
                "-XX:MaxGCPauseMillis=200",
                "-XX:+UnlockExperimentalVMOptions",
                "-XX:+DisableExplicitGC",
                "-Dfile.encoding=UTF-8",
            ],
        }
        server = (server or "").strip()
        if server:
            options["server"] = server
            if server_port:
                options["port"] = str(server_port)
        command = mll.command.get_minecraft_command(
            profile.installed_id,
            self.game_dir,
            options,
        )
        logger.info(
            "Команда запуска: %s, версия %s, Java %s, RAM %s МБ",
            nickname,
            profile.installed_id,
            java_path,
            ram_mb,
        )
        return command

    def spawn_game(
        self,
        command: list[str],
        on_output: Callable[[str], None],
        on_exit: Callable[[int], None],
    ) -> tuple[subprocess.Popen, Path]:
        self.ensure_game_dir()
        log_path = LOGS_DIR / f"game-{datetime.now():%Y%m%d-%H%M%S}.log"
        creationflags = creation_flags()

        log_file = open(log_path, "w", encoding="utf-8", errors="replace")
        log_file.write(f"=== {APP_NAME} {APP_VERSION} ===\n")
        log_file.write(f"Время: {datetime.now():%d.%m.%Y %H:%M:%S}\n")
        log_file.write(f"Команда: {subprocess.list2cmdline(command)}\n\n")
        log_file.flush()

        try:
            # Redirect the child straight into the log file.  This way the game
            # keeps its own handle and continues safely if the launcher is
            # closed while Minecraft is running.
            process = subprocess.Popen(
                command,
                cwd=str(self.game_dir),
                stdout=log_file,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                creationflags=creationflags,
            )
        finally:
            try:
                log_file.close()
            except Exception:
                pass

        logger.info("Игра запущена, PID %s, лог %s", process.pid, log_path)

        def tail() -> None:
            try:
                with open(log_path, "r", encoding="utf-8", errors="replace") as reader:
                    reader.seek(0, os.SEEK_END)
                    while True:
                        line = reader.readline()
                        if line:
                            text = line.rstrip("\r\n")
                            if text.strip():
                                try:
                                    on_output(text)
                                except Exception:
                                    logger.debug("Ошибка в on_output", exc_info=True)
                            continue
                        if process.poll() is not None:
                            remainder = reader.read()
                            if remainder.strip():
                                for extra in remainder.splitlines():
                                    if extra.strip():
                                        try:
                                            on_output(extra)
                                        except Exception:
                                            logger.debug("Ошибка в on_output", exc_info=True)
                            break
                        time.sleep(0.12)
                code = process.wait()
                logger.info("Игра завершена с кодом %s", code)
                try:
                    on_exit(int(code))
                except Exception:
                    logger.exception("Ошибка в on_exit")
            except Exception:
                logger.exception("Ошибка чтения лога игры")
                try:
                    on_exit(int(process.wait()))
                except Exception:
                    pass

        threading.Thread(target=tail, name="game-output", daemon=True).start()
        return process, log_path


def friendly_error(exc: BaseException) -> str:
    name = type(exc).__name__
    text = str(exc).strip()
    if isinstance(exc, ServiceError):
        return text
    if "ConnectionError" in name or "ConnectTimeout" in name or "ReadTimeout" in name or "Timeout" in name:
        return "Нет подключения к серверам загрузки. Проверьте интернет и попробуйте снова."
    if isinstance(exc, PermissionError):
        return "Нет доступа к папке игры. Выберите другую папку или запустите лаунчер от администратора."
    if isinstance(exc, FileNotFoundError):
        return "Не найден нужный файл. Попробуйте переустановить версию."
    if "UnsupportedVersion" in name:
        return "Эта версия Minecraft не поддерживается выбранным мод-лоадером."
    if "VersionNotFound" in name:
        return "Версия Minecraft не найдена в списке загрузок."
    if "CalledProcessError" in name or "ExternalProgramError" in name:
        return "Установщик мод-лоадера завершился с ошибкой. Подробности сохранены в launcher.log."
    if "HTTPError" in name:
        return "Сервер загрузки вернул ошибку. Попробуйте позже."
    if text:
        return text
    return "Неизвестная ошибка. Подробности сохранены в launcher.log."


def error_details(exc: BaseException) -> str:
    return "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
