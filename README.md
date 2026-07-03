<div align="center">

<img src="assets/ozonemaster_icon.svg" alt="OzoneMaster" width="120" />

# OzoneMaster

**Optimization Zone Master**

Cross-platform virtual disk optimizer for Windows and Linux.

[![Visit ozonemaster.in](https://img.shields.io/badge/🌐_Visit-ozonemaster.in-2f81f7?style=for-the-badge)](https://ozonemaster.in)

[![Release](https://img.shields.io/github/v/release/pratham1kruk/OzoneMaster_Public_Release)](https://github.com/pratham1kruk/OzoneMaster_Public_Release/releases/latest)
[![License](https://img.shields.io/badge/license-Commercial-blue.svg)](#license)
[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20Linux-blue)](#installation)

[Download](https://github.com/pratham1kruk/OzoneMaster_Public_Release/releases/latest) · [Website](https://ozonemaster.in) · [Changelog](CHANGELOG.md) · [Report an Issue](../../issues)

</div>

---

## What is OzoneMaster?

OzoneMaster reclaims wasted space from virtual disks. Virtual machine and container disk images grow but rarely shrink on their own — deleted files inside a VHD, VDI, or QCOW2 stay allocated on your physical drive until something actively compacts them. OzoneMaster detects those virtual disks, safely shuts down any environment using them, and reclaims the unused space.

It's a native desktop app for Windows and Linux, distributed as a signed Windows installer and a Linux `.deb`/`tar.gz` package, with no telemetry beyond license verification for Pro accounts.

## Features

- **Automatic environment detection** — finds WSL, Docker, VMware, VirtualBox, and Hyper-V instances that are holding a disk open, and safely shuts them down before optimization with explicit user confirmation.
- **Multiple optimization engines** — `diskpart`/Hyper-V compact on Windows, `qemu-img` on Linux, selected automatically per format and platform.
- **Optimization history** — every run is logged to a local SQLite database so you can track space reclaimed over time.
- **Local MFA login** — username/password (bcrypt-hashed) plus TOTP two-factor authentication (compatible with Google Authenticator, Authy, etc.), with an optional RSA-4096 encryption layer on stored secrets. Nothing is ever written to disk in plaintext.
- **Scheduling & triggers** — queue disks for automatic optimization on a recurring schedule.
- **Main / Update modes** — the app runs with internet access blocked by default (Main mode); an explicit Update mode enables network access only for license verification and auto-updates.
- **Auto-updates** — checks GitHub Releases for new versions and updates in place, without touching user data.
- **User data preserved** — all installs and updates leave `~/.ozonemaster/` (or `%APPDATA%\OzoneMaster`) untouched.

## Supported formats

| Format | Free | Pro |
|--------|:----:|:---:|
| `.vhd`   | ✓ | ✓ |
| `.vhdx`  | ✓ | ✓ |
| WSL (`ext4.vhdx`) | ✓ | ✓ |
| Docker virtual disks | ✓ | ✓ |
| `.vmdk`  |   | ✓ |
| `.vdi`   |   | ✓ |
| `.qcow2` |   | ✓ |

Pro tier unlocks the additional formats and requires an active subscription, verified against the OzoneMaster license API.

## Installation

### Windows

1. Download the latest `OzoneMaster-v<version>-setup.exe` from [Releases](https://github.com/pratham1kruk/OzoneMaster_Public_Release/releases/latest).
2. Run the installer (requires administrator privileges — needed for `diskpart` and Hyper-V compact operations).
3. Launch OzoneMaster from the Start Menu or desktop shortcut.

Each release is published with its SHA-256 checksum for verification.

### Linux

1. Download the latest `.deb` (Debian/Ubuntu) or `.tar.gz` package from [Releases](https://github.com/pratham1kruk/OzoneMaster_Public_Release/releases/latest).
2. Install:
   ```bash
   sudo dpkg -i ozonemaster_<version>_amd64.deb
   ```
   or extract the tarball and run the included install script.
3. Launch OzoneMaster from your application menu, or run `ozonemaster` from a terminal (elevation via `sudo` is requested automatically when needed).

## Security & privacy

- Local credentials and keys are stored only on your own machine, never transmitted, and never written in plaintext.
- Network access is disabled by default; it's only enabled briefly to check your license and for updates.

## License

This is commercial, closed-source software. Downloading and running OzoneMaster is subject to the license terms presented during installation. Redistribution or reverse engineering of the compiled application is not permitted.

## Links

- Website: [ozonemaster.in](https://ozonemaster.in)
- Releases: [github.com/pratham1kruk/OzoneMaster_Public_Release/releases](https://github.com/pratham1kruk/OzoneMaster_Public_Release/releases)