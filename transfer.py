# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import threading
import time
import socket
from pathlib import Path
from typing import Dict, List, Optional
from queue import Queue, Empty

import requests
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
import uvicorn

from config import ConfigStore, Peer
from utils import hmac_sign, sha256_file, safe_join, get_hostname

DISCOVERY_MAGIC = "LANSTRIP_V1"

class DiscoveryThread(threading.Thread):
    def __init__(self, cfg_store: ConfigStore, listen_port: int):
        super().__init__(daemon=True)
        self.cfg_store = cfg_store
        self.port = self.cfg_store.load().network.discovery_port
        self.listen_port = listen_port
        self.stop_flag = threading.Event()

    def run(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(1.0)
        last = 0.0
        while not self.stop_flag.is_set():
            now = time.time()
            if now - last > self.cfg_store.load().network.discovery_interval_sec:
                last = now
                payload = json.dumps({
                    "magic": DISCOVERY_MAGIC,
                    "host": get_hostname(),
                    "port": self.listen_port,
                    "ts": now,
                }).encode("utf-8")
                try:
                    sock.sendto(payload, ("255.255.255.255", self.port))
                except Exception:
                    pass

            try:
                data, addr = sock.recvfrom(2048)
                info = json.loads(data.decode("utf-8"))
                if info.get("magic") != DISCOVERY_MAGIC:
                    continue
                host_ip = addr[0]
                host_name = info.get("host", host_ip)
                host_port = int(info.get("port", 0))
                if host_port <= 0:
                    continue
                cfg = self.cfg_store.load()
                found = None
                for p in cfg.peers:
                    if p.host == host_ip and p.port == host_port:
                        found = p
                        break
                if not found:
                    pid = f"{host_name}@{host_ip}:{host_port}"
                    cfg.peers.append(Peer(id=pid, name=host_name, host=host_ip, port=host_port, last_seen_ts=time.time()))
                else:
                    found.last_seen_ts = time.time()
                    if not found.name:
                        found.name = host_name
                self.cfg_store.save(cfg)
            except socket.timeout:
                pass
            except Exception:
                pass

    def stop(self):
        self.stop_flag.set()

class UploadTask:
    def __init__(self, peer: Peer, files: List[Path], target_subfolder: Optional[str] = None):
        self.peer = peer
        self.files = files
        self.target_subfolder = target_subfolder
        self.created_ts = time.time()
        self.state = "queued"
        self.progress: Dict[str, float] = {str(p): 0.0 for p in files}
        self.result: Dict[str, str] = {}

class TransferCore:
    def __init__(self, base_dir: Path, cfg_store: ConfigStore, notifier):
        self.base_dir = Path(base_dir)
        self.cfg_store = cfg_store
        self.notifier = notifier

        self.outgoing_q: "Queue[UploadTask]" = Queue()
        self.history_path = Path(self.cfg_store.load().history_path)
        self.history_path.parent.mkdir(parents=True, exist_ok=True)

        listen_port = self.cfg_store.load().network.listen_port
        self.discovery = DiscoveryThread(cfg_store=self.cfg_store, listen_port=listen_port)

        self._stop = threading.Event()
        self.worker = threading.Thread(target=self._uploader_loop, daemon=True)
        self.worker.start()

    def shutdown(self):
        self.discovery.stop()
        self._stop.set()

    def add_upload(self, peer: Peer, files: List[Path], target_subfolder: Optional[str]):
        task = UploadTask(peer, files, target_subfolder)
        self.outgoing_q.put(task)
        return task

    def peers(self) -> List[Peer]:
        return self.cfg_store.load().peers

    def _uploader_loop(self):
        while not self._stop.is_set():
            try:
                task: UploadTask = self.outgoing_q.get(timeout=0.2)
            except Empty:
                continue
            task.state = "running"
            cfg = self.cfg_store.load()
            secret = cfg.network.secret
            for f in task.files:
                try:
                    init_url = f"http://{task.peer.host}:{task.peer.port}/upload/init"
                    meta = {
                        "filename": f.name,
                        "total_size": f.stat().st_size,
                        "subfolder": task.target_subfolder or "",
                        "sha256": sha256_file(f),
                    }
                    body = json.dumps(meta, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
                    sig = hmac_sign(secret, body)
                    r = requests.post(init_url, data=body, headers={"Content-Type":"application/json","X-Auth": sig}, timeout=30)
                    r.raise_for_status()
                    transfer_id = r.json()["transfer_id"]

                    chunk_size = cfg.transfer.chunk_size
                    offset = 0
                    with open(f, "rb") as fp:
                        while True:
                            b = fp.read(chunk_size)
                            if not b:
                                break
                            chunk_sig = hmac_sign(secret, f"{transfer_id}:{offset}:{len(b)}".encode("utf-8"))
                            up = requests.post(
                                f"http://{task.peer.host}:{task.peer.port}/upload/chunk",
                                params={"transfer_id": transfer_id, "offset": offset},
                                data=b,
                                headers={"Content-Type": "application/octet-stream", "X-Auth": chunk_sig},
                                timeout=120,
                            )
                            up.raise_for_status()
                            offset += len(b)
                            task.progress[str(f)] = min(1.0, offset / meta["total_size"])

                    fin_sig = hmac_sign(secret, transfer_id.encode("utf-8"))
                    fin = requests.post(
                        f"http://{task.peer.host}:{task.peer.port}/upload/finish",
                        params={"transfer_id": transfer_id},
                        headers={"X-Auth": fin_sig},
                        timeout=30,
                    )
                    fin.raise_for_status()
                    task.result[str(f)] = "ok"
                except Exception as e:
                    task.result[str(f)] = f"error: {e}"
            task.state = "done"
            self._append_history(task)
            ok_count = sum(1 for v in task.result.values() if v == "ok")
            err_count = sum(1 for v in task.result.values() if v != "ok")
            self.notifier.notify("LanStrip: Sent", f"To {task.peer.name}: {ok_count} ok, {err_count} failed.")

    def _append_history(self, task: UploadTask):
        rec = {
            "ts": time.time(),
            "peer": task.peer.__dict__,
            "files": [str(p) for p in task.files],
            "results": task.result,
        }
        with open(self.history_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")


def build_api(base_dir: Path, cfg_store: ConfigStore, notifier) -> FastAPI:
    app = FastAPI()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"]
    )

    transfers: Dict[str, Dict] = {}

    @app.get("/hello")
    async def hello():
        cfg = cfg_store.load()
        return {"name": get_hostname(), "port": cfg.network.listen_port}

    @app.post("/upload/init")
    async def upload_init(request: Request):
        cfg = cfg_store.load()
        secret = cfg.network.secret
        body = await request.body()
        auth_hdr = request.headers.get("X-Auth", "")
        expected = hmac_sign(secret, body)
        if not auth_hdr or auth_hdr != expected:
            raise HTTPException(status_code=401, detail="bad auth")
        payload = json.loads(body.decode("utf-8"))
        filename = payload["filename"]
        total_size = int(payload["total_size"])
        subfolder = payload.get("subfolder") or ""
        sha256 = payload.get("sha256")
        transfer_id = f"t_{int(time.time()*1000)}"

        receive_root = Path(cfg.receive_root)
        target_dir = receive_root if not subfolder else safe_join(receive_root, subfolder)
        target_dir.mkdir(parents=True, exist_ok=True)
        temp_dir = Path(base_dir) / "incomplete"
        temp_dir.mkdir(exist_ok=True)

        state = {
            "filename": filename,
            "total": total_size,
            "received": 0,
            "sha256": sha256,
            "target_dir": str(target_dir),
            "temp_path": str(temp_dir / f"{transfer_id}.part"),
        }
        transfers[transfer_id] = state
        open(state["temp_path"], "wb").close()
        return {"transfer_id": transfer_id}

    @app.post("/upload/chunk")
    async def upload_chunk(request: Request, transfer_id: str, offset: int):
        cfg = cfg_store.load()
        secret = cfg.network.secret
        body = await request.body()
        auth_hdr = request.headers.get("X-Auth", "")
        expected = hmac_sign(secret, f"{transfer_id}:{offset}:{len(body)}".encode("utf-8"))
        if not auth_hdr or auth_hdr != expected:
            raise HTTPException(status_code=401, detail="bad auth")
        state = transfers.get(transfer_id)
        if not state:
            raise HTTPException(status_code=404, detail="unknown transfer_id")
        temp_path = Path(state["temp_path"])
        have = temp_path.stat().st_size if temp_path.exists() else 0
        if offset != have:
            raise HTTPException(status_code=409, detail=f"offset mismatch; server has {have}")
        with open(temp_path, "ab") as f:
            f.write(body)
        state["received"] = temp_path.stat().st_size
        return {"received": state["received"], "total": state["total"]}

    @app.post("/upload/finish")
    async def upload_finish(request: Request, transfer_id: str):
        cfg = cfg_store.load()
        secret = cfg.network.secret
        auth_hdr = request.headers.get("X-Auth", "")
        expected = hmac_sign(secret, transfer_id.encode("utf-8"))
        if not auth_hdr or auth_hdr != expected:
            raise HTTPException(status_code=401, detail="bad auth")
        state = transfers.get(transfer_id)
        if not state:
            raise HTTPException(status_code=404, detail="unknown transfer_id")
        temp_path = Path(state["temp_path"])
        if temp_path.stat().st_size != state["total"]:
            raise HTTPException(status_code=400, detail="size mismatch")
        target_dir = Path(state["target_dir"])
        final_path = safe_join(target_dir, state["filename"])
        if final_path.exists():
            policy = cfg.transfer.conflict_policy
            if policy == "overwrite":
                pass
            elif policy == "skip":
                temp_path.unlink(missing_ok=True)
                return {"status": "skipped", "path": str(final_path)}
            else:
                stem = final_path.stem
                suffix = final_path.suffix
                i = 2
                while True:
                    cand = final_path.with_name(f"{stem}_v{i}{suffix}")
                    if not cand.exists():
                        final_path = cand
                        break
                    i += 1
        temp_path.replace(final_path)

        if cfg.transfer.toast_on_complete:
            if _SERVER_NOTIFIER:
                _SERVER_NOTIFIER.notify("LanStrip: Received",
                                        f"{final_path.name} ({final_path.stat().st_size/1024/1024:.1f} MB)")

        return {"status": "ok", "path": str(final_path)}

    return app

_SERVER_NOTIFIER = None

def start_api_server_in_thread(host: str, port: int, base_dir: Path, cfg_store: ConfigStore, notifier):
    global _SERVER_NOTIFIER
    _SERVER_NOTIFIER = notifier

    app = build_api(base_dir=base_dir, cfg_store=cfg_store, notifier=notifier)
    config = uvicorn.Config(app, host=host, port=port, log_level="info")
    server = uvicorn.Server(config)

    ready = threading.Event()
    def run():
        ready.set()
        server.run()

    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t, ready
