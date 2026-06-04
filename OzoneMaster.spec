# OzoneMaster.spec
# ─────────────────────────────────────────────────────────────────────
# PyInstaller spec file.
#
# Build:
#   pyinstaller OzoneMaster.spec
#
# Output:
#   dist\OzoneMaster\   ← fed to NSIS installer script (Windows)
#   dist/OzoneMaster/   ← fed to tar.gz / .deb (Linux)
#
# Icon fixes (2026-05-30):
#   - ozonemaster_icon.svg bundled at bundle root so main._resolve_icon()
#     finds it via sys._MEIPASS on both Windows and Linux.
#   - assets/icons/ozonemaster.ico bundled as Windows ICO fallback.
#   - assets/icons/ozonemaster.png bundled as Linux PNG fallback.
#   Both paths are tried in order by _resolve_icon() in main.py.
# ─────────────────────────────────────────────────────────────────────

from pathlib import Path

ROOT         = Path(SPECPATH)
block_cipher = None

# ── Collect data files ──────────────────────────────────────────────
_datas = [
    # Theme, assets directory (includes icons/ subfolder)
    (str(ROOT / "assets"),              "assets"),
    # Python source (imported at runtime via src.* imports)
    (str(ROOT / "src"),                 "src"),
    # SVG icon bundled at bundle root — found by _resolve_icon() via _MEIPASS
    (str(ROOT / "ozonemaster_icon.svg"), "."),
]

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=_datas,
    hiddenimports=[
        "PySide6.QtSvg",           # Required to render SVG icons on Windows
        "PySide6.QtSvgWidgets",
        "PySide6.QtPrintSupport",
        "PySide6.QtXml",
        "cryptography",
        "cryptography.hazmat.primitives",
        "cryptography.hazmat.backends",
        "pyotp",
        "qrcode",
        "qrcode.image.svg",
        "psutil",
        "PIL",
        "PIL.Image",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "matplotlib",
        "numpy",
        "scipy",
        "pandas",
    ],
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="OzoneMaster",
    debug=False,
    strip=False,
    upx=True,
    console=False,          # No console window ever (--windowed equivalent)
    uac_admin=True,         # UAC elevation prompt on Windows
    # ICO used for the .exe file icon in Explorer and taskbar
    icon=str(ROOT / "assets" / "icons" / "ozonemaster.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="OzoneMaster",
)
