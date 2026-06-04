@echo off
:: ================================================================
:: build_local.bat — OzoneMaster local Windows build
:: ================================================================
setlocal EnableDelayedExpansion

:: ── Read version via helper script ───────────────────────────
python getver.py > _version.txt 2>nul
set /p VERSION=<_version.txt
del _version.txt 2>nul

if "%VERSION%"=="" (
    echo [ERROR] Could not read version. Make sure getver.py is in project root.
    pause & exit /b 1
)

echo.
echo ================================================================
echo  OzoneMaster v%VERSION% -- Local Build
echo ================================================================
echo.

:: ── Clean ────────────────────────────────────────────────────
echo [1/3] Cleaning previous build...
if exist dist\OzoneMaster rmdir /s /q dist\OzoneMaster
if exist build             rmdir /s /q build
echo       Done.
echo.

:: ── PyInstaller ──────────────────────────────────────────────
echo [2/3] Running PyInstaller...
pyinstaller OzoneMaster.spec --noconfirm
if errorlevel 1 (
    echo [ERROR] PyInstaller failed.
    pause & exit /b 1
)
if not exist dist\OzoneMaster\OzoneMaster.exe (
    echo [ERROR] OzoneMaster.exe not found after build.
    pause & exit /b 1
)
echo       Done -- dist\OzoneMaster\
echo.

:: ── NSIS ─────────────────────────────────────────────────────
echo [3/3] Running makensis...

:: Add NSIS to PATH
set PATH=%PATH%;C:\Program Files (x86)\NSIS

set VERIFY_URL=https://your-project.vercel.app/api/verify
set WEBSITE_URL=https://your-project.vercel.app
set GITHUB_URL=https://github.com/your-username/OzoneMaster-releases/releases/latest

makensis /DVERSION=%VERSION% /DVERIFY_URL=%VERIFY_URL% /DWEBSITE_URL=%WEBSITE_URL% /DGITHUB_RELEASE_URL=%GITHUB_URL% installer\windows\ozone_installer.nsi

if errorlevel 1 (
    echo [ERROR] makensis failed.
    pause & exit /b 1
)

set OUTFILE=installer\windows\OzoneMaster-v%VERSION%-setup.exe
if not exist "%OUTFILE%" (
    echo [ERROR] %OUTFILE% not found.
    pause & exit /b 1
)

echo.
echo ================================================================
echo  BUILD COMPLETE: %OUTFILE%
echo ================================================================
echo.
pause