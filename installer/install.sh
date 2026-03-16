#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────────
# OzoneMaster Linux Installer v1.0.0
# Usage:
#   sudo bash install.sh            — fresh install
#   sudo bash install.sh --repair   — repair existing install
#   sudo bash install.sh --update   — update to latest version
#   sudo bash install.sh --remove   — uninstall
#
# Installs to:
#   /opt/ozonemaster/         application files
#   /usr/local/bin/ozone      launcher symlink
#   /usr/share/applications/  .desktop entry (GNOME/KDE)
# ──────────────────────────────────────────────────────────────

set -euo pipefail

APP_NAME="OzoneMaster"
APP_VERSION="1.0.0"
INSTALL_DIR="/opt/ozonemaster"
BIN_LINK="/usr/local/bin/ozone"
DESKTOP_FILE="/usr/share/applications/ozonemaster.desktop"
ICON_DIR="/usr/share/icons/hicolor/256x256/apps"
ICON_FILE="${ICON_DIR}/ozonemaster.png"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# ── Colours ────────────────────────────────────

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
BOLD='\033[1m'
NC='\033[0m'

info()  { echo -e "${BLUE}[INFO]${NC}  $*"; }
ok()    { echo -e "${GREEN}[OK]${NC}    $*"; }
warn()  { echo -e "${YELLOW}[WARN]${NC}  $*"; }
error() { echo -e "${RED}[ERROR]${NC} $*" >&2; exit 1; }

# ── Root check ─────────────────────────────────

require_root() {
    if [[ $EUID -ne 0 ]]; then
        error "This installer must be run as root. Use: sudo bash $0"
    fi
}

# ── Dependency check ────────────────────────────

