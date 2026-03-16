; OzoneMaster Windows Installer
; Build with: makensis installer.nsi
; Requires: NSIS 3.x  https://nsis.sourceforge.io
;
; Features:
;   - Install to Program Files
;   - Desktop + Start Menu shortcuts
;   - Uninstaller registered in Add/Remove Programs
;   - Repair and update modes
;   - UAC elevation required

;--------------------------------------------------
; General
;--------------------------------------------------

!define APP_NAME        "OzoneMaster"
!define APP_VERSION     "1.0.0"
!define APP_PUBLISHER   "OzoneMaster Project"
!define APP_URL         "https://github.com/pratham1kruk/ozonemaster"
!define APP_EXE         "OzoneMaster.exe"
!define APP_ICON        "assets\icons\ozonemaster.ico"
!define UNINSTALL_KEY   "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP_NAME}"
!define INSTALL_DIR     "$PROGRAMFILES64\${APP_NAME}"

Name                    "${APP_NAME} ${APP_VERSION}"
OutFile                 "OzoneMaster-${APP_VERSION}-Setup.exe"
InstallDir              "${INSTALL_DIR}"
InstallDirRegKey        HKLM "${UNINSTALL_KEY}" "InstallLocation"
RequestExecutionLevel   admin          ; Always run as admin
SetCompressor           /SOLID lzma
Unicode                 True

;--------------------------------------------------
; Modern UI
;--------------------------------------------------

!include "MUI2.nsh"
!include "LogicLib.nsh"

!define MUI_ABORTWARNING
!define MUI_ICON                "${APP_ICON}"
!define MUI_UNICON              "${APP_ICON}"
!define MUI_WELCOMEFINISHPAGE_BITMAP "assets\installer_banner.bmp"
!define MUI_HEADERIMAGE
!define MUI_HEADERIMAGE_BITMAP  "assets\installer_header.bmp"

; Pages
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE    "LICENSE.txt"
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

; Uninstall pages
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_UNPAGE_FINISH

!insertmacro MUI_LANGUAGE "English"

;--------------------------------------------------
; Version info
;--------------------------------------------------

VIProductVersion "${APP_VERSION}.0"
VIAddVersionKey  "ProductName"      "${APP_NAME}"
VIAddVersionKey  "ProductVersion"   "${APP_VERSION}"
VIAddVersionKey  "CompanyName"      "${APP_PUBLISHER}"
VIAddVersionKey  "FileDescription"  "OzoneMaster Installer"
VIAddVersionKey  "FileVersion"      "${APP_VERSION}"
VIAddVersionKey  "LegalCopyright"   "© 2025 ${APP_PUBLISHER}"

;--------------------------------------------------
; Installer sections
;--------------------------------------------------

Section "OzoneMaster (required)" SEC_MAIN
  SectionIn RO   ; Cannot be deselected

  SetOutPath "$INSTDIR"

  ; Core application files
  File /r "dist\OzoneMaster\*.*"

  ; Write uninstaller
  WriteUninstaller "$INSTDIR\Uninstall.exe"

  ; Registry: Add/Remove Programs entry
  WriteRegStr   HKLM "${UNINSTALL_KEY}" "DisplayName"          "${APP_NAME}"
  WriteRegStr   HKLM "${UNINSTALL_KEY}" "DisplayVersion"       "${APP_VERSION}"
  WriteRegStr   HKLM "${UNINSTALL_KEY}" "Publisher"            "${APP_PUBLISHER}"
  WriteRegStr   HKLM "${UNINSTALL_KEY}" "URLInfoAbout"         "${APP_URL}"
  WriteRegStr   HKLM "${UNINSTALL_KEY}" "InstallLocation"      "$INSTDIR"
  WriteRegStr   HKLM "${UNINSTALL_KEY}" "UninstallString"      '"$INSTDIR\Uninstall.exe"'
  WriteRegStr   HKLM "${UNINSTALL_KEY}" "DisplayIcon"          "$INSTDIR\${APP_EXE}"
  WriteRegDWORD HKLM "${UNINSTALL_KEY}" "NoModify"             1
  WriteRegDWORD HKLM "${UNINSTALL_KEY}" "NoRepair"             0

  ; File association: .vhd, .vhdx
  WriteRegStr HKCR ".vhd"  ""  "OzoneMaster.VHD"
  WriteRegStr HKCR "OzoneMaster.VHD" "" "Virtual Hard Disk"
  WriteRegStr HKCR "OzoneMaster.VHD\shell\open\command" "" '"$INSTDIR\${APP_EXE}" "%1"'

  WriteRegStr HKCR ".vhdx" ""  "OzoneMaster.VHDX"
  WriteRegStr HKCR "OzoneMaster.VHDX" "" "Virtual Hard Disk (Extended)"
  WriteRegStr HKCR "OzoneMaster.VHDX\shell\open\command" "" '"$INSTDIR\${APP_EXE}" "%1"'

