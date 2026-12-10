#!/usr/bin/env bash
# NOVA Launcher — Linux x64 build (single code base with Windows/macOS).
# Produces dist/NOVA-Launcher/ and NOVA-Launcher-linux-x64.tar.gz next to it.
#
# pywebview uses the GTK + WebKit2 backend on Linux, so these system
# packages are required: python3-gi gir1.2-webkit2-4.1
set -euo pipefail
cd "$(dirname "$0")"

APP_NAME="NOVA-Launcher"
OUT_TARBALL="${APP_NAME}-linux-x64.tar.gz"
PYTHON_BIN="${PYTHON_BIN:-python3}"

# ------------------------------------------------------------- system deps
if command -v apt-get >/dev/null 2>&1; then
    SUDO=""
    if [ "$(id -u)" != "0" ] && command -v sudo >/dev/null 2>&1; then
        SUDO="sudo"
    fi
    if command -v dpkg >/dev/null 2>&1 && ! dpkg -s gir1.2-webkit2-4.1 >/dev/null 2>&1; then
        echo "[setup] installing GTK/WebKit dependencies for pywebview"
        $SUDO apt-get update -qq
        $SUDO apt-get install -y -qq python3-gi gir1.2-webkit2-4.1 libgirepository-1.0-1
    fi
fi

# ------------------------------------------------------------- python deps
"$PYTHON_BIN" -m pip install --upgrade pip
"$PYTHON_BIN" -m pip install -r requirements.txt

# --------------------------------------------------------------- bundle
# Icon is optional on Linux: PyInstaller accepts .png/.icns; fall back to the
# cross-platform .ico when no Linux-specific icon is shipped.
ICON_ARGS=()
if [ -f assets/icon.png ]; then
    ICON_ARGS=(--icon "$PWD/assets/icon.png")
elif [ -f assets/icon.icns ]; then
    ICON_ARGS=(--icon "$PWD/assets/icon.icns")
fi

# Windows-only .NET/WebView2 bootstrap is not collected on Linux.
# PyInstaller resolves --add-data sources relative to --specpath, so pass
# absolute source paths.
ADD_DATA=(--add-data "$PWD/assets:assets" --add-data "$PWD/web:web")
for f in supabase_schema.sql supabase_skins.sql supabase_chat.sql legal_notice.txt; do
    if [ -f "$f" ]; then
        ADD_DATA+=(--add-data "$PWD/$f:." )
    fi
done
if [ -f tools/yggdrasil_key.pem ]; then
    ADD_DATA+=(--add-data "$PWD/tools/yggdrasil_key.pem:tools")
fi
if [ -f tools/authlib-injector.jar ]; then
    ADD_DATA+=(--add-data "$PWD/tools/authlib-injector.jar:tools")
fi

"$PYTHON_BIN" -m PyInstaller \
    --noconfirm \
    --clean \
    --onedir \
    --name "$APP_NAME" \
    "${ICON_ARGS[@]}" \
    "${ADD_DATA[@]}" \
    --collect-all customtkinter \
    --collect-all minecraft_launcher_lib \
    --collect-all requests \
    --collect-all webview \
    --hidden-import nova_bootstrap \
    --hidden-import launcher.hooks \
    --hidden-import launcher.net_patch \
    --hidden-import launcher.first_run \
    --hidden-import launcher.csl \
    --hidden-import launcher.skins_extra \
    --hidden-import webview.platforms.gtk \
    --distpath dist \
    --workpath build/linux \
    --specpath build/linux \
    main.py

# Every launcher-owned folder must exist next to the binary (portable layout).
for d in logs temp; do
    mkdir -p "dist/$APP_NAME/$d"
done

# --------------------------------------------------------------- artifact
tar -czf "$OUT_TARBALL" -C dist "$APP_NAME"
echo "[done] $OUT_TARBALL"