check_deps() {
    info "Checking dependencies…"
    local missing=()

    command -v python3 &>/dev/null || missing+=("python3")
    command -v pip3    &>/dev/null || missing+=("python3-pip")

    if [[ ${#missing[@]} -gt 0 ]]; then
        warn "Missing packages: ${missing[*]}"
        info "Attempting to install via package manager…"

        if command -v apt-get &>/dev/null; then
            apt-get install -y "${missing[@]//python3-pip/python3-pip}" 2>/dev/null || true
        elif command -v dnf &>/dev/null; then
            dnf install -y "${missing[@]}" 2>/dev/null || true
        elif command -v pacman &>/dev/null; then
            pacman -S --noconfirm python python-pip 2>/dev/null || true
        fi
    fi

    # qemu-img (needed for Linux optimization)
    if ! command -v qemu-img &>/dev/null; then
        warn "qemu-img not found — .vmdk/.vdi/.qcow2 optimization will be unavailable"
        warn "Install with:  sudo apt install qemu-utils   (Debian/Ubuntu)"
        warn "               sudo dnf install qemu-img     (Fedora)"
    else
        ok "qemu-img found: $(qemu-img --version | head -1)"
    fi

    ok "Dependency check complete"
}

# ── Install Python packages ─────────────────────

install_python_deps() {
    info "Installing Python dependencies…"
    pip3 install --quiet --break-system-packages \
        PySide6 psutil cryptography pyotp qrcode 2>/dev/null \
        || pip3 install --quiet \
        PySide6 psutil cryptography pyotp qrcode
    ok "Python packages installed"
}

# ── Copy application files ──────────────────────

install_files() {
    info "Installing to ${INSTALL_DIR}…"
    mkdir -p "${INSTALL_DIR}"
    cp -r "${SCRIPT_DIR}/../"* "${INSTALL_DIR}/"
    chmod -R 755 "${INSTALL_DIR}"
    ok "Application files copied"
}

# ── Launcher symlink ────────────────────────────

install_launcher() {
    info "Creating launcher: ${BIN_LINK}"
    cat > "${BIN_LINK}" <<'LAUNCHER'
#!/usr/bin/env bash
# OzoneMaster launcher — requires root (sudo)
if [[ $EUID -ne 0 ]]; then
    exec sudo python3 /opt/ozonemaster/main.py "$@"
else
    exec python3 /opt/ozonemaster/main.py "$@"
fi
LAUNCHER
    chmod 755 "${BIN_LINK}"
    ok "Launcher created: ozone"
}

# ── Desktop entry ───────────────────────────────

install_desktop_entry() {
    info "Installing .desktop entry…"
    mkdir -p "${ICON_DIR}"

    # Copy icon if available
    local icon_src="${SCRIPT_DIR}/../assets/icons/ozonemaster.png"
    if [[ -f "${icon_src}" ]]; then
        cp "${icon_src}" "${ICON_FILE}"
        gtk-update-icon-cache -f "${ICON_DIR%/apps}" 2>/dev/null || true
    fi

    cat > "${DESKTOP_FILE}" <<DESKTOP
[Desktop Entry]
Version=1.0
Type=Application
Name=OzoneMaster
GenericName=Virtual Disk Optimizer
Comment=Offline virtual disk optimizer for VHD, VMDK, VDI, and QCOW2
Exec=ozone %f
Icon=ozonemaster
Terminal=false
StartupNotify=true
Categories=Utility;System;
MimeType=application/x-vhd;application/x-vmdk;application/x-vdi;application/x-qcow2;
Keywords=disk;virtual;optimize;compact;vhd;vmdk;vdi;qcow2;
DESKTOP

    update-desktop-database /usr/share/applications 2>/dev/null || true
    ok ".desktop entry installed"
}

# ── MIME type associations ──────────────────────

install_mime_types() {
    info "Registering MIME types…"
    local xml_file="/usr/share/mime/packages/ozonemaster.xml"

    cat > "${xml_file}" <<'MIME'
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
    <comment>VirtualBox Virtual Disk</comment>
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
}

# ── Remove ──────────────────────────────────────

remove() {
    info "Removing ${APP_NAME}…"

    [[ -d "${INSTALL_DIR}" ]]     && rm -rf "${INSTALL_DIR}"    && ok "Removed ${INSTALL_DIR}"
    [[ -L "${BIN_LINK}" ]]        && rm -f  "${BIN_LINK}"       && ok "Removed ${BIN_LINK}"
    [[ -f "${DESKTOP_FILE}" ]]    && rm -f  "${DESKTOP_FILE}"   && ok "Removed desktop entry"
    [[ -f "${ICON_FILE}" ]]       && rm -f  "${ICON_FILE}"
    [[ -f "/usr/share/mime/packages/ozonemaster.xml" ]] && \
        rm -f "/usr/share/mime/packages/ozonemaster.xml"

    update-desktop-database /usr/share/applications 2>/dev/null || true
    update-mime-database /usr/share/mime 2>/dev/null || true

    warn "User data preserved: ~/.ozonemaster/ (credentials, history, keys)"
    warn "To remove user data manually: rm -rf ~/.ozonemaster/"
    ok "${APP_NAME} uninstalled"
}

# ── Update ──────────────────────────────────────

update() {
    info "Updating ${APP_NAME} to ${APP_VERSION}…"
    # Preserve user data — only replace app files
    if [[ -d "${INSTALL_DIR}" ]]; then
        rm -rf "${INSTALL_DIR}"
    fi
    install_files
    install_python_deps
    ok "Update complete. User data (credentials, history) preserved."
}

# ── Repair ──────────────────────────────────────

repair() {
    info "Repairing ${APP_NAME} installation…"
    install_files
    install_python_deps
    install_launcher
    install_desktop_entry
    install_mime_types
    ok "Repair complete"
}

# ── Print summary ───────────────────────────────

print_summary() {
    echo ""
    echo -e "${BOLD}${GREEN}══════════════════════════════════════════${NC}"
    echo -e "${BOLD}  ${APP_NAME} ${APP_VERSION} installed successfully${NC}"
    echo -e "${GREEN}══════════════════════════════════════════${NC}"
    echo ""
    echo -e "  Launch from terminal:  ${BOLD}ozone${NC}"
    echo -e "  Or find it in your application menu."
    echo ""
    echo -e "  ${YELLOW}Note:${NC} Optimization requires root. The launcher"
    echo -e "  will automatically request sudo when needed."
    echo ""
}

# ── Main ────────────────────────────────────────

main() {
    require_root

    local mode="install"
    for arg in "$@"; do
        case "${arg}" in
            --remove)  mode="remove"  ;;
            --update)  mode="update"  ;;
            --repair)  mode="repair"  ;;
            --help|-h)
                echo "Usage: sudo bash $0 [--remove|--update|--repair]"
                exit 0
                ;;
        esac
    done

    echo ""
    echo -e "${BOLD}${BLUE}OzoneMaster ${APP_VERSION} — Linux Installer${NC}"
    echo -e "${BLUE}──────────────────────────────────────${NC}"
    echo ""

    case "${mode}" in
        install)
            check_deps
            install_python_deps
            install_files
            install_launcher
            install_desktop_entry
            install_mime_types
            print_summary
            ;;
        remove)
            remove
            ;;
        update)
            check_deps
            update
            install_launcher
            ;;
        repair)
            check_deps
            repair
            ;;
    esac
}

main "$@"
