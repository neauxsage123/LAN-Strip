# -*- coding: utf-8 -*-
from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import List, Dict, Optional

DEFAULT_SECRET = "change-me-please"  # set your own shared secret for HMAC

@dataclass
class Peer:
    id: str
    name: str
    host: str
    port: int
    last_seen_ts: float = 0.0
    default_target: Optional[str] = None
    auto_accept: bool = True

@dataclass
class NetworkConfig:
    listen_port: int = 55355
    secret: str = DEFAULT_SECRET  # HMAC secret for simple auth
    discovery_port: int = 55222
    discovery_interval_sec: float = 2.0

@dataclass
class UIConfig:
    theme: str = "dark"
    start_in_strip: bool = True
    strip_monitor_index: int = 0
    strip_edge: str = "right"  # left/right/top/bottom
    strip_thickness_px: int = 44
    strip_length_ratio: float = 0.9  # portion of the edge length
    strip_inset_px: int = 1  # inward nudge to avoid bleed
    window_geometry: Optional[Dict] = None

@dataclass
class TransferPolicy:
    chunk_size: int = 4 * 1024 * 1024  # 4MB
    parallel_files: int = 2
    conflict_policy: str = "rename"  # rename/overwrite/skip
    toast_on_complete: bool = True
    open_folder_on_receive: bool = False

@dataclass
class AppConfig:
    network: NetworkConfig = field(default_factory=NetworkConfig)
    ui: UIConfig = field(default_factory=UIConfig)
    transfer: TransferPolicy = field(default_factory=TransferPolicy)
    peers: List[Peer] = field(default_factory=list)
    receive_root: str = str(Path.home() / "Downloads" / "LanStrip")
    history_path: str = ""

class ConfigStore:
    def __init__(self, path: Path):
        self.path = Path(path)

    def load(self) -> AppConfig:
        if not self.path.exists():
            cfg = AppConfig()
            cfg.history_path = str(self.path.parent / "history.jsonl")
            self.save(cfg)
            return cfg
        data = json.loads(self.path.read_text(encoding="utf-8"))
        cfg = AppConfig(
            network=NetworkConfig(**data.get("network", {})),
            ui=UIConfig(**data.get("ui", {})),
            transfer=TransferPolicy(**data.get("transfer", {})),
            peers=[Peer(**p) for p in data.get("peers", [])],
            receive_root=data.get("receive_root") or str(Path.home() / "Downloads" / "LanStrip"),
            history_path=data.get("history_path") or str(self.path.parent / "history.jsonl"),
        )
        return cfg

    def save(self, cfg: AppConfig):
        data = asdict(cfg)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, indent=2), encoding="utf-8")

def ensure_app_folders(app_name: str) -> Path:
    base = Path.home() / "AppData" / "Roaming" / app_name
    base.mkdir(parents=True, exist_ok=True)
    (base / "incomplete").mkdir(exist_ok=True)
    (base / "logs").mkdir(exist_ok=True)
    (base / "tmp").mkdir(exist_ok=True)
    return base
