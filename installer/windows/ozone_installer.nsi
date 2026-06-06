[binary file — content skipped]

────────────────────────────────────────────────────────────────────────
  installer/windows/ozone_installer.nsi
────────────────────────────────────────────────────────────────────────
; ================================================================
; OzoneMaster — Windows NSIS Installer
; ================================================================
;
; Build (GitHub Actions):
;   makensis /DVERSION=1.0.0 \
;            /DVERIFY_URL=https://x.vercel.app/api/verify \
;            /DWEBSITE_URL=https://x.vercel.app \
;            /DGITHUB_RELEASE_URL=https://github.com/.../releases/latest \
;            installer\windows\ozone_installer.nsi
;
; Local build (uses fallback defaults):
;   makensis installer\windows\ozone_installer.nsi
;
; Input  : dist\OzoneMaster\    (PyInstaller --onedir output)
; Output : OzoneMaster-v{VERSION}-setup.exe
;
; Registry keys written (read by app at runtime — no rebuild needed):
;   HKLM\Software\OzoneMaster\InstallDir
;   HKLM\Software\OzoneMaster\Version
;   HKLM\Software\OzoneMaster\VerifyEndpoint   ← pro_auth.py reads
;   HKLM\Software\OzoneMaster\WebsiteUrl
;   HKLM\Software\OzoneMaster\GitHubReleaseUrl ← updater.py reads
;   HKLM\Software\OzoneMaster\UpdateChannel
;
; To change Vercel URL without rebuilding:
;   Re-run the installer — overwrites registry keys only.
;   App files and user data are unaffected.
;
; User data: %APPDATA%\OzoneMaster\ is NEVER touched.
; ================================================================

Unicode True

!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "WinVer.nsh"
!include "x64.nsh"
!include "FileFunc.nsh"

; ── Injected by CI, fallback for local builds ────────────────
!ifndef VERSION
  !define VERSION "1.0.0"
!endif
!ifndef VERIFY_URL
  !define VERIFY_URL "https://ozonemaster-backend.vercel.app/api/verify/license"
!endif
!ifndef WEBSITE_URL
  !define WEBSITE_URL "https://ozonemaster.in"
!endif
!ifndef GITHUB_RELEASE_URL
  !define GITHUB_RELEASE_URL "https://github.com/pratham1kruk/OzoneMaster_Public_Release/releases/latest"
!endif

; ── App constants ─────────────────────────────────────────────
!define APP_NAME  "OzoneMaster"
!define APP_EXE   "OzoneMaster.exe"
!define PUBLISHER "OzoneMaster"
!define REG_APP   "Software\${APP_NAME}"
!define REG_UNI   "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_NAME}"
!define SRC_DIR   "..\..\dist\OzoneMaster"

; ── Installer settings ────────────────────────────────────────
Name              "${APP_NAME} ${VERSION}"
OutFile           "OzoneMaster-v${VERSION}-setup.exe"
InstallDir        "$PROGRAMFILES64\${APP_NAME}"
InstallDirRegKey  HKLM "${REG_APP}" "InstallDir"
RequestExecutionLevel admin
BrandingText      "${APP_NAME} v${VERSION}"
SetCompressor     /SOLID lzma
SetDatablockOptimize on
ShowInstDetails   show
ShowUnInstDetails show

; ── MUI ──────────────────────────────────────────────────────
!define MUI_ABORTWARNING
!define MUI_ICON    "..\..\assets\icons\ozonemaster.ico"
!define MUI_UNICON  "..\..\assets\icons\ozonemaster.ico"

!define MUI_WELCOMEPAGE_TITLE "Welcome to OzoneMaster ${VERSION}"
!define MUI_WELCOMEPAGE_TEXT  \
  "This will install OzoneMaster ${VERSION}.$\r$\n$\r$\n\
  Administrator privileges are required to compact virtual disks.$\r$\n$\r$\n\
  Your existing data and Pro status are always preserved."

