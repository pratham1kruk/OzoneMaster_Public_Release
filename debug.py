# save as debug.py in your project root and run: python debug.py
import sys, traceback

try:
    print("1. importing PySide6...")
    from PySide6.QtWidgets import QApplication
    print("2. creating QApplication...")
    app = QApplication(sys.argv)
    print("3. importing version...")
    from src.version import APP_VERSION
    print(f"   version: {APP_VERSION}")
    print("4. importing theme...")
    from src.ui.theme import apply_theme
    print("5. importing dialogs...")
    from src.ui.dialogs import load_settings, save_settings
    print("6. importing pro_auth...")
    from src.security.pro_auth import get_cached_tier
    print("7. importing runtime_config...")
    from src.security.runtime_config import verify_endpoint
    print("8. importing updater...")
    from src.update.updater import UpdateWorker
    print("9. importing update_dialog...")
    from src.update.update_dialog import run_pro_check, run_update_check
    print("10. importing MainWindow...")
    from src.ui.main_window import MainWindow
    print("ALL IMPORTS OK — crash is at runtime, not import time")
except Exception as e:
    print(f"\nCRASH AT STEP ABOVE:")
    traceback.print_exc()

input("press enter to exit")