# -*- coding: utf-8 -*-
from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal, QPoint
from PySide6.QtGui import QAction, QIcon, QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QListWidget, QListWidgetItem,
    QFileDialog, QMainWindow, QSystemTrayIcon, QMenu, QDialog, QComboBox, QSpinBox, QCheckBox,
    QLineEdit, QMessageBox, QApplication
)

from config import ConfigStore, Peer
from transfer import TransferCore
from notify import Notifier
from utils import edge_rect, clamp_inside_monitor

DARK_QSS = """* { color: #EDEDED; font-family: Segoe UI, Inter, Arial; }
QWidget { background: #151515; }
QFrame#Strip { background: #1b1b1b; border: 1px solid #2a2a2a; border-radius: 10px; }
QPushButton { background: #2a2a2a; border: 1px solid #3a3a3a; border-radius: 8px; padding: 6px 10px; }
QPushButton:hover { background: #333333; }
QPushButton:pressed { background: #3b3b3b; }
QListWidget { background: #111111; border: 1px solid #2a2a2a; border-radius: 8px; }
QLineEdit, QComboBox, QSpinBox { background: #111111; border: 1px solid #2a2a2a; border-radius: 6px; padding: 4px; }
QMenu { background: #1a1a1a; border: 1px solid #2a2a2a; }
"""

class StripWindow(QWidget):
    filesQueued = Signal()

    def __init__(self, core: TransferCore, cfg_store: ConfigStore, notifier: Notifier):
        super().__init__(None, Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint)
        self.setObjectName("Strip")
        self.core = core
        self.cfg_store = cfg_store
        self.notifier = notifier

        self.setAcceptDrops(True)
        self.setStyleSheet(DARK_QSS)
        self.setWindowTitle("LanStrip")
        self.setAttribute(Qt.WA_TranslucentBackground, False)

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        self.handle = QLabel("⠿")
        self.handle.setToolTip("Drag to move along the edge")
        self.handle.setFixedHeight(16)
        root.addWidget(self.handle)

        self.send_label = QLabel("Send")
        self.send_list = QListWidget()
        self.send_list.setToolTip("Drop files/folders here to queue for sending")
        root.addWidget(self.send_label)
        root.addWidget(self.send_list, 1)

        h = QHBoxLayout()
        self.peer_combo = QComboBox()
        self.refresh_peer_combo()
        self.btn_send = QPushButton("Send")
        self.btn_send.clicked.connect(self._send_clicked)
        h.addWidget(self.peer_combo, 1)
        h.addWidget(self.btn_send)
        root.addLayout(h)

        self.recv_label = QLabel("Receiving")
        self.recv_list = QListWidget()
        root.addWidget(self.recv_label)
        root.addWidget(self.recv_list, 1)

        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._context_menu)

        self._dragging_handle = False
        self._drag_start_pos = QPoint()
        self._apply_position_from_config()

        self.peer_timer = QTimer(self)
        self.peer_timer.setInterval(2000)
        self.peer_timer.timeout.connect(self.refresh_peer_combo)
        self.peer_timer.start()

        self.setFocusPolicy(Qt.StrongFocus)

    def refresh_peer_combo(self):
        peers = self.core.peers()
        cur = self.peer_combo.currentText() if self.peer_combo.count() else ""
        self.peer_combo.blockSignals(True)
        self.peer_combo.clear()
        for p in peers:
            label = f"{p.name} ({p.host}:{p.port})"
            self.peer_combo.addItem(label, p)
        self.peer_combo.blockSignals(False)
        if cur:
            idx = self.peer_combo.findText(cur)
            if idx >= 0:
                self.peer_combo.setCurrentIndex(idx)

    def dragEnterEvent(self, e: QDragEnterEvent):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e: QDropEvent):
        urls = e.mimeData().urls()
        for u in urls:
            p = Path(u.toLocalFile())
            if p.exists():
                self.send_list.addItem(str(p))
        e.acceptProposedAction()

    def mousePressEvent(self, ev):
        if self.handle.geometry().contains(ev.pos()):
            self._dragging_handle = True
            self._drag_start_pos = ev.globalPosition().toPoint()
        else:
            super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        if self._dragging_handle:
            delta = ev.globalPosition().toPoint() - self._drag_start_pos
            self._drag_start_pos = ev.globalPosition().toPoint()
            g = self.geometry()
            cfg = self.cfg_store.load()
            edge = cfg.ui.strip_edge
            if edge in ("left", "right"):
                g.moveTop(g.top() + delta.y())
            else:
                g.moveLeft(g.left() + delta.x())
            g = clamp_inside_monitor(g, cfg.ui.strip_monitor_index, edge, cfg.ui.strip_inset_px)
            self.setGeometry(g)
        else:
            super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev):
        if self._dragging_handle:
            self._dragging_handle = False
        else:
            super().mouseReleaseEvent(ev)

    def _send_clicked(self):
        idx = self.peer_combo.currentIndex()
        if idx < 0:
            QMessageBox.warning(self, "No peer", "No destination peer is selected.")
            return
        peer: Peer = self.peer_combo.currentData()
        files = []
        for i in range(self.send_list.count()):
            files.append(Path(self.send_list.item(i).text()))
        if not files:
            QMessageBox.information(self, "No files", "Drop files first.")
            return
        self.core.add_upload(peer=peer, files=files, target_subfolder=None)
        self.send_list.clear()
        QMessageBox.information(self, "Sending", f"Sending {len(files)} file(s) to {peer.name}...")

    def _context_menu(self, pos):
        m = QMenu(self)
        act_full = QAction("Open Full Window", self, triggered=self._open_full)
        act_settings = QAction("Settings…", self, triggered=self._open_settings)
        act_quit = QAction("Quit", self, triggered=self._quit)
        m.addAction(act_full)
        m.addAction(act_settings)
        m.addSeparator()
        m.addAction(act_quit)
        m.exec(self.mapToGlobal(pos))

    def _open_full(self):
        for w in QApplication.topLevelWidgets():
            if isinstance(w, MainWindow):
                w.showNormal()
                w.raise_()
                w.activateWindow()
                return

    def _open_settings(self):
        for w in QApplication.topLevelWidgets():
            if isinstance(w, MainWindow):
                w.open_settings()
                return

    def _quit(self):
        QApplication.instance().quit()

    def _apply_position_from_config(self):
        cfg = self.cfg_store.load()
        r = edge_rect(cfg.ui.strip_monitor_index, cfg.ui.strip_edge, cfg.ui.strip_thickness_px,
                      cfg.ui.strip_length_ratio, inset_px=cfg.ui.strip_inset_px)
        self.setGeometry(r)

    def show_strip(self):
        self._apply_position_from_config()
        self.show()