!define MUI_FINISHPAGE_RUN          "$INSTDIR\${APP_EXE}"
!define MUI_FINISHPAGE_RUN_TEXT     "Launch OzoneMaster"
!define MUI_FINISHPAGE_LINK         "${WEBSITE_URL}"
!define MUI_FINISHPAGE_LINK_LOCATION "${WEBSITE_URL}"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE   "..\..\LICENSE"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "English"

; ── Version metadata ──────────────────────────────────────────
VIProductVersion  "${VERSION}.0"
VIAddVersionKey   "ProductName"     "${APP_NAME}"
VIAddVersionKey   "ProductVersion"  "${VERSION}"
VIAddVersionKey   "CompanyName"     "${PUBLISHER}"
VIAddVersionKey   "LegalCopyright"  "© 2026 ${PUBLISHER}"
VIAddVersionKey   "FileDescription" "${APP_NAME} Installer"
VIAddVersionKey   "FileVersion"     "${VERSION}.0"

; ================================================================
; INSTALL SECTION
; ================================================================
Section "OzoneMaster (required)" SecMain
    SectionIn RO

    ; Kill running instance
    FindProcDLL::FindProc "${APP_EXE}"
    ${If} $R0 == 1
        MessageBox MB_OKCANCEL|MB_ICONEXCLAMATION \
            "OzoneMaster is currently running.$\r$\nClick OK to close it and continue." \
            IDCANCEL abort_install
        nsExec::Exec 'taskkill /F /IM "${APP_EXE}"'
        Sleep 1500
    ${EndIf}

    ; Install application files
    ; User data at %APPDATA%\OzoneMaster is never in this dir
    SetOutPath "$INSTDIR"
    File /r "${SRC_DIR}\*.*"

    ; ── Registry: app identity ───────────────────────────────
    WriteRegStr   HKLM "${REG_APP}" "InstallDir"       "$INSTDIR"
    WriteRegStr   HKLM "${REG_APP}" "Version"          "${VERSION}"

    ; ── Registry: runtime config (read by app, never hardcoded) ─
    ; src/security/runtime_config.py reads these at startup
    WriteRegStr   HKLM "${REG_APP}" "VerifyEndpoint"   "${VERIFY_URL}"
    WriteRegStr   HKLM "${REG_APP}" "WebsiteUrl"       "${WEBSITE_URL}"
    WriteRegStr   HKLM "${REG_APP}" "GitHubReleaseUrl" "${GITHUB_RELEASE_URL}"
    WriteRegStr   HKLM "${REG_APP}" "UpdateChannel"    "stable"

    ; ── Add/Remove Programs ───────────────────────────────────
    WriteRegStr   HKLM "${REG_UNI}" "DisplayName"          "${APP_NAME}"
    WriteRegStr   HKLM "${REG_UNI}" "DisplayVersion"       "${VERSION}"
    WriteRegStr   HKLM "${REG_UNI}" "Publisher"            "${PUBLISHER}"
    WriteRegStr   HKLM "${REG_UNI}" "UninstallString"      '"$INSTDIR\uninstall.exe"'
    WriteRegStr   HKLM "${REG_UNI}" "QuietUninstallString" '"$INSTDIR\uninstall.exe" /S'
    WriteRegStr   HKLM "${REG_UNI}" "InstallLocation"      "$INSTDIR"
    WriteRegStr   HKLM "${REG_UNI}" "DisplayIcon"          "$INSTDIR\${APP_EXE}"
    WriteRegStr   HKLM "${REG_UNI}" "URLInfoAbout"         "${WEBSITE_URL}"
    WriteRegStr   HKLM "${REG_UNI}" "URLUpdateInfo"        "${GITHUB_RELEASE_URL}"
    WriteRegDWORD HKLM "${REG_UNI}" "NoModify"             1
    WriteRegDWORD HKLM "${REG_UNI}" "NoRepair"             1
    ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
    IntFmt $0 "0x%08X" $0
    WriteRegDWORD HKLM "${REG_UNI}" "EstimatedSize" "$0"

    ; ── File associations ─────────────────────────────────────
    ; All types registered now.
    ; Pro/free gating is enforced by the app (JWT tier), not the installer.

    ; Free tier
    WriteRegStr HKCR ".vhd"  "" "OzoneMaster.VHD"
    WriteRegStr HKCR "OzoneMaster.VHD" "" "Virtual Hard Disk"
    WriteRegStr HKCR "OzoneMaster.VHD\DefaultIcon" "" "$INSTDIR\${APP_EXE},0"
    WriteRegStr HKCR "OzoneMaster.VHD\shell\open\command" "" '"$INSTDIR\${APP_EXE}" "%1"'

    WriteRegStr HKCR ".vhdx" "" "OzoneMaster.VHDX"
    WriteRegStr HKCR "OzoneMaster.VHDX" "" "Virtual Hard Disk Extended"
    WriteRegStr HKCR "OzoneMaster.VHDX\DefaultIcon" "" "$INSTDIR\${APP_EXE},0"
    WriteRegStr HKCR "OzoneMaster.VHDX\shell\open\command" "" '"$INSTDIR\${APP_EXE}" "%1"'

    ; Pro tier
    WriteRegStr HKCR ".vmdk" "" "OzoneMaster.VMDK"
    WriteRegStr HKCR "OzoneMaster.VMDK" "" "VMware Virtual Disk"
    WriteRegStr HKCR "OzoneMaster.VMDK\DefaultIcon" "" "$INSTDIR\${APP_EXE},0"
    WriteRegStr HKCR "OzoneMaster.VMDK\shell\open\command" "" '"$INSTDIR\${APP_EXE}" "%1"'

    WriteRegStr HKCR ".vdi"  "" "OzoneMaster.VDI"
    WriteRegStr HKCR "OzoneMaster.VDI" "" "VirtualBox Disk Image"
    WriteRegStr HKCR "OzoneMaster.VDI\DefaultIcon" "" "$INSTDIR\${APP_EXE},0"
    WriteRegStr HKCR "OzoneMaster.VDI\shell\open\command" "" '"$INSTDIR\${APP_EXE}" "%1"'

    WriteRegStr HKCR ".qcow2" "" "OzoneMaster.QCOW2"
    WriteRegStr HKCR "OzoneMaster.QCOW2" "" "QEMU Copy-On-Write Disk"
    WriteRegStr HKCR "OzoneMaster.QCOW2\DefaultIcon" "" "$INSTDIR\${APP_EXE},0"
    WriteRegStr HKCR "OzoneMaster.QCOW2\shell\open\command" "" '"$INSTDIR\${APP_EXE}" "%1"'

    System::Call 'shell32::SHChangeNotify(i 0x8000000, i 0, p 0, p 0)'

    ; ── Shortcuts ─────────────────────────────────────────────
    CreateDirectory "$SMPROGRAMS\${APP_NAME}"
    CreateShortcut "$SMPROGRAMS\${APP_NAME}\${APP_NAME}.lnk" \
                   "$INSTDIR\${APP_EXE}" "" "$INSTDIR\${APP_EXE}" 0
    CreateShortcut "$SMPROGRAMS\${APP_NAME}\Uninstall ${APP_NAME}.lnk" \
                   "$INSTDIR\uninstall.exe"
    CreateShortcut "$DESKTOP\${APP_NAME}.lnk" \
                   "$INSTDIR\${APP_EXE}" "" "$INSTDIR\${APP_EXE}" 0

    WriteUninstaller "$INSTDIR\uninstall.exe"

    Goto done
    abort_install:
        Abort "Installation cancelled."
    done:
