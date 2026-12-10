#!/usr/bin/env bash
# NOVA Launcher — macOS build (single code base with Windows/Linux).
# Produces dist/NOVA-Launcher/NOVA-Launcher.app, NOVA-Launcher-macos.zip and
# (when hdiutil is available) NOVA-Launcher-macos.dmg next to it.
#
# pywebview uses the native Cocoa / WKWebView backend on macOS; the required
# pyobjc bridges are pulled in automatically by the pywebview macOS wheel.
set -euo pipefail
cd "$(dirname "$0")"

APP_NAME="NOVA-Launcher"
OUT_ZIP="${APP_NAME}-macos.zip"
OUT_DMG="${APP_NAME}-macos.dmg"
PYTHON_BIN="${PYTHON_BIN:-python3}"

# ------------------------------------------------------------- python deps
"$PYTHON_BIN" -m pip install --upgrade pip
"$PYTHON_BIN" -m pip install -r requirements.txt
# pywebview's Cocoa backend needs the Objective-C bridges.
"$PYTHON_BIN" -m pip install "pyobjc-framework-Cocoa" "pyobjc-framework-Quartz" 2>/dev/null || true

# --------------------------------------------------------------- bundle
# PyInstaller resolves --add-data sources relative to --specpath; absolute
# paths keep the bundle correct.  ${arr[@]+...} guards empty-array expansion
# under macOS's stock bash 3.2 with set -u.
ICON_ARGS=()
[ -f assets/icon.icns ] && ICON_ARGS=(--icon "$PWD/assets/icon.icns")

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
    --windowed \
    --name "$APP_NAME" \
    ${ICON_ARGS[@]+"${ICON_ARGS[@]}"} \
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
    --hidden-import webview.platforms.cocoa \
    --distpath dist \
    --workpath build/macos \
    --specpath build/macos \
    main.py

# Locate the produced app bundle (PyInstaller places it either directly in
# dist/ or inside the dist/<name>/ onedir folder depending on version).
APP_BUNDLE="$(find dist -maxdepth 3 -name "$APP_NAME.app" -type d 2>/dev/null | head -n 1)"
if [ -z "$APP_BUNDLE" ] || [ ! -d "$APP_BUNDLE" ]; then
    echo "[error] expected app bundle not found under dist/" >&2
    ls -R dist | head -40 >&2
    exit 1
fi
echo "[bundle] $APP_BUNDLE"

# Launcher-owned folders live next to the bundled binary (portable layout).
mkdir -p "$APP_BUNDLE/Contents/MacOS/logs" "$APP_BUNDLE/Contents/MacOS/temp"

# --------------------------------------------------------------- artifacts
ditto -c -k --sequesterRsrc --keepParent "$APP_BUNDLE" "$OUT_ZIP" 2>/dev/null \
    || zip -qr "$OUT_ZIP" "$APP_BUNDLE"
echo "[done] $OUT_ZIP"

if command -v hdiutil >/dev/null 2>&1; then
    STAGING="build/macos/dmg-staging"
    rm -rf "$STAGING"
    mkdir -p "$STAGING"
    cp -R "$APP_BUNDLE" "$STAGING/"
    ln -sf /Applications "$STAGING/Applications"
    rm -f "$OUT_DMG"
    hdiutil create -volname "$APP_NAME" -srcfolder "$STAGING" -ov -format UDZO "$OUT_DMG"
    echo "[done] $OUT_DMG"
fi
