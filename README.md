<div align="center">

<img src="assets/ozonemaster_icon.svg" alt="OzoneMaster" width="90" />

### OzoneMaster

![Now with auto-updates via GitHub Releases](https://img.shields.io/badge/⚡_NOW_WITH-Auto--updates_via_GitHub_Releases-0f2e22?labelColor=0a1f18&color=0a1f18&style=flat-square)

# Reclaim wasted space from virtual disks

OzoneMaster compacts VHD, VHDX, VMDK, VDI, and QCOW2 files — freeing real gigabytes your VM forgot to return.
Works with WSL, Docker, VMware, VirtualBox, and Hyper‑V.

[![Download free](https://img.shields.io/badge/⬇_Download_free-1a9c6d?style=for-the-badge)](https://github.com/pratham1kruk/OzoneMaster_Public_Release/releases/latest)
[![View pricing](https://img.shields.io/badge/View_pricing_→-1c1c28?style=for-the-badge)](https://ozonemaster.in/pricing)

<br>

| **Free** | **Pro** | **7‑day** |
|:---:|:---:|:---:|
| VHD / VHDX | VMDK / VDI / QCOW2 | Offline token |

<br>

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

- **One-click disk optimization** — scans your machine for virtual disks and reclaims space that's been silently wasted, without touching your data.
- **Smart environment detection** — automatically finds active WSL, Docker, VMware, VirtualBox, and Hyper-V sessions holding a disk open, and safely closes them before optimizing, with your confirmation at every step.
- **Scheduled optimization & reminders** — set up recurring optimization runs on a daily, weekly, or monthly cadence, or configure reminder-only notifications so you never forget to run a manual pass. Missed runs are detected and flagged the next time the app opens.
- **Optimization history** — a running record of every optimization, so you can see space reclaimed over time.
- **Two-layer account security** — sign in with a password plus a TOTP authenticator code (scan a QR code once with Google Authenticator, Authy, or any compatible app), so your license and account can't be accessed with a password alone.
- **Linked to your OzoneMaster account** — each install securely registers itself to your ozonemaster.in account, so your Pro license, plan, and device are always kept in sync.
- **Privacy-first networking** — the app runs offline by default; it only connects out briefly to confirm your license and check for updates, never to transmit your files or disk contents.
- **Seamless auto-updates** — new versions are delivered automatically, with your settings and history always preserved.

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

Pro tier unlocks the additional formats and requires an active subscription, verified through your linked OzoneMaster account.

## Pricing

Free forever for VHD/VHDX. Upgrade to Pro for VMware, VirtualBox, and QEMU/KVM support.

| | Free | Pro Monthly | Pro Quarterly 🏆 Best value | Pro Yearly |
|---|:---:|:---:|:---:|:---:|
| **Price** | ₹0 forever | ₹57 / month | ₹159 / 3 months | ₹650 / year |
| .vhd / .vhdx optimization | ✓ | ✓ | ✓ | ✓ |
| WSL & Docker disk detection | ✓ | ✓ | ✓ | ✓ |
| Password + authenticator (2FA) login | ✓ | ✓ | ✓ | ✓ |
| Optimization history | ✓ | ✓ | ✓ | ✓ |
| Auto-updater | ✓ | ✓ | ✓ | ✓ |
| .vmdk / .vdi / .qcow2 optimization | – | ✓ | ✓ | ✓ |
| 7-day signed offline token | – | ✓ | ✓ | ✓ |
| Priority support | – | ✓ | ✓ | ✓ |

See [ozonemaster.in/pricing](https://ozonemaster.in/pricing) for full plan details and to subscribe.

## Installation

### Windows

1. Download the latest setup file from [Releases](https://github.com/pratham1kruk/OzoneMaster_Public_Release/releases/latest).
2. Run the installer. OzoneMaster requests administrator privileges — scanning and optimizing virtual disks requires elevated access on Windows.
3. Launch OzoneMaster from the Start Menu or desktop shortcut.

Each release is published with its SHA-256 checksum for verification.

### Linux

1. Download the latest `.deb` (Debian/Ubuntu) or `.tar.gz` package from [Releases](https://github.com/pratham1kruk/OzoneMaster_Public_Release/releases/latest).
2. Install:
   ```bash
   sudo dpkg -i ozonemaster_<version>_amd64.deb
   ```
   or extract the tarball and run the included install script.
3. Launch OzoneMaster. You'll be prompted for `sudo` access — scanning and optimizing virtual disks requires elevated privileges on Linux as well.

## Security & privacy

- **Two-layer sign-in** — your OzoneMaster account is protected by a password plus a time-based authenticator code, set up once by scanning a QR code with your preferred authenticator app.
- **Local-first by design** — your credentials and license data stay on your own machine and are never transmitted or stored in plaintext.
- **Minimal networking** — the app runs offline by default (Main mode) and only connects briefly, in Update mode, to confirm your license and check for new versions — never to read or upload your files.
- **Account-linked licensing** — each installation is securely linked to your ozonemaster.in account, so your Pro plan follows you and can be verified without exposing your data.

## License

This is commercial, closed-source software. Downloading and running OzoneMaster is subject to the license terms presented during installation. Redistribution or reverse engineering of the compiled application is not permitted.

## Links

- Website: [ozonemaster.in](https://ozonemaster.in)
- Releases: [github.com/pratham1kruk/OzoneMaster_Public_Release/releases](https://github.com/pratham1kruk/OzoneMaster_Public_Release/releases)