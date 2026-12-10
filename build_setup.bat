@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "ROOT=%~dp0"
set "PYTHON=%ROOT%.venv\Scripts\python.exe"
set "DIST_DIR=%ROOT%dist\NOVA-Launcher"
set "SETUP_EXE=%ROOT%dist\NOVA-Launcher-Setup.exe"
set "PERSONAL_CFG=%ROOT%build\setup-personal-config.json"
set "APP_VERSION=1.0.0"
set "PF86=%ProgramFiles(x86)%"

if not exist "%PYTHON%" (
    echo [ERROR] Venv not found: %PYTHON%
    goto :fail
)
if not exist "%ROOT%build" mkdir "%ROOT%build"

echo === [1/6] Saving personal config.json ===
if exist "%PERSONAL_CFG%" del /q "%PERSONAL_CFG%"
if exist "%DIST_DIR%\config.json" copy /Y "%DIST_DIR%\config.json" "%PERSONAL_CFG%" >nul

echo === [2/6] Building the application (build.bat) ===
set "NOVA_NO_PAUSE=1"
call "%ROOT%build.bat"
set "BUILD_RC=%ERRORLEVEL%"
if not "%BUILD_RC%"=="0" (
    echo [ERROR] build.bat failed with code %BUILD_RC%.
    goto :restore_fail
)
if not exist "%DIST_DIR%\NOVA-Launcher.exe" (
    echo [ERROR] %DIST_DIR%\NOVA-Launcher.exe was not produced.
    goto :restore_fail
)

echo === [3/6] Making sure the installer cannot pick up personal data ===
if exist "%DIST_DIR%\config.json" del /q "%DIST_DIR%\config.json"
if exist "%DIST_DIR%\logs" rmdir /s /q "%DIST_DIR%\logs"
if exist "%DIST_DIR%\temp" rmdir /s /q "%DIST_DIR%\temp"
if exist "%DIST_DIR%\skins_cache" rmdir /s /q "%DIST_DIR%\skins_cache"
del /q "%DIST_DIR%\*.log" 2>nul

echo === [4/6] Locating Inno Setup compiler (ISCC.exe) ===
set "ISCC="
if defined ISCC_PATH if exist "%ISCC_PATH%" set "ISCC=%ISCC_PATH%"
if not defined ISCC if exist "%PF86%\Inno Setup 6\ISCC.exe" set "ISCC=%PF86%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not defined ISCC for /f "delims=" %%I in ('where ISCC.exe 2^>nul') do if not defined ISCC set "ISCC=%%I"
if not defined ISCC (
    echo [ERROR] ISCC.exe not found. Install Inno Setup 6 from https://jrsoftware.org/isdl.php
    echo         or set ISCC_PATH to the full path of ISCC.exe.
    goto :restore_fail
)
echo Using: %ISCC%

echo === [5/6] Compiling dist\NOVA-Launcher-Setup.exe ===
rem Inno Setup reads scripts without a BOM as ANSI -> add a UTF-8 BOM (Cyrillic text).
powershell -NoProfile -ExecutionPolicy Bypass -Command "foreach($f in 'installer.iss','legal_notice.txt'){ $p=Join-Path $pwd.Path $f; $t=[IO.File]::ReadAllText($p,[Text.Encoding]::UTF8); [IO.File]::WriteAllText($p,$t,(New-Object Text.UTF8Encoding($true))) }"
if exist "%SETUP_EXE%" del /q "%SETUP_EXE%"
"%ISCC%" /Qp "/DMyAppVersion=%APP_VERSION%" "%ROOT%installer.iss"
if errorlevel 1 (
    echo [ERROR] Inno Setup compilation failed.
    goto :restore_fail
)
if not exist "%SETUP_EXE%" (
    echo [ERROR] %SETUP_EXE% was not created.
    goto :restore_fail
)

echo === [6/6] Refreshing clean friends archive ===
"%PYTHON%" "%ROOT%build_friend_zip.py"
if errorlevel 1 (
    echo [ERROR] Friends archive packaging failed.
    goto :restore_fail
)

call :restore_config
echo.
echo ============================================================
echo  Installer:       %SETUP_EXE%
echo  Friends archive: %ROOT%dist\NOVA-Launcher-friends.zip
echo  Your personal config.json was restored in dist\NOVA-Launcher.
echo ============================================================
if not defined NOVA_CI pause
exit /b 0

:restore_config
if exist "%PERSONAL_CFG%" if exist "%DIST_DIR%" copy /Y "%PERSONAL_CFG%" "%DIST_DIR%\config.json" >nul
exit /b 0

:restore_fail
call :restore_config
:fail
echo.
echo [ERROR] build_setup.bat aborted.
if not defined NOVA_CI pause
exit /b 1
