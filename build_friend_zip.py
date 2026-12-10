"""Finalize a portable build and create a clean friend archive.

Run by ``build.bat`` after PyInstaller:

* restores ``dist/NOVA-Launcher/config.json`` from the backup made before the
  build (and forces ``skins_enabled`` to true);
* places the persistent Yggdrasil RSA key and authlib-injector next to the exe;
* packs ``dist/NOVA-Launcher-friends.zip`` without any personal config, logs,
  caches or development keys.  The archive root matches the existing layout
  (``NOVA-Launcher.exe`` + ``_internal/...``).
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist" / "NOVA-Launcher"
CONFIG_BACKUP = ROOT / "build" / "dist-config-backup.json"
FRIEND_ZIP = ROOT / "dist" / "NOVA-Launcher-friends.zip"

TOOLS = ("yggdrasil_key.pem", "authlib-injector.jar")
AUTHLIB_FALLBACK = ROOT / "assets" / "authlib-injector.jar"

EXCLUDED_FILES = {
    "config.json",
    "skins_local.json",
    "versions_cache.json",
    "launcher.log",
}
EXCLUDED_DIRS = {"logs", "temp", "skins_cache", "__pycache__"}


def fail(message: str) -> int:
    print(f"[ERROR] {message}")
    return 1


def restore_config() -> int:
    target = DIST / "config.json"
    if not CONFIG_BACKUP.is_file():
        print("No config backup found; the app will create defaults (skins enabled).")
        return 0
    try:
        data = json.loads(CONFIG_BACKUP.read_text(encoding="utf-8"))
    except Exception as exc:
        return fail(f"cannot read config backup: {exc}")
    if not isinstance(data, dict):
        return fail("config backup is not a JSON object")
    data["skins_enabled"] = True
    # Older builds could leave a replacement-character version filter after a
    # codepage mix-up.  Restore the default instead of carrying mojibake on.
    if data.get("version_filter") not in ("Релизы", "Снапшоты", "Все", "Установленные"):
        data["version_filter"] = "Релизы"
    try:
        tmp = target.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(tmp, target)
    except OSError as exc:
        return fail(f"cannot restore config: {exc}")
    print(f"Restored config: {target} (skins_enabled=true)")
    return 0


def copy_tools() -> int:
    tools_dir = DIST / "tools"
    tools_dir.mkdir(parents=True, exist_ok=True)
    for name in TOOLS:
        source = ROOT / "tools" / name
        if not source.is_file() and name == "authlib-injector.jar":
            source = AUTHLIB_FALLBACK
        if not source.is_file():
            return fail(f"missing {source}")
        target = tools_dir / name
        try:
            shutil.copyfile(source, target)
        except OSError as exc:
            return fail(f"cannot copy {source.name}: {exc}")
        print(f"Bundled tools/{name} ({target.stat().st_size} bytes)")
    return 0


def included_files():
    for path in sorted(DIST.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(DIST)
        parts = relative.parts
        if parts[0] in EXCLUDED_DIRS:
            continue
        if len(parts) == 1 and relative.name in EXCLUDED_FILES:
            continue
        if len(parts) == 1 and relative.suffix.lower() == ".log":
            continue
        if parts[0] == "tools" and relative.name not in TOOLS:
            continue
        yield path, relative


def build_zip() -> int:
    if not (DIST / "NOVA-Launcher.exe").is_file():
        return fail("dist/NOVA-Launcher/NOVA-Launcher.exe is missing")
    for name in TOOLS:
        if not (DIST / "tools" / name).is_file():
            return fail(f"dist/NOVA-Launcher/tools/{name} is missing")

    files = list(included_files())
    if not files:
        return fail("nothing to pack")
    tmp = FRIEND_ZIP.with_suffix(".zip.tmp")
    tmp.unlink(missing_ok=True)
    try:
        with zipfile.ZipFile(
            tmp,
            "w",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=6,
        ) as archive:
            for path, relative in files:
                archive.write(path, relative.as_posix())
        os.replace(tmp, FRIEND_ZIP)
    except Exception as exc:
        tmp.unlink(missing_ok=True)
        return fail(f"cannot create friend zip: {exc}")
    size = FRIEND_ZIP.stat().st_size
    print(f"Friend archive: {FRIEND_ZIP} ({len(files)} files, {size / (1024 * 1024):.1f} MiB)")
    return 0


def main() -> int:
    if not DIST.is_dir():
        return fail(f"dist folder not found: {DIST}")
    for step in (restore_config, copy_tools, build_zip):
        result = step()
        if result:
            return result
    return 0


if __name__ == "__main__":
    sys.exit(main())