SectionEnd

; ================================================================
; UNINSTALL SECTION
; ================================================================
Section "Uninstall"
    FindProcDLL::FindProc "${APP_EXE}"
    ${If} $R0 == 1
        MessageBox MB_OKCANCEL|MB_ICONEXCLAMATION \
            "OzoneMaster is running. Close it first." \
            IDCANCEL un_done
        nsExec::Exec 'taskkill /F /IM "${APP_EXE}"'
        Sleep 1500
    ${EndIf}

    ; Remove app files only — %APPDATA%\OzoneMaster is NEVER deleted
    RMDir /r "$INSTDIR"
    Delete "$DESKTOP\${APP_NAME}.lnk"
    RMDir /r "$SMPROGRAMS\${APP_NAME}"

    DeleteRegKey HKLM "${REG_APP}"
    DeleteRegKey HKLM "${REG_UNI}"

    DeleteRegKey HKCR "OzoneMaster.VHD"
    DeleteRegKey HKCR "OzoneMaster.VHDX"
    DeleteRegKey HKCR "OzoneMaster.VMDK"
    DeleteRegKey HKCR "OzoneMaster.VDI"
    DeleteRegKey HKCR "OzoneMaster.QCOW2"
    System::Call 'shell32::SHChangeNotify(i 0x8000000, i 0, p 0, p 0)'

    MessageBox MB_ICONINFORMATION \
        "OzoneMaster has been removed.$\r$\n$\r$\
        Your personal data (credentials, Pro token, history) at:$\r$\n\
        $\r$\n  %APPDATA%\OzoneMaster\$\r$\n$\r$\
        has been preserved. Delete it manually if you wish."

    un_done:
