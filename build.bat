@echo off
setlocal
cd /d "%~dp0"

set "PYTHON=%~dp0.venv\Scripts\python.exe"
if not exist "%PYTHON%" (
    echo [ERROR] Venv not found: %PYTHON%
    echo Create it first:
    echo   python -m venv .venv
    echo   .venv\Scripts\python.exe -m pip install -r requirements.txt
    if not defined NOVA_NO_PAUSE pause
    exit /b 1
)

rem Keep PyInstaller cache, temporary files and work directory on drive D:.
set "PYINSTALLER_CONFIG_DIR=%~dp0build\pyinstaller-config"
set "TEMP=%~dp0build\temp"
set "TMP=%~dp0build\temp"
if not exist "%TEMP%" mkdir "%TEMP%"
if not exist "%PYINSTALLER_CONFIG_DIR%" mkdir "%PYINSTALLER_CONFIG_DIR%"

rem --clean wipes dist, so keep the portable user config outside it.
set "DIST_DIR=%~dp0dist\NOVA-Launcher"
set "CONFIG_BACKUP=%~dp0build\dist-config-backup.json"
if exist "%CONFIG_BACKUP%" del /q "%CONFIG_BACKUP%"
if exist "%DIST_DIR%\config.json" copy /Y "%DIST_DIR%\config.json" "%CONFIG_BACKUP%" >nul

"%PYTHON%" -m PyInstaller ^
    --noconfirm ^
    --clean ^
    --onedir ^
    --windowed ^
    --noupx ^
    --name "NOVA-Launcher" ^
    --icon "%~dp0assets\icon.ico" ^
    --add-data "%~dp0assets;assets" ^
    --add-data "%~dp0web;web" ^
    --add-data "%~dp0tools\yggdrasil_key.pem;tools" ^
    --add-data "%~dp0tools\authlib-injector.jar;tools" ^
    --add-data "%~dp0supabase_schema.sql;." ^
    --add-data "%~dp0supabase_skins.sql;." ^
    --add-data "%~dp0supabase_chat.sql;." ^
    --collect-all customtkinter ^
    --collect-all minecraft_launcher_lib ^
    --collect-all requests ^
    --collect-all webview ^
    --collect-all pythonnet ^
    --collect-all clr_loader ^
    --hidden-import nova_bootstrap ^
    --hidden-import launcher.hooks ^
    --hidden-import launcher.net_patch ^
    --hidden-import launcher.first_run ^
    --hidden-import launcher.csl ^
    --hidden-import launcher.skins_extra ^
    --hidden-import webview.platforms.winforms ^
    --hidden-import webview.platforms.edgechromium ^
    --distpath "%~dp0dist" ^
    --workpath "%~dp0build" ^
    --specpath "%~dp0build" ^
    "%~dp0main.py"

if errorlevel 1 (
    echo.
    echo [ERROR] Build failed. See the output above.
    if not defined NOVA_NO_PAUSE pause
    exit /b 1
)

rem Restore the portable config, bundle the Yggdrasil key + authlib and build
rem a clean friend archive without personal config, caches, logs or dev keys.
"%PYTHON%" "%~dp0build_friend_zip.py"
if errorlevel 1 (
    echo.
    echo [ERROR] Packaging failed. See the output above.
    if not defined NOVA_NO_PAUSE pause
    exit /b 1
)

rem Build the installer and update the installed copy (desktop/start-menu
rem shortcuts) right away, unless NOVA_SKIP_INSTALL is set for automation.
set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if exist "%ISCC%" (
    "%ISCC%" "%~dp0installer.iss"
    if errorlevel 1 (
        echo.
        echo [ERROR] Installer build failed. See the output above.
        if not defined NOVA_NO_PAUSE pause
        exit /b 1
    )
    if defined NOVA_SKIP_INSTALL (
        echo Installed copy update skipped ^(NOVA_SKIP_INSTALL^).
    ) else (
        echo Updating the installed copy...
        start /wait "" "%~dp0dist\NOVA-Launcher-Setup.exe" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART
    )
) else (
    echo [WARN] Inno Setup 6 not found - installer build and auto-update skipped.
)

echo.
echo Done: %~dp0dist\NOVA-Launcher\NOVA-Launcher.exe
echo Installer: %~dp0dist\NOVA-Launcher-Setup.exe
echo Clean friend archive: %~dp0dist\NOVA-Launcher-friends.zip
echo The shared Supabase friends backend is built in.
echo A unique user id, secret and friend code are created on first launch.
if not defined NOVA_NO_PAUSE pause
exit /b 0
