# Changelog

---

## 1.0.0 — 2026-05-28

### Added
- VHD/VHDX optimization on Windows (Hyper-V compact + diskpart fallback)
- VHD/VHDX, VMDK, VDI, QCOW2 optimization on Linux via qemu-img
- WSL ext4.vhd and Docker virtual disk detection
- Free tier: .vhd / .vhdx
- Pro tier: .vmdk / .vdi / .qcow2 (requires subscription)
- TOTP MFA local login with setup wizard
- RSA-4096 key pair generation
- Optimization history (SQLite)
- Main mode (internet blocked) / Update mode (internet enabled)
- Pro verification via Vercel API — 7-day JWT token cache
- Auto-updater via GitHub Releases (runs in Update mode only)
- Windows NSIS installer — Start Menu, desktop shortcut, file associations
- Linux tar.gz + .deb installer — desktop entry, MIME types
- User data always preserved across installs and updates