class SettingsDialog(QDialog):
    def __init__(self, cfg_store: ConfigStore, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setStyleSheet(DARK_QSS)
        self.cfg_store = cfg_store
        cfg = cfg_store.load()

        v = QVBoxLayout(self)

        v.addWidget(QLabel("Strip Placement"))
        row = QHBoxLayout()
        self.cmb_monitor = QComboBox()
        from PySide6.QtGui import QGuiApplication as _QGA
        for i, s in enumerate(_QGA.screens()):
            self.cmb_monitor.addItem(f"Monitor {i} ({s.size().width()}x{s.size().height()})", i)
        self.cmb_monitor.setCurrentIndex(cfg.ui.strip_monitor_index)
        self.cmb_edge = QComboBox()
        for e in ("left", "right", "top", "bottom"):
            self.cmb_edge.addItem(e)
        self.cmb_edge.setCurrentText(cfg.ui.strip_edge)
        self.sp_thick = QSpinBox(); self.sp_thick.setRange(20, 200); self.sp_thick.setValue(cfg.ui.strip_thickness_px)
        self.sp_inset = QSpinBox(); self.sp_inset.setRange(0, 10); self.sp_inset.setValue(cfg.ui.strip_inset_px)
        row.addWidget(QLabel("Monitor")); row.addWidget(self.cmb_monitor)
        row.addWidget(QLabel("Edge")); row.addWidget(self.cmb_edge)
        row.addWidget(QLabel("Thickness")); row.addWidget(self.sp_thick)
        row.addWidget(QLabel("Inset")); row.addWidget(self.sp_inset)
        v.addLayout(row)

        v.addWidget(QLabel("Network"))
        row2 = QHBoxLayout()
        self.sp_listen = QSpinBox(); self.sp_listen.setRange(1024, 65535); self.sp_listen.setValue(cfg.network.listen_port)
        self.ed_secret = QLineEdit(cfg.network.secret)
        self.ed_recv = QLineEdit(cfg.receive_root)
        row2.addWidget(QLabel("Listen Port")); row2.addWidget(self.sp_listen)
        row2.addWidget(QLabel("Shared Secret")); row2.addWidget(self.ed_secret)
        row2.addWidget(QLabel("Receive Folder")); row2.addWidget(self.ed_recv)
        v.addLayout(row2)

        v.addWidget(QLabel("Behavior"))
        row3 = QHBoxLayout()
        self.cb_start_strip = QCheckBox("Start in Strip"); self.cb_start_strip.setChecked(cfg.ui.start_in_strip)
        row3.addWidget(self.cb_start_strip)
        v.addLayout(row3)

        b = QHBoxLayout()
        btn_save = QPushButton("Save"); btn_save.clicked.connect(self._save)
        btn_close = QPushButton("Close"); btn_close.clicked.connect(self.reject)
        b.addStretch(1)
        b.addWidget(btn_save); b.addWidget(btn_close)
        v.addLayout(b)

    def _save(self):
        cfg = self.cfg_store.load()
        cfg.ui.strip_monitor_index = self.cmb_monitor.currentData()
        cfg.ui.strip_edge = self.cmb_edge.currentText()
        cfg.ui.strip_thickness_px = self.sp_thick.value()
        cfg.ui.strip_inset_px = self.sp_inset.value()
        cfg.network.listen_port = self.sp_listen.value()
        cfg.network.secret = self.ed_secret.text().strip() or cfg.network.secret
        cfg.receive_root = self.ed_recv.text().strip() or cfg.receive_root
        cfg.ui.start_in_strip = self.cb_start_strip.isChecked()
        self.cfg_store.save(cfg)
        QMessageBox.information(self, "Saved", "Settings saved. Restart may be required for port changes.")
        self.accept()

class MainWindow(QMainWindow):
    def __init__(self, core: TransferCore, cfg_store: ConfigStore, notifier: Notifier):
        super().__init__()
        self.core = core
        self.cfg_store = cfg_store
        self.notifier = notifier
        self.setWindowTitle("LanStrip")
        self.setStyleSheet(DARK_QSS)
        self.resize(1000, 700)

        bar = self.menuBar()
        m_file = bar.addMenu("&File")
        act_open_recv = QAction("Open Receive Folder", self, triggered=self._open_recv)
        act_settings = QAction("Settings…", self, triggered=self.open_settings)
        act_quit = QAction("Quit", self, triggered=self.close)
        m_file.addAction(act_open_recv)
        m_file.addSeparator()
        m_file.addAction(act_settings)
        m_file.addSeparator()
        m_file.addAction(act_quit)

        central = QWidget(); self.setCentralWidget(central)
        v = QVBoxLayout(central)
        v.addWidget(QLabel("Peers"))
        self.list_peers = QListWidget(); v.addWidget(self.list_peers, 1)

        ph = QHBoxLayout()
        self.ed_host = QLineEdit(); self.ed_host.setPlaceholderText("host or IP")
        self.sp_port = QSpinBox(); self.sp_port.setRange(1024, 65535); self.sp_port.setValue(self.cfg_store.load().network.listen_port)
        self.ed_name = QLineEdit(); self.ed_name.setPlaceholderText("friendly name")
        btn_add = QPushButton("Add Peer"); btn_add.clicked.connect(self._add_peer)
        btn_del = QPushButton("Remove Selected"); btn_del.clicked.connect(self._del_peer)
        ph.addWidget(self.ed_host); ph.addWidget(self.sp_port); ph.addWidget(self.ed_name); ph.addWidget(btn_add); ph.addWidget(btn_del)
        v.addLayout(ph)

        self.refresh_peers_ui()
        self.statusBar().showMessage("Ready")

    def refresh_peers_ui(self):
        self.list_peers.clear()
        for p in self.core.peers():
            it = QListWidgetItem(f"{p.name} ({p.host}:{p.port})  — last seen {int(time.time()-p.last_seen_ts)}s ago")
            it.setData(Qt.UserRole, p)
            self.list_peers.addItem(it)

    def _open_recv(self):
        from subprocess import Popen
        target = Path(self.cfg_store.load().receive_root)
        target.mkdir(parents=True, exist_ok=True)
        try:
            Popen(["explorer", str(target)])
        except Exception:
            pass

    def open_settings(self):
        dlg = SettingsDialog(self.cfg_store, self)
        if dlg.exec():
            for w in QApplication.topLevelWidgets():
                if isinstance(w, StripWindow):
                    w._apply_position_from_config()

    def _add_peer(self):
        host = self.ed_host.text().strip()
        if not host:
            QMessageBox.warning(self, "Host missing", "Enter a host/IP.")
            return
        port = self.sp_port.value()
        name = self.ed_name.text().strip() or host
        cfg = self.cfg_store.load()
        pid = f"{name}@{host}:{port}"
        cfg.peers.append(Peer(id=pid, name=name, host=host, port=port, last_seen_ts=time.time()))
        self.cfg_store.save(cfg)
        self.refresh_peers_ui()
        self.ed_host.clear()
        self.ed_name.clear()

    def _del_peer(self):
        idx = self.list_peers.currentRow()
        if idx < 0:
            return
        cfg = self.cfg_store.load()
        del cfg.peers[idx]
        self.cfg_store.save(cfg)
        self.refresh_peers_ui()

class SystemTray(QSystemTrayIcon):
    def __init__(self, core: TransferCore, main_win: MainWindow, strip: StripWindow, notifier: Notifier):
        super().__init__()
        self.core = core
        self.main_win = main_win
        self.strip = strip
        self.notifier = notifier

        self.setIcon(QIcon.fromTheme("folder"))
        self.setVisible(True)

        m = QMenu()
        act_toggle_strip = QAction("Toggle Strip", self, triggered=self.toggle_strip)
        act_show = QAction("Show Window", self, triggered=self._show_main)
        act_recv = QAction("Open Receive Folder", self, triggered=self._open_recv)
        act_quit = QAction("Quit", self, triggered=self._quit)
        m.addAction(act_toggle_strip)
        m.addAction(act_show)
        m.addAction(act_recv)
        m.addSeparator()
        m.addAction(act_quit)
        self.setContextMenu(m)

    def toggle_strip(self):
        if self.strip.isVisible():
            self.strip.hide()
        else:
            self.strip.show_strip()

    def _show_main(self):
        self.main_win.showNormal()
        self.main_win.raise_()
        self.main_win.activateWindow()

    def _open_recv(self):
        self.main_win._open_recv()

    def _quit(self):
        QApplication.instance().quit()
