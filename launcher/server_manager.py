from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

import requests

from .config import EXE_DIR, LOGS_DIR
from .minecraft import IS_WINDOWS, creation_flags, make_executable, stop_process
from .server import playit_binary_name, playit_binary_path, playit_binary_url
from .service import DownloadCancelled, LauncherService, ProgressReporter, ServiceError


logger = logging.getLogger("nova.server")

MANIFEST_URL = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
# Strictly EU edge for lowest latency in RU/CIS when using Pinggy fallback.
PINGGY_TARGETS = ("tcp@eu.a.pinggy.io",)
PINGGY_SSH_PORT = "443"
PINGGY_ADDRESS = re.compile(r"tcp://([a-zA-Z0-9.-]+:\d+)")
PLAYIT_API_BASE = "https://api.playit.gg"
PLAYIT_ADDRESS = re.compile(
    r"([a-zA-Z0-9.-]+\.(?:joinmc\.link|at\.ply\.gg|tcp\.ply\.gg|playit\.gg)(?::\d+)?)"
)
PLAYIT_CLAIM_URL = re.compile(r"(https://playit\.gg/claim/[a-zA-Z0-9-]+)")
PLAYIT_REGIONS: tuple[tuple[str, str], ...] = (
    ("auto", "Авто (ближайший узел)"),
    ("europe", "Европа (Auto EU)"),
    ("germany", "Германия (Frankfurt)"),
    ("poland", "Польша (Warsaw)"),
    ("sweden", "Швеция (Stockholm)"),
    ("united-kingdom", "Великобритания (London)"),
    ("romania", "Румыния (Bucharest)"),
    ("global", "Глобальный"),
)
USER_AGENT = "NOVA-Launcher/1.0 (Minecraft server helper)"

SERVER_CORES = (
    "vanilla",
    "fabric",
    "forge",
    "paper",
    "purpur",
    "spigot",
    "neoforge",
    "quilt",
)
SERVER_CORE_LABELS = {
    "vanilla": "Vanilla",
    "fabric": "Fabric",
    "forge": "Forge",
    "paper": "Paper",
    "purpur": "Purpur",
    "spigot": "Spigot",
    "neoforge": "NeoForge",
    "quilt": "Quilt",
}
# Bukkit-style cores load mods from plugins/ and accept SkinsRestorer.
PLUGIN_CORES = ("paper", "purpur", "spigot")
FABRIC_LOADER_API = "https://meta.fabricmc.net/v2/versions/loader"
FABRIC_INSTALLER_API = "https://meta.fabricmc.net/v2/versions/installer"
FORGE_PROMOTIONS_URL = "https://files.minecraftforge.net/net/minecraftforge/forge/promotions_slim.json"
FORGE_MAVEN_BASE = "https://maven.minecraftforge.net/net/minecraftforge/forge"
FORGE_METADATA_URL = FORGE_MAVEN_BASE + "/maven-metadata.xml"
PAPER_API = "https://fill.papermc.io/v3"
PURPUR_API = "https://api.purpurmc.org/v2/purpur"
SPIGOT_CDN = "https://download.getbukkit.org/spigot"
QUILT_INSTALLER_API = "https://meta.quiltmc.org/v3/versions/installer"
QUILT_MAVEN = "https://maven.quiltmc.org/repository/release/org/quiltmc/quilt-installer"
NEOFORGE_VERSIONS_API = "https://maven.neoforged.net/api/maven/versions/releases/net/neoforged/neoforge"
NEOFORGE_MAVEN = "https://maven.neoforged.net/releases/net/neoforged/neoforge"
SKINSRESTORER_PROJECT = "skinsrestorer"
MODRINTH_API = "https://api.modrinth.com/v2"
TUNNEL_RETRY_SECONDS = 3
# ipconfig is slow, so LAN/Radmin addresses are cached this long.
LAN_CACHE_SECONDS = 60
# SkinsRestorer customskins are re-published at most this often while running.
SKIN_RESEED_SECONDS = 30
# Aikar's G1GC flags: long-lived servers stop hitching for two seconds when
# the collector runs, which is what players feel as rubber-banding.
JVM_FLAGS = (
    "-XX:+UseG1GC",
    "-XX:+ParallelRefProcEnabled",
    "-XX:MaxGCPauseMillis=200",
    "-XX:+UnlockExperimentalVMOptions",
    "-XX:+DisableExplicitGC",
    "-XX:+AlwaysPreTouch",
    "-XX:G1NewSizePercent=30",
    "-XX:G1MaxNewSizePercent=40",
    "-XX:G1HeapRegionSize=8M",
    "-XX:G1ReservePercent=20",
    "-XX:G1HeapWastePercent=5",
    "-XX:G1MixedGCCountTarget=4",
    "-XX:InitiatingHeapOccupancyPercent=15",
    "-XX:G1MixedGCLiveThresholdPercent=90",
    "-XX:G1RSetUpdatingPauseTimePercent=5",
    "-XX:SurvivorRatio=32",
    "-XX:+PerfDisableSharedMem",
    "-XX:MaxTenuringThreshold=1",
    "-Dfile.encoding=UTF-8",
)

DEFAULT_VIEW_DISTANCE = 7
MIN_VIEW_DISTANCE = 5
MAX_VIEW_DISTANCE = 12
SIMULATION_DISTANCE = 5

# Server-side optimisation mods pulled from Modrinth when a modded server is
# created.  Lithium/Krypton/FerriteCore cut tick time and GC churn on Fabric;
# ModernFix does the same job on Forge/NeoForge.
SERVER_OPTIMIZERS: dict[str, tuple[str, ...]] = {
    "fabric": ("lithium", "ferrite-core", "krypton"),
    "quilt": ("lithium", "ferrite-core", "krypton"),
    "forge": ("ferrite-core", "modernfix"),
    "neoforge": ("ferrite-core", "modernfix"),
}
# Client-only mods must never land in the server mods/ folder: they crash a
# dedicated server or only burn RAM there.  Matched against file names.
SERVER_CLIENT_ONLY_MODS = (
    "sodium",
    "sodiumextra",
    "iris",
    "oculus",
    "entityculling",
    "modmenu",
    "optifine",
    "optifabric",
    "continuity",
    "indium",
    "zoomify",
    "bobby",
    "reshade",
    "shader",
)

# The asset for the current OS/arch (playit-windows-x86_64.exe,
# playit-linux-amd64 / -aarch64, playit-darwin-amd64 / -arm64) is resolved by
# launcher.server so one download pipeline covers all three platforms.
PLAYIT_BINARY = playit_binary_name()
TUNNEL_MODES = ("auto", "playit", "pinggy", "lan")


def normalize_core(value: str) -> str:
    core = str(value or "vanilla").strip().lower()
    return core if core in SERVER_CORES else "vanilla"


@dataclass
class ServerState:
    running: bool = False
    starting: bool = False
    version: str = ""
    core: str = "vanilla"
    local_port: int = 0
    public_host: str = ""
    public_port: int = 0
    message: str = "Сервер не запущен"
    error: str = ""
    log_tail: str = ""
    directory: str = ""
    tunnel: str = ""
    tunnel_label: str = ""
    tunnel_ping_ms: int | None = None
    playit_claim_url: str = ""
    playit_linked: bool = False
    lan_addresses: tuple[tuple[str, str], ...] = ()

    @property
    def public_address(self) -> str:
        if self.public_host and self.public_port:
            return f"{self.public_host}:{self.public_port}"
        return ""

    @property
    def ready_for_friends(self) -> bool:
        return bool(self.running and self.public_address)