SectionEnd

; ================================================================
; CALLBACKS
; ================================================================
Function .onInit
    ${IfNot} ${RunningX64}
        MessageBox MB_ICONSTOP "OzoneMaster requires 64-bit Windows."
        Abort
    ${EndIf}
    ${IfNot} ${AtLeastWin10}
        MessageBox MB_ICONSTOP "OzoneMaster requires Windows 10 or later."
        Abort
    ${EndIf}

    ; Existing install — offer upgrade
    ReadRegStr $R0 HKLM "${REG_APP}" "InstallDir"
    ${If} $R0 != ""
        ReadRegStr $R1 HKLM "${REG_APP}" "Version"
        MessageBox MB_YESNO|MB_ICONQUESTION \
            "OzoneMaster $R1 is already installed.$\r$\n$\r$\
            Upgrade to version ${VERSION}?$\r$\n\
            Your data and Pro status will be preserved." \
            IDYES do_upgrade
        Abort
        do_upgrade:
        StrCpy $INSTDIR "$R0"
    ${EndIf}
FunctionEnd

────────────────────────────────────────────────────────────────────────
  main.py
────────────────────────────────────────────────────────────────────────
"""main.py — OzoneMaster entry point.

shell=False enforced everywhere — no shell string execution.

Fixes applied (2026-05-30):
  • Icon loading: resolves SVG and ICO via PyInstaller _MEIPASS + project root
    fallback chain so the top-left window icon is always visible.
  • Linux / WSL path compatibility: no Windows-only assumptions at import time.
"""

import sys
import os
from pathlib import Path


# ─────────────────────────────────────────────────────────────────────
# Icon resolution — called before QApplication to locate the file,
# but QIcon is created after QApplication exists.
# ─────────────────────────────────────────────────────────────────────

def _resolve_icon() -> Path | None:
    """
    Return the best available icon path, or None if nothing is found.

    Search order (first match wins):
      1. PyInstaller bundle root (_MEIPASS)         — SVG preferred, then ICO
      2. Project root next to main.py               — SVG preferred, then ICO
      3. assets/icons/ relative to project root     — ICO
    """
    # PyInstaller bundles assets relative to _MEIPASS
    bundle = Path(getattr(sys, "_MEIPASS", ""))

    candidates: list[Path] = []

    if bundle.exists():
        candidates += [
            bundle / "ozonemaster_icon.svg",
            bundle / "assets" / "icons" / "ozonemaster.ico",
        ]

    # Project root (running from source or as installed package)
    root = Path(__file__).parent.resolve()
    candidates += [
        root / "ozonemaster_icon.svg",
        root / "assets" / "icons" / "ozonemaster.ico",
        root / "assets" / "icons" / "ozonemaster.png",   # Linux fallback
    ]

    for p in candidates:
        if p.exists():
            return p

    return None


# ─────────────────────────────────────────────────────────────────────
# Privilege helpers
# ─────────────────────────────────────────────────────────────────────

def _check_privileges() -> bool:
    if sys.platform == "win32":
        import ctypes
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False
    return os.geteuid() == 0


def _relaunch_as_admin():
