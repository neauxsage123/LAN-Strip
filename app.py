#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import Qt, QCoreApplication
from PySide6.QtWidgets import QApplication

from config import ConfigStore, ensure_app_folders
from transfer import TransferCore, start_api_server_in_thread
from ui import MainWindow, StripWindow, SystemTray
from notify import Notifier

APP_NAME = "LanStrip"
ORG_NAME = "OmniInnovationsLLC"

def main():
    # High DPI & Windows app metadata
    QCoreApplication.setOrganizationName(ORG_NAME)
    QCoreApplication.setApplicationName(APP_NAME)
    # Qt6: High DPI defaults are enabled by default; attributes deprecated

    app = QApplication(sys.argv)

    # Ensure folders & config
    base_dir = ensure_app_folders(APP_NAME)
    cfg_store = ConfigStore(base_dir / "config.json")
    cfg = cfg_store.load()

    # Notifier (WinRT if present; tray fallback wired later)
    notifier = Notifier(app_name=APP_NAME)

    # Start FastAPI server in a background thread (receiver)
    listen_port = cfg.network.listen_port or 55355
    cfg.network.listen_port = listen_port
    cfg_store.save(cfg)
    api_thread, api_ready_event = start_api_server_in_thread(
        host="0.0.0.0", port=listen_port, base_dir=base_dir, cfg_store=cfg_store, notifier=notifier
    )
    api_ready_event.wait(timeout=5)

    # Core transfer engine (client + discovery + queues)
    core = TransferCore(base_dir=base_dir, cfg_store=cfg_store, notifier=notifier)

    # UI: main window + strip + tray
    main_win = MainWindow(core=core, cfg_store=cfg_store, notifier=notifier)
    strip = StripWindow(core=core, cfg_store=cfg_store, notifier=notifier)
    tray = SystemTray(core=core, main_win=main_win, strip=strip, notifier=notifier)
    notifier.set_tray(tray)  # enable tray fallback for notifications

    # Show whichever mode the user prefers on startup
    if cfg.ui.start_in_strip:
        strip.show_strip()
    else:
        main_win.show()

    # Optional: autostart discovery once UI is up
    core.discovery.start()

    # Clean exit
    def on_about_to_quit():
        core.shutdown()
        time.sleep(0.2)

    app.aboutToQuit.connect(on_about_to_quit)

    sys.exit(app.exec())

if __name__ == "__main__":
    main()