SectionEnd


Section "Desktop shortcut" SEC_DESKTOP
  CreateShortcut "$DESKTOP\${APP_NAME}.lnk" \
                 "$INSTDIR\${APP_EXE}"       \
                 ""                          \
                 "$INSTDIR\${APP_EXE}"       \
                 0
SectionEnd


Section "Start Menu shortcut" SEC_STARTMENU
  CreateDirectory "$SMPROGRAMS\${APP_NAME}"
  CreateShortcut  "$SMPROGRAMS\${APP_NAME}\${APP_NAME}.lnk" \
                  "$INSTDIR\${APP_EXE}" "" "$INSTDIR\${APP_EXE}" 0
  CreateShortcut  "$SMPROGRAMS\${APP_NAME}\Uninstall.lnk" \
                  "$INSTDIR\Uninstall.exe"
SectionEnd


;--------------------------------------------------
; Section descriptions (shown in component page)
;--------------------------------------------------

!insertmacro MUI_FUNCTION_DESCRIPTION_BEGIN
  !insertmacro MUI_DESCRIPTION_TEXT ${SEC_MAIN}      "Core OzoneMaster application (required)"
  !insertmacro MUI_DESCRIPTION_TEXT ${SEC_DESKTOP}   "Add a shortcut to your desktop"
  !insertmacro MUI_DESCRIPTION_TEXT ${SEC_STARTMENU} "Add shortcuts to the Start Menu"
!insertmacro MUI_FUNCTION_DESCRIPTION_END


;--------------------------------------------------
; Uninstaller
;--------------------------------------------------

Section "Uninstall"
  ; Remove files
  RMDir /r "$INSTDIR"

  ; Remove shortcuts
  Delete "$DESKTOP\${APP_NAME}.lnk"
  RMDir /r "$SMPROGRAMS\${APP_NAME}"

  ; Remove registry entries
  DeleteRegKey HKLM "${UNINSTALL_KEY}"
  DeleteRegKey HKCR "OzoneMaster.VHD"
  DeleteRegKey HKCR "OzoneMaster.VHDX"
  DeleteRegKey HKCR ".vhd"
  DeleteRegKey HKCR ".vhdx"

  ; Do NOT remove user data (~/.ozonemaster) — preserve credentials/history
  MessageBox MB_OK "OzoneMaster has been uninstalled.$\n\
Your credentials and history in %USERPROFILE%\.ozonemaster\ have been preserved."
SectionEnd


;--------------------------------------------------
; Functions
;--------------------------------------------------

Function .onInit
  ; Check if already installed — offer repair/update
  ReadRegStr $R0 HKLM "${UNINSTALL_KEY}" "DisplayVersion"
  ${If} $R0 != ""
    MessageBox MB_YESNO|MB_ICONQUESTION \
      "${APP_NAME} $R0 is already installed.$\n\
Do you want to reinstall / update to ${APP_VERSION}?" \
      IDYES +2
    Abort
  ${EndIf}
FunctionEnd
