#!/usr/bin/env bash
# ================================================================
# installer/linux/build_linux_installer.sh
# ================================================================
# Called by GitHub Actions after PyInstaller.
# Also works locally: bash installer/linux/build_linux_installer.sh
#
# Produces:
#   dist/OzoneMaster-v{VERSION}-linux.tar.gz   (any distro)
#   dist/OzoneMaster-v{VERSION}-amd64.deb      (Debian/Ubuntu)
#
# Config written to /etc/ozonemaster/config (read by runtime_config.py):
#   VERIFY_ENDPOINT   ← pro_auth.py reads this (never hardcoded in binary)
#   INSTALL_DIR       ← updater.py reads this
#   WEBSITE_URL
#   GITHUB_RELEASE_URL
#   UPDATE_CHANNEL
#   VERSION
#
# To change Vercel URL without rebuilding:
#   Edit /etc/ozonemaster/config and restart the app.
#
# CI env vars (set as GitHub Secrets):
#   OZONE_VERIFY_URL
#   OZONE_WEBSITE_URL
#   OZONE_GITHUB_RELEASE_URL
#   OZONE_UPDATE_CHANNEL  (optional, defaults to "stable")
#
# USER DATA: ~/.ozonemaster/ is NEVER touched.
# ================================================================
set -euo pipefail

