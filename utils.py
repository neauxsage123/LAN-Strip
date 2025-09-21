# -*- coding: utf-8 -*-
from __future__ import annotations
import hashlib
import hmac
import socket
from pathlib import Path

from PySide6.QtGui import QGuiApplication
from PySide6.QtCore import QRect

def get_hostname() -> str:
    try:
        return socket.gethostname()
    except Exception:
        return "UnknownHost"

def hmac_sign(secret: str, payload: bytes) -> str:
    return hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()

def sha256_file(path: Path, block_size=1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(block_size)
            if not b:
                break
            h.update(b)
    return h.hexdigest()

def edge_rect(monitor_index: int, edge: str, thickness_px: int, length_ratio: float, inset_px: int = 1) -> QRect:
    screens = QGuiApplication.screens()
    if not screens:
        return QRect(100, 100, 300, 40)
    if monitor_index < 0 or monitor_index >= len(screens):
        monitor_index = 0
    s = screens[monitor_index]
    avail = s.availableGeometry()

    x, y, w, h = avail.x(), avail.y(), avail.width(), avail.height()
    length_ratio = max(0.3, min(1.0, length_ratio))
    if edge in ("left", "right"):
        length = int(h * length_ratio)
        off = int((h - length) / 2)
        if edge == "left":
            return QRect(x + inset_px, y + off + inset_px, thickness_px, length - inset_px * 2)
        else:
            return QRect(x + w - thickness_px - inset_px, y + off + inset_px, thickness_px, length - inset_px * 2)
    else:
        length = int(w * length_ratio)
        off = int((w - length) / 2)
        if edge == "top":
            return QRect(x + off + inset_px, y + inset_px, length - inset_px * 2, thickness_px)
        else:
            return QRect(x + off + inset_px, y + h - thickness_px - inset_px, length - inset_px * 2, thickness_px)

def clamp_inside_monitor(rect: QRect, monitor_index: int, edge: str, inset_px: int) -> QRect:
    screens = QGuiApplication.screens()
    if not screens:
        return rect
    if monitor_index < 0 or monitor_index >= len(screens):
        monitor_index = 0
    s = screens[monitor_index]
    avail = s.availableGeometry()
    r = QRect(rect)
    if r.left() < avail.left() + inset_px:
        r.moveLeft(avail.left() + inset_px)
    if r.right() > avail.right() - inset_px:
        r.moveRight(avail.right() - inset_px)
    if r.top() < avail.top() + inset_px:
        r.moveTop(avail.top() + inset_px)
    if r.bottom() > avail.bottom() - inset_px:
        r.moveBottom(avail.bottom() - inset_px)

    if edge in ("left", "right"):
        r.setWidth(rect.width())
    else:
        r.setHeight(rect.height())
    return r

def safe_join(base: Path, name: str) -> Path:
    illegal = '<>:"/\\|?*'
    clean = "".join(c if c not in illegal else "_" for c in name)
    return base / clean
