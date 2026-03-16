# OzoneMaster — Optimization Zone Master v1.0

Cross-platform virtual disk optimizer for Windows and Linux.

## Project structure

```
OzoneMaster/
├── main.py                  # Entry point — admin/sudo check, app launch
├── requirements.txt
├── src/
│   ├── ui/
│   │   ├── main_window.py   # QMainWindow — toolbar, menu, layout
│   │   ├── browser_panel.py # QTreeWidget file browser
│   │   ├── queue_panel.py   # QTableWidget optimization queue
│   │   ├── dialogs.py       # Mode, MFA, Settings, Optimize dialogs
│   │   └── theme.py         # QSS stylesheet loader
│   ├── core/
│   │   ├── scanner.py       # Disk detection and reclaimable space
│   │   ├── optimizer.py     # diskpart/compact/qemu-img dispatch
│   │   ├── env_detector.py  # WSL, Docker, VMware, Hyper-V detection
│   │   └── logger.py        # Session log
│   ├── security/
│   │   ├── mfa.py           # TOTP MFA, username/password store
│   │   ├── admin.py         # Windows admin / Linux sudo elevation
│   │   └── network.py       # Internet toggle + connectivity check
│   └── utils/
│       ├── platform.py      # OS detection helpers
│       └── validator.py     # File extension whitelist
├── assets/
│   ├── icons/
│   └── themes/
│       └── ozone.qss        # App-wide QSS theme
├── installer/               # NSIS (Windows) / shell (Linux) installer
└── tests/
```

## Supported formats

| Format | Free | Pro |
|--------|------|-----|
| .vhd   | ✓    | ✓   |
| .vhdx  | ✓    | ✓   |
| WSL    | ✓    | ✓   |
| Docker | ✓    | ✓   |
| .vmdk  |      | ✓   |
| .vdi   |      | ✓   |
| .qcow2 |      | ✓   |

## Requirements

- Python 3.11+
- PySide6
- psutil
- cryptography (MFA layer)
- pyotp (TOTP)