class ServerManager:
    """Downloads, launches and stops a dedicated Vanilla/Fabric/Forge server.

    The server is exposed through a free Pinggy TCP tunnel created by the
    OpenSSH client that ships with Windows.  Everything (jar, world, logs,
    Java runtime) stays on drive D: or next to the launcher, never in AppData.
    """

    START_TIMEOUT = 180
    TUNNEL_TIMEOUT = 45

    def __init__(self, service: LauncherService):
        self.service = service
        self.config = service.config
        self._lock = threading.RLock()
        self._state = ServerState()
        self._process: subprocess.Popen | None = None
        self._tunnel_process: subprocess.Popen | None = None
        self._server_log: Path | None = None
        self._server_lines: deque[str] = deque(maxlen=150)
        self._tunnel_lines: deque[str] = deque(maxlen=80)
        self._server_ready = threading.Event()
        self._tunnel_ready = threading.Event()
        self._stopping = False
        self._tunnel_stopping = False
        self._reader_thread: threading.Thread | None = None
        self._tunnel_thread: threading.Thread | None = None
        self._tunnel_watch_thread: threading.Thread | None = None
        self._tunnel_watch_stop = threading.Event()
        # Set by the bridge: a zero-argument callable returning list[Skin].
        self.skin_provider = None
        self._skins_seeded_at = 0.0
        # "pinggy" | "playit": which address format the reader looks for.
        self._tunnel_kind = "pinggy"
        self._lan_cache: tuple[float, tuple[tuple[str, str], ...]] = (0.0, ())

    # ------------------------------------------------------------------ state
    def state(self) -> ServerState:
        with self._lock:
            return replace(self._state)

    @property
    def is_running(self) -> bool:
        with self._lock:
            return bool(self._state.running and self._process and self._process.poll() is None)

    @property
    def server_dir(self) -> Path:
        with self._lock:
            raw = self._state.directory
        if raw:
            return Path(raw)
        return self.config.game_dir / "servers"

    def _update(self, **values) -> None:
        with self._lock:
            for key, value in values.items():
                setattr(self._state, key, value)

    def _tail_server(self, count: int = 14) -> str:
        with self._lock:
            lines = list(self._server_lines)[-count:]
        return "\n".join(lines)

    def _tail_tunnel(self, count: int = 10) -> str:
        with self._lock:
            lines = list(self._tunnel_lines)[-count:]
        return "\n".join(lines)

    # -------------------------------------------------------------- start/stop
    def start(
        self,
        version: str,
        core: str,
        ram_mb: int,
        accept_eula: bool,
        reporter: ProgressReporter,
    ) -> ServerState:
        version = self._validate_version(version)
        core = normalize_core(core)
        if not accept_eula:
            raise ServiceError("Подтвердите согласие с EULA Minecraft — без этого сервер не запустится.")

        with self._lock:
            if self._state.running or self._state.starting:
                raise ServiceError("Сервер уже запущен или запускается.")
            self._stopping = False
            self._tunnel_stopping = False
            self._server_lines.clear()
            self._tunnel_lines.clear()
            self._server_ready.clear()
            self._tunnel_ready.clear()
            self._state = ServerState(
                starting=True,
                version=version,
                core=core,
                message=f"Подготовка сервера {SERVER_CORE_LABELS[core]}…",
            )

        try:
            command = self._prepare(version, core, int(ram_mb), accept_eula, reporter)
            self._start_java(version, core, command, reporter)
            self._wait_until_ready()
            # A dead tunnel must never kill a working world: the Java server
            # stays up and the watchdog keeps retrying in the background.
            tunnel_error = ""
            try:
                self._start_tunnel()
            except ServiceError as exc:
                tunnel_error = str(exc)
                logger.warning("Сервер запущен без туннеля: %s", exc)
                self._cleanup_tunnel_attempt()
                self._watch_tunnel()
            state = self.state()
            if tunnel_error:
                self._update(
                    running=True,
                    starting=False,
                    message="Сервер работает локально · туннель переподключится.",
                    error=tunnel_error,
                )
            elif state.public_address:
                self._update(
                    running=True,
                    starting=False,
                    message=f"Сервер работает · {state.public_address}",
                    error="",
                )
            else:
                # Playit.gg is waiting for the one-time claim confirmation.
                self._update(running=True, starting=False, error="")
            logger.info(
                "Сервер %s Minecraft %s запущен: локально :%s, публично %s",
                core,
                version,
                state.local_port,
                state.public_address,
            )
            return self.state()
        except Exception:
            logger.exception("Не удалось запустить сервер")
            self._cleanup_failed_start()
            raise

    @staticmethod
    def _validate_version(version: str) -> str:
        version = (version or "").strip()
        if not version:
            raise ServiceError("Выберите версию Minecraft для сервера.")
        if not re.fullmatch(r"[0-9A-Za-z._-]{1,40}", version):
            raise ServiceError("Некорректная версия Minecraft.")
        return version

    @staticmethod
    def _clamp_view_distance(value) -> int:
        try:
            number = int(value)
        except (TypeError, ValueError):
            return DEFAULT_VIEW_DISTANCE
        return max(MIN_VIEW_DISTANCE, min(MAX_VIEW_DISTANCE, number))

    def server_directory(self, version: str, core: str = "vanilla") -> Path:
        version = self._validate_version(version)
        return self.config.game_dir / "servers" / f"{normalize_core(core)}-{version}"

    def mods_directory(self, version: str, core: str = "vanilla") -> Path:
        path = self.server_directory(version, core) / "mods"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def open_mods(self, version: str, core: str = "vanilla") -> None:
        try:
            self.service.open_path(self.mods_directory(version, core))
        except OSError as exc:
            raise ServiceError(f"Не удалось открыть папку модов сервера: {exc}") from exc

    def _prepare(
        self,
        version: str,
        core: str,
        ram_mb: int,
        accept_eula: bool,
        reporter: ProgressReporter,
    ) -> list[str]:
        server_dir = self.server_directory(version, core)
        server_dir.mkdir(parents=True, exist_ok=True)
        (server_dir / "mods").mkdir(exist_ok=True)
        if core in PLUGIN_CORES:
            # Paper / Purpur / Spigot load their addons from plugins/.
            (server_dir / "plugins").mkdir(exist_ok=True)

        eula = server_dir / "eula.txt"
        eula.write_text(
            "# Generated by NOVA Launcher after the user accepted Minecraft EULA.\n"
            "eula=true\n",
            encoding="utf-8",
        )

        port = self._choose_port()
        self._update(directory=str(server_dir), local_port=port)
        self.config.update_server_settings(
            version=version, core=core, ram_mb=ram_mb, eula=True, port=port
        )
        try:
            self.config.save()
        except OSError:
            logger.exception("Не удалось сохранить настройки сервера")

        settings = self.config.server_settings
        properties_path = server_dir / "server.properties"
        values = {
            "server-port": str(port),
            "server-ip": "",
            "online-mode": "false",
            "motd": f"NOVA {SERVER_CORE_LABELS[core]} {version}",
            "max-players": str(int(settings.get("max_players", 10))),
            "enable-command-block": "false",
            "white-list": "false",
            "enforce-secure-profile": "false",
            "spawn-protection": "0",
        }
        # Values tuned for a 2–4 GB home server: fewer chunks simulated means
        # stable TPS and no block-breaking delay when friends join together.
        view_distance = self._clamp_view_distance(settings.get("view_distance"))
        values["view-distance"] = str(view_distance)
        values["simulation-distance"] = str(SIMULATION_DISTANCE)
        values["network-compression-threshold"] = "256"
        values["sync-chunk-writes"] = "false"
        values["entity-broadcast-range-percentage"] = "80"
        self._write_properties(properties_path, values)
        if not accept_eula:
            raise ServiceError("EULA Minecraft не подтверждена.")

        reporter.set_status("Проверка Java для сервера…")
        java = self.service.ensure_java(version, reporter)
        memory = self._memory_flags(ram_mb)

        if core in PLUGIN_CORES:
            # SkinsRestorer shows the skin each player picked in NOVA, even
            # without a Minecraft license.  Best effort: never blocks a server.
            self._ensure_skinsrestorer(server_dir, version, reporter)
            self._seed_custom_skins(server_dir)

        if core in SERVER_OPTIMIZERS:
            # Lithium/Krypton/FerriteCore (or FerriteCore/ModernFix) cut tick
            # and GC time; client-only jars are parked outside mods/.
            self._ensure_optimizers(server_dir, version, core, reporter)
            self._prune_client_mods(server_dir, reporter)

        if core == "fabric":
            loader, installer = self._fabric_versions(version)
            jar_path = server_dir / "fabric-server-launch.jar"
            marker = server_dir / "fabric-loader-version.txt"
            stamp = f"{loader}+{installer}"
            if not (
                jar_path.is_file()
                and jar_path.stat().st_size > 100_000
                and marker.is_file()
                and marker.read_text(encoding="utf-8").strip() == stamp
            ):
                url = f"{FABRIC_LOADER_API}/{version}/{loader}/{installer}/server/jar"
                self._download_file(
                    url, jar_path, reporter, f"Fabric server launcher {loader}", min_size=100_000
                )
                marker.write_text(stamp + "\n", encoding="utf-8")
            return [java, *memory, *JVM_FLAGS, "-jar", jar_path.name, "nogui"]

        if core in ("paper", "purpur"):
            jar_path = server_dir / f"{core}-server.jar"
            self._download_purpur_like(core, version, jar_path, reporter)
            return [java, *memory, *JVM_FLAGS, "-jar", jar_path.name, "nogui"]

        if core == "spigot":
            jar_path = server_dir / "spigot-server.jar"
            self._download_file(
                f"{SPIGOT_CDN}/spigot-{version}.jar",
                jar_path,
                reporter,
                f"Spigot {version}",
                min_size=100_000,
            )
            return [java, *memory, *JVM_FLAGS, "-jar", jar_path.name, "nogui"]

        if core == "quilt":
            jar_path = self._ensure_quilt(server_dir, version, java, reporter)
            return [java, *memory, *JVM_FLAGS, "-jar", jar_path.name, "nogui"]

        if core == "forge":
            forge_version = self._forge_version(version)
            self._ensure_forge(server_dir, version, forge_version, java, reporter)
            return self._forge_command(server_dir, version, forge_version, java, ram_mb)

        if core == "neoforge":
            neo_version = self._neoforge_version(version)
            self._ensure_neoforge(server_dir, neo_version, java, reporter)
            return self._neoforge_command(server_dir, neo_version, java, ram_mb)

        jar_path = server_dir / "server.jar"
        reporter.set_status(f"Minecraft {version}: поиск server.jar…")
        self._download_server_jar(version, jar_path, reporter)
        return [java, *memory, *JVM_FLAGS, "-jar", jar_path.name, "nogui"]

    # ------------------------------------------------------------ core jars
    def _download_purpur_like(
        self,
        core: str,
        version: str,
        jar_path: Path,
        reporter: ProgressReporter,
    ) -> None:
        """Paper and Purpur publish a runnable server jar per build."""
        if jar_path.is_file() and jar_path.stat().st_size > 100_000:
            return
        label = SERVER_CORE_LABELS[core]
        reporter.set_status(f"{label} {version}: поиск сборки…")
        if core == "purpur":
            meta = self._http_json(f"{PURPUR_API}/{version}/latest")
            build = str((meta or {}).get("build") or "") if isinstance(meta, dict) else ""
            url = f"{PURPUR_API}/{version}/{build}/download" if build else ""
        else:
            data = self._http_json(f"{PAPER_API}/projects/paper/versions/{version}/builds/latest")
            downloads = data.get("downloads") if isinstance(data, dict) else None
            build = downloads.get("server:default") if isinstance(downloads, dict) else None
            url = str((build or {}).get("url") or "")
        if not url:
            raise ServiceError(
                f"{label} для Minecraft {version} не найден. Выберите другое ядро или версию."
            )
        self._download_file(url, jar_path, reporter, f"{label} {version}", min_size=100_000)

    def _quilt_installer(self, reporter: ProgressReporter) -> Path:
        tools = EXE_DIR / "tools"
        tools.mkdir(parents=True, exist_ok=True)
        try:
            items = self._http_json(QUILT_INSTALLER_API)
            version = str((items or [{}])[0].get("version") or "")
        except ServiceError:
            version = ""
        if not version:
            raise ServiceError("Не удалось получить версию Quilt installer.")
        jar = tools / f"quilt-installer-{version}.jar"
        self._download_file(
            f"{QUILT_MAVEN}/{version}/quilt-installer-{version}.jar",
            jar,
            reporter,
            f"Quilt installer {version}",
            min_size=100_000,
        )
        return jar

    def _ensure_quilt(
        self,
        server_dir: Path,
        version: str,
        java: str,
        reporter: ProgressReporter,
    ) -> Path:
        """Run the official Quilt installer once, then reuse its launch jar."""
        launch = server_dir / "quilt-server-launch.jar"
        if launch.is_file() and launch.stat().st_size > 10_000:
            return launch
        installer = self._quilt_installer(reporter)
        reporter.set_status("Установка Quilt сервера…")
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        log_path = LOGS_DIR / f"quilt-install-{version}-{datetime.now():%Y%m%d-%H%M%S}.log"
        command = [
            java,
            "-jar",
            str(installer),
            "install",
            "server",
            version,
            f"--install-dir={server_dir}",
            "--create-scripts",
        ]
        creationflags = creation_flags()
        with open(log_path, "w", encoding="utf-8", errors="replace") as handle:
            handle.write(f"Command: {subprocess.list2cmdline(command)}\n\n")
            handle.flush()
            try:
                result = subprocess.run(
                    command,
                    cwd=str(server_dir),
                    stdin=subprocess.DEVNULL,
                    stdout=handle,
                    stderr=subprocess.STDOUT,
                    timeout=900,
                    creationflags=creationflags,
                )
            except subprocess.TimeoutExpired as exc:
                raise ServiceError("Quilt installer не завершился за 15 минут.") from exc
        if result.returncode != 0 or not launch.is_file():
            raise ServiceError(
                "Quilt сервер не установлен."
                + (f"\n\n{self._tail_file(log_path)}" if log_path.is_file() else "")
            )
        logger.info("Quilt сервер установлен: %s", launch)
        return launch

    def _neoforge_version(self, version: str) -> str:
        """Latest NeoForge release matching the Minecraft version."""
        match = re.match(r"^(\d+)\.(\d+)(?:\.(\d+))?", version or "")
        if not match:
            raise ServiceError(f"Не определяет версию NeoForge для Minecraft {version}.")
        major, minor = int(match.group(1)), int(match.group(2))
        if major == 1:
            prefix = f"{minor}.{match.group(3) or '0'}"
        else:
            prefix = version if match.group(3) else f"{version}.0"
        data = self._http_json(NEOFORGE_VERSIONS_API)
        items = data.get("versions") if isinstance(data, dict) else None
        candidates = [
            str(item)
            for item in (items or [])
            if str(item).startswith(prefix + ".") or str(item) == prefix
        ]
        if not candidates:
            raise ServiceError(
                f"NeoForge для Minecraft {version} не найден. Выберите Fabric, Forge или Paper."
            )
        return max(candidates, key=self._version_sort_key)

    def _ensure_neoforge(
        self,
        server_dir: Path,
        neo_version: str,
        java: str,
        reporter: ProgressReporter,
    ) -> None:
        args_dir = server_dir / "libraries" / "net" / "neoforged" / "neoforge" / neo_version
        if (args_dir / "win_args.txt").is_file() or (args_dir / "unix_args.txt").is_file():
            return
        installer = server_dir / f"neoforge-{neo_version}-installer.jar"
        url = f"{NEOFORGE_MAVEN}/{neo_version}/neoforge-{neo_version}-installer.jar"
        self._download_file(url, installer, reporter, f"NeoForge installer {neo_version}", min_size=100_000)

        reporter.set_status(f"Установка NeoForge {neo_version} (может занять несколько минут)…")
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        log_path = LOGS_DIR / f"neoforge-install-{neo_version}-{datetime.now():%Y%m%d-%H%M%S}.log"
        command = [java, "-jar", installer.name, "--installServer"]
        creationflags = creation_flags()
        with open(log_path, "w", encoding="utf-8", errors="replace") as handle:
            handle.write(f"Command: {subprocess.list2cmdline(command)}\nDirectory: {server_dir}\n\n")
            handle.flush()
            try:
                result = subprocess.run(
                    command,
                    cwd=str(server_dir),
                    stdin=subprocess.DEVNULL,
                    stdout=handle,
                    stderr=subprocess.STDOUT,
                    timeout=900,
                    creationflags=creationflags,
                )
            except subprocess.TimeoutExpired as exc:
                raise ServiceError("NeoForge installer не завершился за 15 минут.") from exc
        installed = (args_dir / "win_args.txt").is_file() or (args_dir / "unix_args.txt").is_file()
        if result.returncode != 0 or not installed:
            raise ServiceError(
                "NeoForge installer завершился с ошибкой."
                + (f"\n\n{self._tail_file(log_path)}" if log_path.is_file() else "")
            )
        logger.info("NeoForge %s установлен в %s", neo_version, server_dir)

    def _neoforge_command(
        self,
        server_dir: Path,
        neo_version: str,
        java: str,
        ram_mb: int,
    ) -> list[str]:
        args_dir = server_dir / "libraries" / "net" / "neoforged" / "neoforge" / neo_version
        win_args = args_dir / "win_args.txt"
        unix_args = args_dir / "unix_args.txt"
        jvm_args = server_dir / "user_jvm_args.txt"
        if not (win_args.is_file() or unix_args.is_file()):
            raise ServiceError("NeoForge установлен, но не найден args-файл для запуска.")
        self._write_jvm_args(jvm_args, ram_mb)
        args_file = win_args if win_args.is_file() else unix_args
        return [java, f"@{jvm_args.name}", f"@{args_file.relative_to(server_dir).as_posix()}", "nogui"]

    # --------------------------------------------------------- skin plugin
    def _ensure_skinsrestorer(
        self,
        server_dir: Path,
        version: str,
        reporter: ProgressReporter,
    ) -> None:
        """Install the SkinsRestorer plugin so unofficial skins show in game."""
        if not getattr(self.config, "server_skinsrestorer_enabled", True):
            return
        plugins = server_dir / "plugins"
        try:
            plugins.mkdir(parents=True, exist_ok=True)
            if any(p.name.lower().startswith("skinsrestorer") for p in plugins.glob("*.jar")):
                return
            reporters_label = "SkinsRestorer"
            reporter.set_status(f"{reporters_label}: поиск актуальной версии…")
            response = requests.get(
                f"{MODRINTH_API}/project/{SKINSRESTORER_PROJECT}/version",
                params={"loaders": json.dumps(["paper", "spigot", "bukkit"])},
                headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                timeout=(15, 40),
            )
            response.raise_for_status()
            versions = [item for item in (response.json() or []) if isinstance(item, dict)]
            wanted = next(
                (item for item in versions if version in (item.get("game_versions") or [])),
                versions[0] if versions else None,
            )
            files = (wanted or {}).get("files") or []
            info = next((f for f in files if f.get("primary")), files[0] if files else None)
            if not info or not info.get("url"):
                logger.warning("SkinsRestorer на Modrinth не найден")
                return
            target = plugins / str(info.get("filename") or "SkinsRestorer.jar")
            self._download_file(
                str(info["url"]), target, reporter, "SkinsRestorer", min_size=100_000
            )
            logger.info("SkinsRestorer установлен: %s", target.name)
        except Exception:
            logger.warning("SkinsRestorer установить не удалось, сервер запускается без него", exc_info=True)

    # --------------------------------------------------------- optimizers
    @staticmethod
    def _modrinth_loaders(core: str) -> list[str]:
        if core == "fabric":
            return ["fabric"]
        if core == "quilt":
            return ["quilt", "fabric"]
        if core == "neoforge":
            return ["neoforge", "forge"]
        return ["forge"]

    def _ensure_optimizers(
        self,
        server_dir: Path,
        version: str,
        core: str,
        reporter: ProgressReporter,
    ) -> None:
        """Pull server-side performance mods; never fail the server start."""
        slugs = SERVER_OPTIMIZERS.get(core, ())
        if not slugs:
            return
        mods = server_dir / "mods"
        mods.mkdir(parents=True, exist_ok=True)
        loaders = self._modrinth_loaders(core)
        for slug in slugs:
            try:
                target = self._install_modrinth_mod(mods, slug, version, loaders, reporter)
                if target is not None:
                    logger.info("Оптимизатор %s установлен: %s", slug, target.name)
            except Exception:
                logger.warning(
                    "Оптимизатор %s не установлен, сервер запускается без него",
                    slug,
                    exc_info=True,
                )

    def _install_modrinth_mod(
        self,
        mods: Path,
        slug: str,
        version: str,
        loaders: list[str],
        reporter: ProgressReporter,
    ) -> Path | None:
        token = slug.split("-", 1)[0]
        if any(token in jar.name.lower() for jar in mods.glob("*.jar")):
            return None
        label = f"{slug} {version}"
        reporter.set_status(f"Оптимизатор {slug}: поиск версии для {version}…")
        try:
            response = requests.get(
                f"{MODRINTH_API}/project/{slug}/version",
                params={
                    "loaders": json.dumps(loaders),
                    "game_versions": json.dumps([version]),
                },
                headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                timeout=(15, 40),
            )
            response.raise_for_status()
            versions = [item for item in (response.json() or []) if isinstance(item, dict)]
        except (requests.RequestException, ValueError) as exc:
            raise ServiceError(f"Modrinth не ответил по {slug}.") from exc
        if not versions:
            logger.info("%s не поддерживает Minecraft %s (%s)", slug, version, "/".join(loaders))
            return None
        wanted = versions[0]
        files = wanted.get("files") or []
        info = next((f for f in files if f.get("primary")), files[0] if files else None)
        if not info or not info.get("url"):
            return None
        name = Path(str(info.get("filename") or f"{slug}.jar")).name
        if not name.lower().endswith(".jar"):
            name = f"{slug}.jar"
        target = mods / name
        self._download_file(str(info["url"]), target, reporter, label, min_size=10_000)
        return target

    def _prune_client_mods(self, server_dir: Path, reporter: ProgressReporter) -> list[str]:
        """Park client-only jars (Sodium/Iris/…) in mods-off: they crash a server."""
        mods = server_dir / "mods"
        if not mods.is_dir():
            return []
        parked: list[str] = []
        for jar in list(mods.glob("*.jar")):
            if not any(token in jar.name.lower() for token in SERVER_CLIENT_ONLY_MODS):
                continue
            target_dir = server_dir / "mods-off"
            try:
                target_dir.mkdir(parents=True, exist_ok=True)
                jar.replace(target_dir / jar.name)
            except OSError:
                logger.warning("Не удалось отложить клиентский мод %s", jar.name, exc_info=True)
                continue
            parked.append(jar.name)
        if parked:
            reporter.set_status("Клиентские моды убраны из папки сервера.")
            logger.info("Клиентские моды отложены: %s", ", ".join(parked))
        return parked

    def _seed_custom_skins(self, server_dir: Path) -> None:
        """Drop every known NOVA skin into SkinsRestorer/customskins/.

        Friends on an offline server then apply their own look with
        /skin <nickname>; the launcher copies that command for them.
        """
        provider = self.skin_provider
        if provider is None:
            return
        try:
            skins = list(provider() or [])
        except Exception:
            logger.debug("Список скинов для сервера недоступен", exc_info=True)
            return
        if not skins:
            return
        target = server_dir / "plugins" / "SkinsRestorer" / "customskins"
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError:
            logger.debug("Не удалось создать папку customskins", exc_info=True)
            return
        written = 0
        for skin in skins:
            name = re.sub(r"[^0-9A-Za-z_.\-]", "", str(getattr(skin, "nickname", "") or ""))
            png = getattr(skin, "png", b"") or b""
            if not name or len(png) < 512:
                continue
            try:
                (target / f"{name}.png").write_bytes(png)
                written += 1
            except OSError:
                logger.debug("Не удалось записать скин %s", name, exc_info=True)
        if written:
            logger.info("Скины для SkinsRestorer опубликованы: %s шт.", written)

    def refresh_custom_skins(self, force: bool = False) -> int:
        """Re-publish skins into the running server (new friend, new look).

        Polled by the bridge, so the write is throttled: SkinsRestorer reads
        customskins once per player login and a few dozen small files do not
        need to be rewritten every second.
        """
        with self._lock:
            directory = self._state.directory
            core = self._state.core
            running = self._state.running
        if not running or not directory or normalize_core(core) not in PLUGIN_CORES:
            return 0
        now = time.monotonic()
        if not force and now - self._skins_seeded_at < SKIN_RESEED_SECONDS:
            return 0
        self._skins_seeded_at = now
        self._seed_custom_skins(Path(directory))
        return 1

    @staticmethod
    def _memory_flags(ram_mb: int) -> list[str]:
        # 2G initial heap, at least 4G max: keeps the world responsive while
        # running and hitting mobs even when the slider is set low.
        xms = 2048
        xmx = max(4096, max(1024, int(ram_mb)))
        return [f"-Xms{xms}M", f"-Xmx{xmx}M"]

    @staticmethod
    def _read_properties(path: Path) -> dict[str, str]:
        if not path.is_file():
            return {}
        result: dict[str, str] = {}
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return {}
        for line in lines:
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and "=" in stripped:
                key, value = stripped.split("=", 1)
                result[key.strip()] = value.strip()
        return result

    @staticmethod
    def _property_int(values: dict[str, str], key: str) -> int | None:
        try:
            return int(values.get(key, ""))
        except (TypeError, ValueError):
            return None

    # ------------------------------------------------------------------ files
    @staticmethod
    def _http_json(url: str):
        try:
            response = requests.get(
                url,
                headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                timeout=(10, 40),
            )
            response.raise_for_status()
            return response.json()
        except requests.RequestException as exc:
            raise ServiceError(
                "Не удалось получить данные сервера. Проверьте интернет и попробуйте снова."
            ) from exc
        except ValueError as exc:
            raise ServiceError("Сервер вернул некорректный ответ.") from exc

    def _download_file(
        self,
        url: str,
        path: Path,
        reporter: ProgressReporter,
        label: str,
        min_size: int = 50_000,
    ) -> None:
        if path.is_file() and path.stat().st_size >= min_size:
            return
        reporter.set_status(f"Скачивание {label}…")
        part = path.with_suffix(path.suffix + ".part")
        downloaded = 0
        try:
            with requests.get(
                url,
                headers={"User-Agent": USER_AGENT},
                stream=True,
                timeout=(15, 180),
            ) as response:
                response.raise_for_status()
                total = int(response.headers.get("Content-Length") or 0)
                reporter.set_max(total)
                reporter.set_progress(0)
                with open(part, "wb") as handle:
                    for chunk in response.iter_content(chunk_size=512 * 1024):
                        if not chunk:
                            continue
                        handle.write(chunk)
                        downloaded += len(chunk)
                        reporter.set_progress(downloaded)
        except DownloadCancelled:
            part.unlink(missing_ok=True)
            raise
        except requests.RequestException as exc:
            part.unlink(missing_ok=True)
            raise ServiceError(f"Не удалось скачать {label}. Проверьте интернет и свободное место.") from exc
        if downloaded < min_size:
            part.unlink(missing_ok=True)
            raise ServiceError(f"{label} скачан не полностью. Попробуйте ещё раз.")
        os.replace(part, path)
        if path.suffix == ".jar":
            with open(path, "rb") as handle:
                magic = handle.read(2)
            if magic != b"PK":
                # Windows refuses to unlink a jar this handle still keeps open.
                path.unlink(missing_ok=True)
                raise ServiceError(f"{label} повреждён (не jar-архив).")
        logger.info("%s скачан: %s (%s байт)", label, path, downloaded)

    def _download_server_jar(
        self,
        version: str,
        jar_path: Path,
        reporter: ProgressReporter,
    ) -> None:
        manifest = self._http_json(MANIFEST_URL)
        if not isinstance(manifest, dict):
            raise ServiceError("Mojang вернул некорректный список версий.")
        entry = next(
            (
                item
                for item in manifest.get("versions", [])
                if isinstance(item, dict) and str(item.get("id")) == version
            ),
            None,
        )
        if not entry:
            raise ServiceError(f"Minecraft {version} не найден в списке версий Mojang.")
        meta = self._http_json(str(entry.get("url") or ""))
        if not isinstance(meta, dict):
            raise ServiceError("Mojang вернул некорректные данные версии.")
        downloads = meta.get("downloads") if isinstance(meta.get("downloads"), dict) else {}
        server = downloads.get("server") if isinstance(downloads.get("server"), dict) else {}
        url = str(server.get("url") or "")
        if not url:
            raise ServiceError(
                f"Для Minecraft {version} нет отдельного server.jar. "
                "Выберите более новую версию."
            )
        expected_size = int(server.get("size") or 0)
        expected_sha1 = str(server.get("sha1") or "").lower()

        if jar_path.is_file() and jar_path.stat().st_size > 1_000_000:
            if not expected_size or jar_path.stat().st_size == expected_size:
                logger.info("server.jar уже скачан: %s", jar_path)
                return

        reporter.set_status(f"Скачивание server.jar для Minecraft {version}…")
        part = jar_path.with_suffix(".jar.part")
        sha1 = hashlib.sha1()
        downloaded = 0
        try:
            with requests.get(
                url,
                headers={"User-Agent": USER_AGENT},
                stream=True,
                timeout=(15, 120),
            ) as response:
                response.raise_for_status()
                total = int(response.headers.get("Content-Length") or expected_size or 0)
                reporter.set_max(total)
                reporter.set_progress(0)
                with open(part, "wb") as handle:
                    for chunk in response.iter_content(chunk_size=512 * 1024):
                        if not chunk:
                            continue
                        handle.write(chunk)
                        sha1.update(chunk)
                        downloaded += len(chunk)
                        reporter.set_progress(downloaded)
        except requests.RequestException as exc:
            part.unlink(missing_ok=True)
            raise ServiceError(
                "Не удалось скачать server.jar. Проверьте интернет и свободное место."
            ) from exc

        digest = sha1.hexdigest()
        if expected_sha1 and digest != expected_sha1:
            part.unlink(missing_ok=True)
            raise ServiceError("server.jar скачан с ошибкой (не совпала контрольная сумма).")
        if downloaded < 50_000:
            part.unlink(missing_ok=True)
            raise ServiceError("server.jar получился слишком маленьким. Попробуйте ещё раз.")
        os.replace(part, jar_path)
        logger.info("server.jar скачан: %s (%s байт)", jar_path, downloaded)

    # ----------------------------------------------------------- fabric/forge
    def _fabric_versions(self, version: str) -> tuple[str, str]:
        data = self._http_json(f"{FABRIC_LOADER_API}/{version}")
        items = data if isinstance(data, list) else []
        if not items:
            raise ServiceError(f"Fabric не поддерживает Minecraft {version}.")
        entry = next(
            (
                item
                for item in items
                if isinstance(item, dict) and isinstance(item.get("loader"), dict)
                and item["loader"].get("stable")
            ),
            items[0],
        )
        loader = str(entry.get("loader", {}).get("version") or "") if isinstance(entry, dict) else ""
        if not loader:
            raise ServiceError(f"Fabric loader для Minecraft {version} не найден.")

        installers = self._http_json(FABRIC_INSTALLER_API)
        inst_items = installers if isinstance(installers, list) else []
        inst = next(
            (item for item in inst_items if isinstance(item, dict) and item.get("stable")),
            inst_items[0] if inst_items else {},
        )
        installer = str(inst.get("version") or "") if isinstance(inst, dict) else ""
        if not installer:
            raise ServiceError("Не удалось определить версию Fabric installer.")
        return loader, installer

    def _forge_version(self, version: str) -> str:
        try:
            data = self._http_json(FORGE_PROMOTIONS_URL)
            promos = data.get("promos", {}) if isinstance(data, dict) else {}
            for key in (f"{version}-recommended", f"{version}-latest"):
                candidate = str(promos.get(key) or "").strip()
                if candidate:
                    return candidate
        except ServiceError:
            logger.warning("Forge promotions недоступны, пробую maven-metadata", exc_info=True)
        try:
            response = requests.get(
                FORGE_METADATA_URL,
                headers={"User-Agent": USER_AGENT},
                timeout=(10, 40),
            )
            response.raise_for_status()
            versions = re.findall(r"<version>([^<]+)</version>", response.text)
            candidates = [
                item.split("-", 1)[1]
                for item in versions
                if item.startswith(version + "-") and "-" in item
            ]
            if candidates:
                return max(candidates, key=self._version_sort_key)
        except requests.RequestException:
            logger.warning("Forge maven-metadata недоступен", exc_info=True)
        raise ServiceError(f"Forge для Minecraft {version} не найден.")

    @staticmethod
    def _version_sort_key(value: str) -> tuple:
        return tuple(int(part) if part.isdigit() else 0 for part in re.split(r"[.\-]", value))

    def _ensure_forge(
        self,
        server_dir: Path,
        version: str,
        forge_version: str,
        java: str,
        reporter: ProgressReporter,
    ) -> None:
        args_dir = server_dir / "libraries" / "net" / "minecraftforge" / "forge" / f"{version}-{forge_version}"
        if (args_dir / "win_args.txt").is_file() or (args_dir / "unix_args.txt").is_file():
            return
        if self._forge_legacy_jar(server_dir, version, forge_version) is not None:
            return

        installer = server_dir / f"forge-{version}-{forge_version}-installer.jar"
        url = f"{FORGE_MAVEN_BASE}/{version}-{forge_version}/forge-{version}-{forge_version}-installer.jar"
        self._download_file(url, installer, reporter, f"Forge installer {forge_version}", min_size=100_000)

        reporter.set_status(f"Установка Forge {forge_version} (может занять несколько минут)…")
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        log_path = LOGS_DIR / f"forge-install-{version}-{datetime.now():%Y%m%d-%H%M%S}.log"
        command = [java, "-jar", installer.name, "--installServer"]
        creationflags = creation_flags()
        with open(log_path, "w", encoding="utf-8", errors="replace") as log_file:
            log_file.write(f"Command: {subprocess.list2cmdline(command)}\n")
            log_file.write(f"Directory: {server_dir}\n\n")
            log_file.flush()
            try:
                result = subprocess.run(
                    command,
                    cwd=str(server_dir),
                    stdin=subprocess.DEVNULL,
                    stdout=log_file,
                    stderr=subprocess.STDOUT,
                    timeout=900,
                    creationflags=creationflags,
                )
            except subprocess.TimeoutExpired as exc:
                raise ServiceError(
                    "Forge installer не завершился за 15 минут. Проверьте лог в папке logs."
                ) from exc
        installed = (
            (args_dir / "win_args.txt").is_file()
            or (args_dir / "unix_args.txt").is_file()
            or self._forge_legacy_jar(server_dir, version, forge_version) is not None
        )
        if result.returncode != 0 or not installed:
            tail = self._tail_file(log_path)
            raise ServiceError(
                "Forge installer завершился с ошибкой."
                + (f"\n\n{tail}" if tail else " Откройте лог в папке logs.")
            )
        logger.info("Forge %s установлен в %s", forge_version, server_dir)

    def _forge_command(
        self,
        server_dir: Path,
        version: str,
        forge_version: str,
        java: str,
        ram_mb: int,
    ) -> list[str]:
        args_dir = server_dir / "libraries" / "net" / "minecraftforge" / "forge" / f"{version}-{forge_version}"
        win_args = args_dir / "win_args.txt"
        unix_args = args_dir / "unix_args.txt"
        jvm_args = server_dir / "user_jvm_args.txt"
        if win_args.is_file() or unix_args.is_file():
            self._write_jvm_args(jvm_args, ram_mb)
            args_file = win_args if win_args.is_file() else unix_args
            relative = args_file.relative_to(server_dir).as_posix()
            return [java, f"@{jvm_args.name}", f"@{relative}", "nogui"]

        run_bat = server_dir / "run.bat"
        if IS_WINDOWS and run_bat.is_file():
            self._write_jvm_args(jvm_args, ram_mb)
            comspec = os.environ.get("COMSPEC", "cmd.exe")
            return [comspec, "/c", "run.bat", "nogui"]

        run_sh = server_dir / "run.sh"
        if not IS_WINDOWS and run_sh.is_file():
            # The official Forge/NeoForge installer writes run.sh on Unix hosts.
            self._write_jvm_args(jvm_args, ram_mb)
            make_executable(run_sh)
            shell = os.environ.get("SHELL", "/bin/sh")
            return [shell, "./run.sh", "nogui"]

        legacy = self._forge_legacy_jar(server_dir, version, forge_version)
        if legacy is not None:
            return [java, *self._memory_flags(ram_mb), *JVM_FLAGS, "-jar", legacy.name, "nogui"]
        raise ServiceError(
            "Forge установлен, но не найден run.bat/run.sh, args-файл или jar для запуска."
        )

    @staticmethod
    def _forge_legacy_jar(server_dir: Path, version: str, forge_version: str) -> Path | None:
        prefix = f"forge-{version}-{forge_version}"
        for name in (f"{prefix}-universal.jar", f"{prefix}-shim.jar", f"{prefix}.jar"):
            candidate = server_dir / name
            if candidate.is_file():
                return candidate
        for candidate in sorted(server_dir.glob(f"{prefix}*.jar")):
            if "installer" not in candidate.name:
                return candidate
        return None

    @staticmethod
    def _write_jvm_args(path: Path, ram_mb: int) -> None:
        managed = [*ServerManager._memory_flags(ram_mb), *JVM_FLAGS]
        prefixes = ("-xms", "-xmx", *(flag.lower() for flag in JVM_FLAGS))
        kept: list[str] = []
        if path.is_file():
            try:
                for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                    if not line.strip().lower().startswith(prefixes):
                        kept.append(line)
            except OSError:
                kept = []
        path.write_text("\n".join(managed + kept) + "\n", encoding="utf-8")

    @staticmethod
    def _tail_file(path: Path, count: int = 16) -> str:
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return ""
        return "\n".join(lines[-count:])

    @staticmethod
    def _write_properties(path: Path, values: dict[str, str]) -> None:
        lines: list[str] = []
        seen: set[str] = set()
        if path.is_file():
            try:
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                lines = []
        output: list[str] = []
        for line in lines:
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and "=" in stripped:
                key = stripped.split("=", 1)[0].strip()
                if key in values:
                    output.append(f"{key}={values[key]}")
                    seen.add(key)
                    continue
            output.append(line)
        if output and output[-1].strip():
            output.append("")
        for key, value in values.items():
            if key not in seen:
                output.append(f"{key}={value}")
        path.write_text("\n".join(output) + "\n", encoding="utf-8")

    # ------------------------------------------------------------------- port
    @staticmethod
    def _port_available(port: int) -> bool:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("0.0.0.0", port))
            except OSError:
                return False
        return True

    def _choose_port(self) -> int:
        preferred = int(self.config.server_settings.get("port", 25565))
        for port in range(max(1024, preferred), min(65535, preferred + 40) + 1):
            if self._port_available(port):
                return port
        raise ServiceError(
            "Не удалось найти свободный порт для сервера (25565–25605). "
            "Закройте другую копию Minecraft или измените порт в config.json."
        )

    # ------------------------------------------------------------------- java
    def _start_java(
        self,
        version: str,
        core: str,
        command: list[str],
        reporter: ProgressReporter,
    ) -> None:
        server_dir = self.server_dir
        if not command:
            raise ServiceError("Не подготовлена команда запуска сервера.")
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        log_path = LOGS_DIR / f"server-{core}-{version}-{datetime.now():%Y%m%d-%H%M%S}.log"
        creationflags = creation_flags()
        log_file = open(log_path, "w", encoding="utf-8", errors="replace")
        log_file.write(f"=== NOVA {SERVER_CORE_LABELS.get(core, core)} server {version} ===\n")
        log_file.write(f"Directory: {server_dir}\n")
        log_file.write(f"Command: {subprocess.list2cmdline(command)}\n\n")
        log_file.flush()
        try:
            process = subprocess.Popen(
                command,
                cwd=str(server_dir),
                stdin=subprocess.PIPE,
                stdout=log_file,
                stderr=subprocess.STDOUT,
                creationflags=creationflags,
            )
        finally:
            log_file.close()

        self._process = process
        self._server_log = log_path
        self._stopping = False
        reporter.set_status("Сервер запускается. Ожидание надписи Done…")
        self._update(
            starting=True,
            running=False,
            local_port=self._choose_port_snapshot(),
            message="Minecraft-сервер запускается…",
            log_tail="",
        )
        self._reader_thread = threading.Thread(
            target=self._read_server_output,
            args=(process, log_path),
            name="server-output",
            daemon=True,
        )
        self._reader_thread.start()
        logger.info("Java-сервер запущен, PID %s, лог %s", process.pid, log_path)

    def _choose_port_snapshot(self) -> int:
        with self._lock:
            return self._state.local_port

    def _append_server_line(self, line: str) -> None:
        with self._lock:
            self._server_lines.append(line)
            self._state.log_tail = "\n".join(list(self._server_lines)[-14:])
            if "Done (" in line:
                self._state.message = "Сервер готов, подключаю туннель…"

    def _read_server_output(self, process: subprocess.Popen, log_path: Path) -> None:
        code: int | None = None
        try:
            with open(log_path, "r", encoding="utf-8", errors="replace") as handle:
                while True:
                    line = handle.readline()
                    if line:
                        text = line.rstrip("\r\n")
                        if text.strip():
                            self._append_server_line(text)
                            if "Done (" in text:
                                self._server_ready.set()
                        continue
                    if process.poll() is not None:
                        remainder = handle.read()
                        for extra in remainder.splitlines():
                            if extra.strip():
                                self._append_server_line(extra)
                        break
                    time.sleep(0.2)
            code = process.wait()
        except Exception:
            logger.exception("Ошибка чтения вывода сервера")
            try:
                code = process.wait()
            except Exception:
                code = -1
        finally:
            self._on_server_exit(code if code is not None else -1)

    def _on_server_exit(self, code: int) -> None:
        with self._lock:
            expected = self._stopping
            was_active = self._state.running or self._state.starting
            if not expected and was_active:
                tail = "\n".join(list(self._server_lines)[-6:])
                self._state.running = False
                self._state.starting = False
                self._state.public_host = ""
                self._state.public_port = 0
                self._state.error = f"Сервер остановился (код {code})."
                self._state.message = "Сервер остановлен."
                if tail:
                    self._state.log_tail = tail
        logger.info("Java-сервер завершился, код %s", code)
        if not expected:
            self._stop_tunnel()

    def _wait_until_ready(self) -> None:
        process = self._process
        deadline = time.monotonic() + self.START_TIMEOUT
        while time.monotonic() < deadline:
            if self._server_ready.wait(0.35):
                if process is not None and process.poll() is not None:
                    raise ServiceError("Minecraft-сервер завершился сразу после запуска.")
                return
            if process is None or process.poll() is not None:
                tail = self._tail_server()
                raise ServiceError(
                    "Minecraft-сервер завершился при запуске."
                    + (f"\n\n{tail}" if tail else " Откройте лог сервера в папке logs.")
                )
        raise ServiceError(
            "Сервер не запустился за 3 минуты. Проверьте лог в папке logs "
            "и свободную оперативную память."
        )

    # ------------------------------------------------------------------ pinggy
    def _ensure_pinggy_key(self, ssh: str) -> Path:
        """Pinggy accepts any SSH key; BatchMode needs a non-interactive one."""
        tools = EXE_DIR / "tools"
        tools.mkdir(parents=True, exist_ok=True)
        key = tools / "pinggy_ed25519"
        if key.is_file() and key.stat().st_size > 100:
            return key

        keygen = shutil.which("ssh-keygen")
        if not keygen:
            suffix = ".exe" if IS_WINDOWS else ""
            candidate = Path(ssh).with_name(f"ssh-keygen{suffix}")
            keygen = str(candidate) if candidate.is_file() else ""
        if not keygen:
            raise ServiceError(
                "Не найден ssh-keygen. В Windows включите компонент «Клиент OpenSSH», "
                "на Linux/macOS установите openssh-client и повторите."
            )

        creationflags = creation_flags()
        try:
            result = subprocess.run(
                [keygen, "-t", "ed25519", "-N", "", "-f", str(key), "-q"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=25,
                creationflags=creationflags,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ServiceError(f"Не удалось создать SSH-ключ для Pinggy: {exc}") from exc

        if result.returncode != 0 or not key.is_file():
            tail = (result.stdout or "").strip()[-300:]
            raise ServiceError(
                "Не удалось создать SSH-ключ для Pinggy."
                + (f"\n{tail}" if tail else "")
            )
        logger.info("Создан SSH-ключ Pinggy: %s", key)
        return key

    def _start_tunnel(self) -> None:
        """Publish the local port using the provider chosen in settings."""
        with self._lock:
            local_port = self._state.local_port
        if not local_port:
            raise ServiceError("Не выбран локальный порт сервера.")

        mode = str(self.config.server_settings.get("tunnel_provider") or "auto").strip().lower()
        if mode not in TUNNEL_MODES:
            mode = "auto"
        if mode == "lan":
            self._start_lan_tunnel(local_port)
            return
        if mode == "pinggy":
            self._start_pinggy_tunnel(local_port)
            return
        if mode == "playit":
            self._start_playit_tunnel(local_port)
            return
        # auto: Playit.gg is lowest-latency and needs nothing on the friend's
        # PC; Pinggy over the EU edge is the fallback.
        try:
            self._start_playit_tunnel(local_port)
        except ServiceError as exc:
            logger.warning("Playit.gg недоступен (%s), пробую запасной Pinggy", exc)
            self._cleanup_tunnel_attempt()
            self._start_pinggy_tunnel(local_port)

    def _start_pinggy_tunnel(self, local_port: int) -> None:
        ssh = shutil.which("ssh")
        if not ssh:
            raise ServiceError(
                "Не найден клиент ssh. В Windows включите компонент «Клиент OpenSSH» "
                "(Параметры → Приложения → Дополнительные компоненты), на Linux/macOS "
                "установите openssh-client и повторите."
            )
        key = self._ensure_pinggy_key(ssh)
        self._tunnel_kind = "pinggy"
        self._update(playit_claim_url="", playit_linked=False)

        last_error: ServiceError | None = None
        for target in PINGGY_TARGETS:
            edge = target.split("@", 1)[1]
            self._update(message=f"Публикация сервера через Pinggy ({edge})…")
            try:
                self._attempt_tunnel(target, local_port, ssh, key)
                return
            except ServiceError as exc:
                last_error = exc
                logger.warning("Pinggy %s не принял туннель: %s", edge, exc)
                self._cleanup_tunnel_attempt()
        raise last_error or ServiceError("Pinggy не смог создать туннель.")

    def _start_lan_tunnel(self, local_port: int) -> None:
        addresses = self.lan_addresses(refresh=True)
        if not addresses:
            raise ServiceError(
                "Не найден адрес Radmin VPN или локальной сети. Включите Radmin VPN "
                "(или подключитесь к Wi-Fi/кабелю) и повторите."
            )
        host, label = addresses[0]
        self._tunnel_kind = "lan"
        with self._lock:
            self._state.public_host = host
            self._state.public_port = local_port
            self._state.tunnel = "lan"
            self._state.tunnel_label = label
            self._state.playit_claim_url = ""
            self._state.playit_linked = False
            self._state.message = f"Сервер доступен: {host}:{local_port} ({label})"
        self._tunnel_ready.set()
        logger.info("Сервер опубликован в %s: %s:%s", label, host, local_port)

    def _start_playit_tunnel(self, local_port: int) -> None:
        binary = self._ensure_playit_binary()
        self._tunnel_kind = "playit"
        self._update(
            message="Запуск туннеля Playit.gg…",
            playit_claim_url="",
            playit_linked=False,
        )
        creationflags = creation_flags()
        try:
            process = subprocess.Popen(
                [str(binary)],
                cwd=str(binary.parent),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=creationflags,
            )
        except OSError as exc:
            raise ServiceError(f"Не удалось запустить Playit.gg: {exc}") from exc

        self._tunnel_process = process
        self._tunnel_stopping = False
        self._tunnel_ready.clear()
        self._tunnel_thread = threading.Thread(
            target=self._read_tunnel_output,
            args=(process,),
            name="playit-output",
            daemon=True,
        )
        self._tunnel_thread.start()
        logger.info("Playit.gg запущен для порта %s, PID %s", local_port, process.pid)

        deadline = time.monotonic() + self.TUNNEL_TIMEOUT
        while time.monotonic() < deadline:
            if self._tunnel_ready.wait(0.3):
                with self._lock:
                    self._state.tunnel = "playit"
                    self._state.tunnel_label = "Playit.gg"
                return
            if process.poll() is not None:
                tail = self._tail_tunnel()
                raise ServiceError(
                    "Playit.gg завершился, не выдав адрес."
                    + (f"\n\n{tail}" if tail else " Проверьте интернет.")
                )
            with self._lock:
                claim = self._state.playit_claim_url
            if claim:
                # The agent keeps running and links itself as soon as the
                # player confirms the claim; the address arrives on its own.
                with self._lock:
                    self._state.tunnel = "playit"
                    self._state.tunnel_label = "Playit.gg"
                    self._state.message = (
                        "Playit.gg: подтвердите агент по ссылке — адрес появится сам."
                    )
                logger.info("Playit.gg ждёт подтверждения: %s", claim)
                return
        raise ServiceError(
            f"Playit.gg не выдал публичный адрес за {self.TUNNEL_TIMEOUT} секунд."
        )

    def _ensure_playit_binary(self) -> Path:
        tools = EXE_DIR / "tools"
        tools.mkdir(parents=True, exist_ok=True)
        binary = playit_binary_path(tools)
        if binary.is_file() and binary.stat().st_size > 500_000:
            if not IS_WINDOWS:
                make_executable(binary)
            return binary
        self._update(message="Playit.gg: скачивание агента…")
        # Playit.gg only uses the tunnel list, so nothing personal is read here.
        try:
            self._download_file(
                playit_binary_url(), binary, ProgressReporter(), "Playit.gg", min_size=500_000
            )
        except ServiceError:
            logger.warning("Не удалось скачать Playit.gg", exc_info=True)
            binary.unlink(missing_ok=True)
            raise
        # Downloaded agent must be runnable on Linux/macOS (chmod 0o755).
        make_executable(binary)
        return binary

    # ------------------------------------------------------------- addresses
    def lan_addresses(self, refresh: bool = False) -> tuple[tuple[str, str], ...]:
        """Radmin VPN (26.x) and LAN IPv4 addresses, cached for a minute."""
        now = time.monotonic()
        cached_at, cached = self._lan_cache
        if not refresh and cached and now - cached_at < LAN_CACHE_SECONDS:
            return cached
        try:
            addresses = self._detect_lan_addresses()
        except Exception:
            logger.debug("Не удалось определить адреса локальной сети", exc_info=True)
            addresses = ()
        self._lan_cache = (now, addresses)
        with self._lock:
            self._state.lan_addresses = addresses
        return addresses

    @staticmethod
    def _detect_lan_addresses() -> tuple[tuple[str, str], ...]:
        found: list[tuple[str, str]] = []

        def add(ip: str, label: str) -> None:
            if not ip or ip.startswith(("127.", "169.254.", "0.")):
                return
            if any(existing[0] == ip for existing in found):
                return
            found.append((ip, "Radmin VPN" if ip.startswith("26.") else label))

        if IS_WINDOWS:
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            try:
                result = subprocess.run(
                    ["ipconfig"],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    timeout=10,
                    creationflags=creationflags,
                )
                output = result.stdout.decode("cp866", "replace")
            except (OSError, subprocess.TimeoutExpired):
                output = ""
            adapter = ""
            for raw in output.splitlines():
                line = raw.strip()
                lowered = line.lower()
                if "adapter" in lowered or "адаптер" in lowered:
                    adapter = re.sub(
                        r"^.*?(?:adapter|адаптер)\s+",
                        "",
                        line.rstrip(":").strip(),
                        flags=re.IGNORECASE,
                    )
                    continue
                match = re.search(r"IPv4[^:]*:\s*(\d+\.\d+\.\d+\.\d+)", line)
                if match:
                    add(match.group(1), adapter or "Локальная сеть")

        if not found:
            # Fallback for non-Windows and for Windows with localized output
            # that ipconfig parsing missed.
            try:
                for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                    add(str(info[4][0]), "Локальная сеть")
            except OSError:
                pass

        def sort_key(item: tuple[str, str]) -> tuple[int, str]:
            ip = item[0]
            if ip.startswith("26."):
                return (0, ip)
            if ip.startswith("192.168."):
                return (1, ip)
            if ip.startswith("10."):
                return (2, ip)
            return (3, ip)

        return tuple(sorted(found, key=sort_key))

    def _cleanup_tunnel_attempt(self) -> None:
        process = self._tunnel_process
        self._tunnel_process = None
        self._tunnel_stopping = False
        self._tunnel_ready.clear()
        if process is not None:
            try:
                process.kill()
            except Exception:
                logger.debug("Не удалось остановить процесс туннеля", exc_info=True)

    def _attempt_tunnel(self, target: str, local_port: int, ssh: str, key: Path) -> None:
        creationflags = creation_flags()
        command = [
            ssh,
            "-T",
            "-p",
            PINGGY_SSH_PORT,
            "-o",
            "StrictHostKeyChecking=no",
            "-o",
            "UserKnownHostsFile=NUL",
            "-o",
            "BatchMode=yes",
            "-o",
            "ServerAliveInterval=30",
            "-i",
            str(key),
            "-o",
            "IdentitiesOnly=yes",
            # 127.0.0.1 avoids Windows resolving localhost to IPv6 ::1 while
            # the Java Minecraft server listens on IPv4 only.
            f"-R0:127.0.0.1:{local_port}",
            target,
        ]
        try:
            process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=creationflags,
            )
        except OSError as exc:
            raise ServiceError(f"Не удалось запустить ssh для Pinggy: {exc}") from exc

        self._tunnel_process = process
        self._tunnel_stopping = False
        self._tunnel_ready.clear()
        self._tunnel_thread = threading.Thread(
            target=self._read_tunnel_output,
            args=(process,),
            name="pinggy-output",
            daemon=True,
        )
        self._tunnel_thread.start()
        logger.info("Pinggy ssh (%s) запущен для порта %s, PID %s", target, local_port, process.pid)

        deadline = time.monotonic() + self.TUNNEL_TIMEOUT
        while time.monotonic() < deadline:
            if self._tunnel_ready.wait(0.3):
                self._update(tunnel="pinggy")
                return
            if process.poll() is not None:
                tail = self._tail_tunnel()
                raise ServiceError(
                    f"Pinggy ({target}) не смог создать туннель."
                    + (f"\n\n{tail}" if tail else " Проверьте интернет.")
                )
        raise ServiceError(
            f"Pinggy ({target}) не выдал публичный адрес за {self.TUNNEL_TIMEOUT} секунд."
        )

    def _read_tunnel_output(self, process: subprocess.Popen) -> None:
        kind = self._tunnel_kind
        address_re = PLAYIT_ADDRESS if kind == "playit" else PINGGY_ADDRESS
        label = "Playit.gg" if kind == "playit" else "Pinggy"
        found = False
        claimed = False
        try:
            if process.stdout is not None:
                for line in iter(process.stdout.readline, ""):
                    text = line.rstrip("\r\n")
                    if not text.strip():
                        continue
                    with self._lock:
                        self._tunnel_lines.append(text)
                    if kind == "playit" and not claimed:
                        claim = PLAYIT_CLAIM_URL.search(text)
                        if claim:
                            claimed = True
                            with self._lock:
                                self._state.playit_claim_url = claim.group(1)
                                self._state.playit_linked = False
                                self._state.message = "Playit.gg: откройте ссылку подтверждения."
                            logger.info("Playit.gg claim: %s", claim.group(1))
                    if found:
                        continue
                    match = address_re.search(text)
                    if not match:
                        continue
                    address = match.group(1)
                    host, sep, port_text = address.rpartition(":")
                    if not sep:
                        # joinmc.link addresses always map to the default port.
                        host, port = address, 25565
                    else:
                        try:
                            port = int(port_text)
                        except ValueError:
                            continue
                        if not (1 <= port <= 65535):
                            continue
                    found = True
                    with self._lock:
                        self._state.public_host = host
                        self._state.public_port = port
                        self._state.tunnel = kind
                        self._state.tunnel_label = label
                        self._state.playit_linked = kind == "playit"
                        self._state.message = f"Сервер опубликован: {host}:{port}"
                    self._tunnel_ready.set()
                    logger.info("Публичный адрес %s: %s:%s", kind, host, port)
            process.wait()
        except Exception:
            logger.exception("Ошибка чтения вывода туннеля (%s)", kind)
        finally:
            with self._lock:
                expected = self._tunnel_stopping or self._stopping
                waiting_claim = bool(self._state.playit_claim_url) and not self._state.public_host
                if not expected and (found or self._state.public_host or waiting_claim):
                    self._state.error = (
                        f"Туннель {label} закрылся. Сервер доступен только локально."
                    )
                    self._state.public_host = ""
                    self._state.public_port = 0
                    self._state.tunnel = ""
                    self._state.playit_linked = False
                    self._state.message = "Туннель потерян, сервер работает локально."
                    self._state.log_tail = self._tail_tunnel(6)
            if not expected and kind != "lan":
                # Free tunnels drop every few minutes.  Reconnect while the
                # Java server itself is alive so nobody gets kicked.
                self._watch_tunnel()

    def _watch_tunnel(self) -> None:
        with self._lock:
            if self._tunnel_watch_thread and self._tunnel_watch_thread.is_alive():
                return
            thread = threading.Thread(
                target=self._tunnel_watchdog, name="pinggy-watchdog", daemon=True
            )
            self._tunnel_watch_thread = thread
        thread.start()

    def _tunnel_watchdog(self) -> None:
        attempt = 0
        self._tunnel_watch_stop.clear()
        logger.info("Следить за туннелем: переподключение каждые %s с", TUNNEL_RETRY_SECONDS)
        while not self._tunnel_watch_stop.wait(TUNNEL_RETRY_SECONDS):
            process = self._process
            if self._stopping or process is None or process.poll() is not None:
                return
            if self._tunnel_ready.is_set() and self.state().public_address:
                return
            attempt += 1
            try:
                self._start_tunnel()
            except ServiceError as exc:
                logger.warning("Переподключение туннеля #%s не удалось: %s", attempt, exc)
                self._cleanup_tunnel_attempt()
                with self._lock:
                    self._state.message = (
                        f"Переподключение туннеля (попытка {attempt})…"
                    )
                continue
            with self._lock:
                self._state.error = ""
                self._state.message = (
                    f"Туннель восстановлен: {self._state.public_address}"
                    if self._state.public_address
                    else "Туннель восстановлен."
                )
            logger.info("Туннель восстановлен после %s попыток", attempt)
            return

    def restart_tunnel(self) -> ServerState:
        """Drop the current tunnel and publish the running server again."""
        with self._lock:
            if not self._state.running:
                raise ServiceError("Сначала запустите сервер.")
        self._tunnel_watch_stop.set()
        self._stop_tunnel()
        self._cleanup_tunnel_attempt()
        try:
            self._start_tunnel()
        except ServiceError as exc:
            with self._lock:
                self._state.error = str(exc)
                self._state.message = "Туннель не удалось перезапустить."
            self._watch_tunnel()
            raise
        with self._lock:
            self._state.error = ""
            if self._state.public_address:
                self._state.message = f"Туннель обновлён: {self._state.public_address}"
            elif self._state.playit_claim_url:
                self._state.message = "Playit.gg: подтвердите агент по ссылке."
            else:
                self._state.message = "Туннель обновлён."
        return self.state()

    # ---------------------------------------------------------------- cleanup
    def _stop_tunnel(self) -> None:
        self._tunnel_stopping = True
        process = self._tunnel_process
        self._tunnel_process = None
        if process is not None:
            stop_process(process, grace=5)

        with self._lock:
            self._state.public_host = ""
            self._state.public_port = 0
            self._state.tunnel = ""
            self._state.tunnel_label = ""
            self._state.playit_claim_url = ""
            self._state.playit_linked = False

    def _cleanup_failed_start(self, graceful: bool = False) -> None:
        self._stopping = True
        self._stop_tunnel()
        process = self._process
        # terminate()/kill() stop the child the same way on every OS; a
        # graceful server shutdown additionally goes through stdin.
        stop_process(process, grace=7, stdin_command="stop" if graceful else "")
        self._process = None
        with self._lock:
            self._state.running = False
            self._state.starting = False
            self._state.public_host = ""
            self._state.public_port = 0
            if self._state.message not in ("Сервер остановлен.",):
                self._state.message = "Сервер не запущен"
        self._stopping = False

    def stop(self, graceful: bool = True) -> ServerState:
        self._tunnel_watch_stop.set()
        with self._lock:
            if not self._state.running and not self._state.starting and not self._process:
                return self.state()
            self._stopping = True
            self._state.message = "Остановка сервера…"
        self._stop_tunnel()
        stop_process(self._process, grace=10 if graceful else 5,
                     stdin_command="stop" if graceful else "")
        self._process = None
        with self._lock:
            self._state.running = False
            self._state.starting = False
            self._state.public_host = ""
            self._state.public_port = 0
            self._state.message = "Сервер остановлен"
        self._stopping = False
        logger.info("Сервер остановлен")
        return self.state()

    def open_directory(self) -> None:
        try:
            self.service.open_path(self.server_dir)
        except OSError as exc:
            raise ServiceError(f"Не удалось открыть папку сервера: {exc}") from exc
