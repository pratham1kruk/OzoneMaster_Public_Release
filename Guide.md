<div align="center">

<img src="assets/ozonemaster_icon.svg" alt="OzoneMaster" width="90" />

# OzoneMaster — User Guide

Everything you need to install, set up, and get the most out of OzoneMaster.

[Website](https://ozonemaster.in) · [Pricing](https://ozonemaster.in/pricing) · [Dashboard](https://ozonemaster.in/dashboard) · [Downloads](https://github.com/pratham1kruk/OzoneMaster_Public_Release/releases/latest)

</div>

---

## Contents

1. [Getting Started](#1-getting-started)
2. [First-Run Setup](#2-first-run-setup)
3. [Main Mode vs. Update Mode](#3-main-mode-vs-update-mode)
4. [The Main Window](#4-the-main-window)
5. [Menu Reference](#5-menu-reference)
6. [Scanning & Optimizing Disks](#6-scanning--optimizing-disks)
7. [Scheduling & Reminders](#7-scheduling--reminders)
8. [Security Center](#8-security-center)
9. [Your OzoneMaster Account & Website](#9-your-ozonemaster-account--website)
10. [Free vs. Pro & Upgrading](#10-free-vs-pro--upgrading)
11. [Keeping OzoneMaster Updated](#11-keeping-ozonemaster-updated)
12. [Support](#12-support)

---

## 1. Getting Started

1. Download the installer for your platform from [Releases](https://github.com/pratham1kruk/OzoneMaster_Public_Release/releases/latest).
2. **Windows** — run the setup file and approve the administrator prompt.
3. **Linux** — install the `.deb` package (or extract the `.tar.gz`) and approve the `sudo` prompt on first launch.

OzoneMaster always asks for elevated (admin/sudo) access. This is required because scanning and optimizing virtual disks needs low-level access to your storage — the app cannot do its job without it, on either platform.

## 2. First-Run Setup

The first time you open OzoneMaster, a setup wizard walks you through creating your local account:

1. **Welcome** — a quick introduction to what's about to happen.
2. **Create your username and password** — a strength meter helps you choose a strong password. This password protects the app locally on this device.
3. **Contact details** — add an email and phone number, used for support and account recovery.
4. **Two-factor authentication (TOTP)** — OzoneMaster shows you a QR code. Scan it with an authenticator app (Google Authenticator, Authy, or any TOTP-compatible app), then enter the 6-digit code it generates to confirm the pairing. From this point on, signing in requires your password **and** a fresh code from your authenticator app.
5. **Optional encryption key pair** — you can generate an additional key pair used to secure your local session and communications with your OzoneMaster account. This is optional but recommended.
6. **Done** — the wizard closes and the main window opens.

This setup only runs once. If you ever need to reset your password, MFA, or keys afterward, use the **Security Center** described in [Section 8](#8-security-center).

## 3. Main Mode vs. Update Mode

OzoneMaster runs in one of two modes at any time, shown in the status bar at the bottom of the window:

| | **Main Mode** | **Update Mode** |
|---|---|---|
| Network | Offline | Online |
| Scan / Optimize | Enabled | Disabled |
| Purpose | Everyday disk optimization | Checking your license and installing updates |

**Main Mode** is the default. The app stays completely offline, and all scanning and optimization tools are active. This keeps your day-to-day use fully private — nothing about your disks or files ever leaves your machine.

**Update Mode** briefly connects to the internet, solely to confirm your Pro license status and check for new versions. Scan and Optimize are disabled while in this mode, since it's meant to be a short, purposeful step rather than your everyday working mode. Switch back to Main Mode from **Settings → Switch mode** once you're done.

## 4. The Main Window

The toolbar along the top gives you quick access to the core actions:

| Button | What it does |
|---|---|
| **＋ Add disk** | Add a virtual disk to your working queue. |
| **⬤ Scan** | Scan the queued disk(s) to see how much space can be reclaimed. |
| **■ Stop scan** | Cancel a scan that's currently running. |
| **⚡ Optimize** | Run optimization on the checked disk(s) and reclaim the space found by Scan. |
| **⎋ Recover disk** | Coming soon — currently shown but not yet active. |

The status bar shows, at a glance:
- **Mode** — Main ✓ or Update ⚠
- **Connectivity** — 🔒 Offline or 🌐 Online
- **Admin status** — 🛡 Admin active or 🔓 Admin revoked

If Scan or Optimize is greyed out, it's almost always because you're in Update Mode, or because admin/sudo access isn't currently active — switch back to Main Mode and confirm elevation to re-enable them.

## 5. Menu Reference

### Profile
- **Login / Logout** — sign in or out of your local OzoneMaster account.
- **Update profile** — change your username or password (requires your current password and a TOTP code).
- **Optimization history** — see a record of everything you've optimized and how much space was reclaimed.
- **Check for updates** — switches to Update Mode and checks for a new version.

### Checkup
- **Disk health check** — a quick status read on your disks.
- **MFA & admin security check** — opens the Security Center (see [Section 8](#8-security-center)).

### About
- **Version** — shows your current installed version.
- **Guide** — opens this guide inside the app, so you can keep it open while you work.
- **About** — general app and license information.

### Logs
- **View logs** — a session log of everything the app has done, useful for troubleshooting.

### Triggers
- **Auto scan / optimize** — set up a recurring schedule that automatically scans and/or optimizes your queued disks.
- **Schedule reminder** — set up a notification-only reminder that nudges you at a chosen time, without running anything automatically.
- **Current triggers** — view, edit, or cancel any schedules and reminders you've already set.

### Settings
- **Preferences** — general app preferences.
- **Switch mode** — toggle between Main Mode and Update Mode.
- **Pro Account / Upgrade to Pro** — manage your subscription or upgrade from Free to Pro.

## 6. Scanning & Optimizing Disks

1. Click **Add disk** and select the virtual disk file you want to work with (or a WSL/Docker disk detected automatically).
2. Click **Scan** to see how much reclaimable space is available.
3. If OzoneMaster detects the disk is currently in use by an environment (WSL, Docker, VMware, VirtualBox, or Hyper-V), it will ask for your confirmation before safely shutting that environment down — nothing is closed without you approving it first.
4. Check the disk(s) you want to reclaim space from and click **Optimize**.
5. Once complete, the result is added to your **Optimization history** (Profile menu), and synced to your account dashboard if you're signed in.

## 7. Scheduling & Reminders

OzoneMaster can take care of optimization on its own schedule, or simply remind you:

- **Auto scan / optimize** (Triggers menu) — choose a frequency (daily, weekly, monthly, or a custom date), a time, and which disks to include. You can choose to auto-scan only, or auto-scan and auto-optimize together. OzoneMaster will warn you a few minutes before a scheduled run so you're not caught off guard.
- **Schedule reminder** (Triggers menu) — a lighter option: set a recurring notification at a chosen time and frequency. Reminders don't run anything automatically — they just tell you it's time to check in.
- **Current triggers** (Triggers menu) — see everything you've scheduled in one place, with the ability to edit or cancel each entry.
- If your computer was off or asleep when a scheduled run was due, OzoneMaster detects the missed run and lets you know the next time you open the app.

All of your schedules and reminders are also visible from your account dashboard on the website (see [Section 9](#9-your-ozonemaster-account--website)), so you can check what's coming up without opening the app.

## 8. Security Center

Open it from **Checkup → MFA & admin security check**. It gives you a clear snapshot of:

- Your current mode (Main / Update)
- Whether admin/sudo elevation is active for this session
- Your internet connectivity status
- Your two-factor authentication status
- Whether your local encryption key pair is set up

From here you can:
- **Re-establish security** — switch back to Main Mode and re-confirm elevation in one step.
- **Regenerate your key pair** — issue a fresh set of local encryption keys if you ever suspect the old ones were compromised.
- **Reset your two-factor authentication** — generates a brand-new QR code to re-pair with your authenticator app, in case you lose access to your old one.

## 9. Your OzoneMaster Account & Website

Your local app account (created during setup) is separate from — but linked to — your **web account** at [ozonemaster.in](https://ozonemaster.in). The web account is what carries your subscription, license, and cross-device history.

**Creating a web account:**
1. Go to [ozonemaster.in/register](https://ozonemaster.in) and sign up with your email.
2. Verify your email using the code sent to you.
3. Log in — this is the account OzoneMaster on your desktop links to for Pro verification.

**Linking your device:**
The first time you connect to your account from the app (or the first time you check for updates in Update Mode), your installation registers itself securely to your web account. You can review this any time from **Profile → Update profile** in the app, which shows your local account details, your linked web account status (plan, expiry), and your registered device information.

**Your dashboard** (ozonemaster.in/dashboard) gives you a complete view across all your devices:
- **Overview** — your current plan and account status at a glance.
- **Payments** — your billing and subscription history.
- **Devices** — every device linked to your account.
- **History** — a synced record of every optimization run, across all your devices.
- **Schedules** — all your active schedules and reminders, and what's coming up next.

Any changes made in the app (like your optimization history or schedules) sync to this dashboard automatically whenever you're online in Update Mode.

## 10. Free vs. Pro & Upgrading

| | Free | Pro |
|---|:---:|:---:|
| .vhd / .vhdx optimization | ✓ | ✓ |
| WSL & Docker disk detection | ✓ | ✓ |
| Two-factor account security | ✓ | ✓ |
| Optimization history | ✓ | ✓ |
| Auto-updates | ✓ | ✓ |
| .vmdk / .vdi / .qcow2 optimization | – | ✓ |
| 7-day signed offline access token | – | ✓ |
| Priority support | – | ✓ |

To upgrade, go to **Settings → Upgrade to Pro** in the app, or visit [ozonemaster.in/pricing](https://ozonemaster.in/pricing) directly. Payment is handled securely through the website; once complete, your account is upgraded immediately and the app will recognize your Pro status the next time it checks in during Update Mode.

Pro plans include a **7-day offline access token**, so Pro features keep working for up to a week even if your device doesn't go online — no need to switch to Update Mode every single day.

## 11. Keeping OzoneMaster Updated

OzoneMaster checks for updates whenever you switch to Update Mode, either manually (**Profile → Check for updates**) or automatically at startup. If a new version is available, it downloads and installs it without touching your account data, optimization history, schedules, or settings — everything you've configured stays exactly as it was.

## 12. Support

- Website: [ozonemaster.in](https://ozonemaster.in)
- Contact: [ozonemaster.in/contact](https://ozonemaster.in/contact)
- Releases & downloads: [github.com/pratham1kruk/OzoneMaster_Public_Release](https://github.com/pratham1kruk/OzoneMaster_Public_Release)

Pro subscribers get priority support — reach out from the [Contact page](https://ozonemaster.in/contact) or your [dashboard](https://ozonemaster.in/dashboard) for the fastest response.