# ── Version from src/version.py ──────────────────────────────
VERSION=$(python3 -c "
import re, pathlib
t = pathlib.Path('src/version.py').read_text()
print(re.search(r'APP_VERSION\s*=\s*\"([^\"]+)\"', t).group(1))
")

# ── Config values (override via env vars in CI) ───────────────
VERIFY_URL="${OZONE_VERIFY_URL:-https://your-project.vercel.app/api/verify}"
WEBSITE_URL="${OZONE_WEBSITE_URL:-https://your-project.vercel.app}"
GITHUB_URL="${OZONE_GITHUB_RELEASE_URL:-https://github.com/your-username/OzoneMaster/releases/latest}"
CHANNEL="${OZONE_UPDATE_CHANNEL:-stable}"

APP="OzoneMaster"
LOWER="ozonemaster"
SRC="dist/${APP}"
OUT="dist"
INSTALL_DIR="/opt/${LOWER}"
CONFIG_DIR="/etc/${LOWER}"

RED='\033[0;31m'; GREEN='\033[0;32m'
YELLOW='\033[1;33m'; BLUE='\033[0;34m'; NC='\033[0m'
info() { echo -e "${BLUE}[build]${NC}  $*"; }
ok()   { echo -e "${GREEN}[ok]${NC}    $*"; }
warn() { echo -e "${YELLOW}[warn]${NC}  $*"; }
die()  { echo -e "${RED}[error]${NC} $*" >&2; exit 1; }

[[ -d "${SRC}" ]] || die "PyInstaller output not found at ${SRC}"

info "OzoneMaster v${VERSION} — VerifyEndpoint: ${VERIFY_URL}"

# ================================================================
# SHARED: generate /etc/ozonemaster/config content
# ================================================================
_config() {
cat << CFG
# OzoneMaster runtime configuration
# Written by installer — read by the app via src/security/runtime_config.py
# To update Vercel URL: edit this file and restart the app.
#
INSTALL_DIR=${INSTALL_DIR}
VERSION=${VERSION}
UPDATE_CHANNEL=${CHANNEL}
VERIFY_ENDPOINT=${VERIFY_URL}
WEBSITE_URL=${WEBSITE_URL}
GITHUB_RELEASE_URL=${GITHUB_URL}
CFG
}

# ================================================================
# 1. PORTABLE TAR.GZ
# ================================================================
build_tarball() {
    info "Building tar.gz…"
    local name="${APP}-v${VERSION}-linux"
    local stg="${OUT}/_tar/${name}"
    rm -rf "${stg}"
    mkdir -p "${stg}"

    cp -r "${SRC}/." "${stg}/"
    chmod -R 755 "${stg}"
    chmod +x "${stg}/${APP}"

    # Bundle version + config for install.sh to read
    echo "${VERSION}" > "${stg}/_bundle_version"
    _config         > "${stg}/_bundle_config"

    # ── Embedded install.sh ──────────────────────────────────
    cat > "${stg}/install.sh" << 'INSTALL_SH'
#!/usr/bin/env bash
# ================================================================
# OzoneMaster Linux Installer
# Usage:
#   sudo bash install.sh            install / upgrade
#   sudo bash install.sh --remove   uninstall
# ================================================================
set -euo pipefail

APP="OzoneMaster"
LOWER="ozonemaster"
INSTALL_DIR="/opt/${LOWER}"
CONFIG_DIR="/etc/${LOWER}"
BIN_LINK="/usr/local/bin/ozone"
DESKTOP_FILE="/usr/share/applications/${LOWER}.desktop"
ICON_DIR="/usr/share/icons/hicolor/256x256/apps"
MIME_FILE="/usr/share/mime/packages/${LOWER}.xml"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

RED='\033[0;31m'; GREEN='\033[0;32m'
YELLOW='\033[1;33m'; BLUE='\033[0;34m'; NC='\033[0m'
info() { echo -e "${BLUE}[INFO]${NC}  $*"; }
ok()   { echo -e "${GREEN}[OK]${NC}    $*"; }
warn() { echo -e "${YELLOW}[WARN]${NC}  $*"; }
die()  { echo -e "${RED}[ERROR]${NC} $*" >&2; exit 1; }

[[ $EUID -eq 0 ]] || die "Run as root:  sudo bash $0"

# ── Read bundled version ─────────────────────────────────────
BUNDLE_VERSION="unknown"
[[ -f "${SCRIPT_DIR}/_bundle_version" ]] && \
    BUNDLE_VERSION=$(cat "${SCRIPT_DIR}/_bundle_version")

# ── Remove ───────────────────────────────────────────────────
remove() {
    info "Removing ${APP}…"
    [[ -d "${INSTALL_DIR}" ]]  && rm -rf "${INSTALL_DIR}"  && ok "Removed ${INSTALL_DIR}"
    [[ -d "${CONFIG_DIR}" ]]   && rm -rf "${CONFIG_DIR}"   && ok "Removed ${CONFIG_DIR}"
    [[ -L "${BIN_LINK}" ]]     && rm -f  "${BIN_LINK}"     && ok "Removed ${BIN_LINK}"
    [[ -f "${DESKTOP_FILE}" ]] && rm -f  "${DESKTOP_FILE}" && ok "Removed .desktop"
    [[ -f "${MIME_FILE}" ]]    && rm -f  "${MIME_FILE}"
    rm -f "${ICON_DIR}/${LOWER}.png"
    update-desktop-database /usr/share/applications 2>/dev/null || true
    update-mime-database    /usr/share/mime         2>/dev/null || true
    warn "User data preserved: ~/.ozonemaster/"
    warn "To fully remove:     rm -rf ~/.ozonemaster/"
    ok "${APP} removed."
    exit 0
}
[[ "${1:-}" == "--remove" ]] && remove

# ── Install / upgrade ─────────────────────────────────────────
info "Installing OzoneMaster ${BUNDLE_VERSION}…"

# Remove old app files — user data at ~/.ozonemaster is untouched
rm -rf "${INSTALL_DIR}"
mkdir -p "${INSTALL_DIR}"
cp -r "${SCRIPT_DIR}/." "${INSTALL_DIR}/"
chmod -R 755 "${INSTALL_DIR}"
chmod +x "${INSTALL_DIR}/${APP}"
ok "App installed to ${INSTALL_DIR}"

# ── Runtime config ────────────────────────────────────────────
mkdir -p "${CONFIG_DIR}"
if [[ ! -f "${CONFIG_DIR}/config" ]]; then
    # First install — write bundled config
    [[ -f "${INSTALL_DIR}/_bundle_config" ]] && \
        cp "${INSTALL_DIR}/_bundle_config" "${CONFIG_DIR}/config"
fi
# Always update VERSION and INSTALL_DIR (safe on upgrade)
if [[ -f "${CONFIG_DIR}/config" ]]; then
    sed -i "s|^VERSION=.*|VERSION=${BUNDLE_VERSION}|"       "${CONFIG_DIR}/config"
    sed -i "s|^INSTALL_DIR=.*|INSTALL_DIR=${INSTALL_DIR}|"  "${CONFIG_DIR}/config"
fi
chmod 644 "${CONFIG_DIR}/config"
ok "Runtime config: ${CONFIG_DIR}/config"

# Remove installer artifacts from install dir
rm -f "${INSTALL_DIR}/install.sh" \
      "${INSTALL_DIR}/_bundle_version" \
      "${INSTALL_DIR}/_bundle_config"

# ── Launcher ──────────────────────────────────────────────────
cat > "${BIN_LINK}" << 'LAUNCHER'
#!/usr/bin/env bash
if [[ $EUID -ne 0 ]]; then
    exec sudo /opt/ozonemaster/OzoneMaster "$@"
else
    exec /opt/ozonemaster/OzoneMaster "$@"
fi
LAUNCHER
chmod 755 "${BIN_LINK}"
ok "Launcher: ${BIN_LINK}"

# ── Icon ──────────────────────────────────────────────────────
mkdir -p "${ICON_DIR}"
icon="${INSTALL_DIR}/assets/icons/ozonemaster.png"
if [[ -f "${icon}" ]]; then
    cp "${icon}" "${ICON_DIR}/${LOWER}.png"
    gtk-update-icon-cache -f "${ICON_DIR%/apps}" 2>/dev/null || true
fi

# ── Desktop entry ─────────────────────────────────────────────
cat > "${DESKTOP_FILE}" << DESKTOP
[Desktop Entry]
Version=1.0
Type=Application
Name=OzoneMaster
GenericName=Virtual Disk Optimizer
Comment=Optimize VHD, VHDX, VMDK, VDI, QCOW2 virtual disks
Exec=/usr/local/bin/ozone %f
Icon=ozonemaster
Terminal=false
StartupNotify=true
Categories=Utility;System;
MimeType=application/x-vhd;application/x-vmdk;application/x-vdi;application/x-qcow2;
Keywords=disk;virtual;optimize;compact;vhd;vmdk;vdi;qcow2;wsl;docker;
DESKTOP
update-desktop-database /usr/share/applications 2>/dev/null || true
ok ".desktop entry installed"

# ── MIME types ────────────────────────────────────────────────
mkdir -p /usr/share/mime/packages
cat > "${MIME_FILE}" << 'MIME'
<?xml version="1.0" encoding="UTF-8"?>
<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">
  <mime-type type="application/x-vhd">
    <comment>Virtual Hard Disk</comment>
    <glob pattern="*.vhd"/>
    <glob pattern="*.vhdx"/>
  </mime-type>
  <mime-type type="application/x-vmdk">
    <comment>VMware Virtual Disk</comment>
    <glob pattern="*.vmdk"/>
  </mime-type>
  <mime-type type="application/x-vdi">
    <comment>VirtualBox Disk Image</comment>
    <glob pattern="*.vdi"/>
  </mime-type>
  <mime-type type="application/x-qcow2">
    <comment>QEMU Copy-On-Write Disk</comment>
    <glob pattern="*.qcow2"/>
  </mime-type>
</mime-info>
MIME
update-mime-database /usr/share/mime 2>/dev/null || true
ok "MIME types registered"

echo ""
echo -e "\033[1m\033[32m══════════════════════════════════════\033[0m"
echo -e "\033[1m  OzoneMaster ${BUNDLE_VERSION} installed\033[0m"
echo -e "\033[32m══════════════════════════════════════\033[0m"
echo "  Launch:  ozone"
echo "  Or open from your application menu."
echo ""
INSTALL_SH

    chmod +x "${stg}/install.sh"

    cd "${OUT}/_tar"
    tar -czf "../${name}.tar.gz" "${name}/"
    cd - > /dev/null
    rm -rf "${OUT}/_tar"
    ok "→ ${OUT}/${name}.tar.gz"
}

# ================================================================
# 2. DEBIAN PACKAGE (.deb)
# ================================================================
build_deb() {
    if ! command -v dpkg-deb &>/dev/null; then
        warn "dpkg-deb not found — skipping .deb"
        return
    fi

    info "Building .deb…"
    local pkg="${APP}-v${VERSION}-amd64"
    local stg="${OUT}/_deb/${pkg}"
    rm -rf "${stg}"

    # App files
    mkdir -p "${stg}${INSTALL_DIR}"
    cp -r "${SRC}/." "${stg}${INSTALL_DIR}/"
    chmod -R 755 "${stg}${INSTALL_DIR}"
    chmod +x "${stg}${INSTALL_DIR}/${APP}"

    # Runtime config
    mkdir -p "${stg}${CONFIG_DIR}"
    _config > "${stg}${CONFIG_DIR}/config"
    chmod 644 "${stg}${CONFIG_DIR}/config"

    # Launcher
    mkdir -p "${stg}/usr/local/bin"
    cat > "${stg}/usr/local/bin/ozone" << 'LAUNCHER'
#!/usr/bin/env bash
if [[ $EUID -ne 0 ]]; then
    exec sudo /opt/ozonemaster/OzoneMaster "$@"
else
    exec /opt/ozonemaster/OzoneMaster "$@"
fi
LAUNCHER
    chmod 755 "${stg}/usr/local/bin/ozone"

    # Icon
    mkdir -p "${stg}/usr/share/icons/hicolor/256x256/apps"
    local icon="${SRC}/assets/icons/ozonemaster.png"
    [[ -f "${icon}" ]] && \
        cp "${icon}" "${stg}/usr/share/icons/hicolor/256x256/apps/${LOWER}.png"

    # Desktop entry
    mkdir -p "${stg}/usr/share/applications"
    cat > "${stg}/usr/share/applications/${LOWER}.desktop" << DESKTOP
[Desktop Entry]
Version=1.0
Type=Application
Name=OzoneMaster
GenericName=Virtual Disk Optimizer
Comment=Optimize VHD, VHDX, VMDK, VDI, QCOW2 virtual disks
Exec=/usr/local/bin/ozone %f
Icon=ozonemaster
Terminal=false
StartupNotify=true
Categories=Utility;System;
MimeType=application/x-vhd;application/x-vmdk;application/x-vdi;application/x-qcow2;
Keywords=disk;virtual;optimize;compact;vhd;vmdk;vdi;qcow2;wsl;docker;
DESKTOP

    # MIME types
    mkdir -p "${stg}/usr/share/mime/packages"
    cat > "${stg}/usr/share/mime/packages/${LOWER}.xml" << 'MIME'
<?xml version="1.0" encoding="UTF-8"?>
<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">
  <mime-type type="application/x-vhd">
    <comment>Virtual Hard Disk</comment>
    <glob pattern="*.vhd"/>
    <glob pattern="*.vhdx"/>
  </mime-type>
  <mime-type type="application/x-vmdk">
    <comment>VMware Virtual Disk</comment>
    <glob pattern="*.vmdk"/>
  </mime-type>
  <mime-type type="application/x-vdi">
    <comment>VirtualBox Disk Image</comment>
    <glob pattern="*.vdi"/>
  </mime-type>
  <mime-type type="application/x-qcow2">
    <comment>QEMU Copy-On-Write Disk</comment>
    <glob pattern="*.qcow2"/>
  </mime-type>
</mime-info>
MIME

    # DEBIAN/control
    mkdir -p "${stg}/DEBIAN"
    local kb; kb=$(du -sk "${stg}" | awk '{print $1}')
    cat > "${stg}/DEBIAN/control" << CTRL
Package: ${LOWER}
Version: ${VERSION}
Architecture: amd64
Maintainer: OzoneMaster <support@your-project.vercel.app>
Installed-Size: ${kb}
Depends: libgl1, libglib2.0-0
Recommends: qemu-utils
Section: utils
Priority: optional
Homepage: ${WEBSITE_URL}
Description: Virtual disk optimizer — VHD, VMDK, VDI, QCOW2
 OzoneMaster reclaims wasted space from virtual disk files used by
 WSL, Docker, VMware, VirtualBox, and Hyper-V.
 .
 Free tier: .vhd, .vhdx
 Pro tier:  .vmdk, .vdi, .qcow2 (subscription required)
CTRL

    # postinst
    cat > "${stg}/DEBIAN/postinst" << 'POSTINST'
#!/bin/sh
set -e
chmod 644 /etc/ozonemaster/config 2>/dev/null || true
update-desktop-database /usr/share/applications  2>/dev/null || true
update-mime-database    /usr/share/mime          2>/dev/null || true
gtk-update-icon-cache   /usr/share/icons/hicolor 2>/dev/null || true
POSTINST
    chmod 755 "${stg}/DEBIAN/postinst"

    # prerm
    cat > "${stg}/DEBIAN/prerm" << 'PRERM'
#!/bin/sh
set -e
update-desktop-database /usr/share/applications 2>/dev/null || true
update-mime-database    /usr/share/mime         2>/dev/null || true
PRERM
    chmod 755 "${stg}/DEBIAN/prerm"

    # postrm — purge removes /etc only, ~/.ozonemaster is NEVER removed
    cat > "${stg}/DEBIAN/postrm" << 'POSTRM'
#!/bin/sh
if [ "$1" = "purge" ]; then
    rm -rf /etc/ozonemaster 2>/dev/null || true
fi
# ~/.ozonemaster (user data) is never removed by package manager
POSTRM
    chmod 755 "${stg}/DEBIAN/postrm"

    dpkg-deb --build --root-owner-group "${stg}" "${OUT}/${pkg}.deb"
    rm -rf "${OUT}/_deb"
    ok "→ ${OUT}/${pkg}.deb"
}

# ── Main ─────────────────────────────────────────────────────
mkdir -p "${OUT}"
build_tarball
build_deb

echo ""
ok "Done:"
ls -lh \
    "${OUT}/OzoneMaster-v${VERSION}-linux.tar.gz" \
    "${OUT}/OzoneMaster-v${VERSION}-amd64.deb" 2>/dev/null || true
