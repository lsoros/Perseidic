"""TCP length-prefixed JSON bridge to the Godot sim process."""

from __future__ import annotations

import json
import os
import socket
import struct
import subprocess
import time
from pathlib import Path
from typing import Any, Optional

from perseidic.protocol import (
    PROTOCOL_VERSION,
    RawSimResult,
    SimAction,
    SimResponse,
)


class GodotBridgeError(RuntimeError):
    pass


class GodotBridgeSim:
    def __init__(
        self,
        *,
        host: str,
        port: int,
        repo_root: Path,
        project_dir: str,
        auto_launch: bool = False,
    ) -> None:
        self.host = host
        self.port = port
        self.repo_root = repo_root
        self.project_path = (repo_root / project_dir).resolve()
        self.auto_launch = auto_launch
        self._sock: Optional[socket.socket] = None
        self._proc: Optional[subprocess.Popen] = None
        self._next_id = 1

    def reset(self, config: dict) -> RawSimResult:
        self._ensure_connected()
        return self._rpc("reset", {"config": config})

    def step(self, action: SimAction) -> RawSimResult:
        self._ensure_connected()
        return self._rpc("step", {"action": action.model_dump()})

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._rpc("close", {})
            except Exception:
                pass
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        if self._proc is not None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._proc.kill()
            self._proc = None

    def _ensure_connected(self) -> None:
        if self._sock is not None:
            return
        if self.auto_launch:
            self._launch_godot()
        last_err: Optional[Exception] = None
        for _ in range(50):
            try:
                sock = socket.create_connection((self.host, self.port), timeout=1.0)
                self._sock = sock
                return
            except OSError as e:
                last_err = e
                time.sleep(0.1)
        raise GodotBridgeError(
            f"Could not connect to Godot sim at {self.host}:{self.port}. "
            f"Start the Godot project or set sim.godot.auto_launch. Last error: {last_err}"
        )

    def _launch_godot(self) -> None:
        bin_path = os.environ.get("GODOT_BIN") or "godot"
        self._proc = subprocess.Popen(
            [bin_path, "--path", str(self.project_path), "--headless"],
            cwd=str(self.repo_root),
        )

    def _rpc(self, msg_type: str, body: dict[str, Any]) -> RawSimResult:
        assert self._sock is not None
        req_id = self._next_id
        self._next_id += 1
        message = {
            "type": msg_type,
            "protocol_version": PROTOCOL_VERSION,
            "id": req_id,
            **body,
        }
        self._send(message)
        resp_obj = self._recv()
        resp = SimResponse.model_validate(resp_obj)
        if not resp.ok or resp.payload is None:
            raise GodotBridgeError(resp.error or "godot_rpc_failed")
        return resp.payload

    def _send(self, obj: dict[str, Any]) -> None:
        assert self._sock is not None
        data = json.dumps(obj).encode("utf-8")
        self._sock.sendall(struct.pack(">I", len(data)) + data)

    def _recv(self) -> dict[str, Any]:
        assert self._sock is not None
        header = self._recv_exact(4)
        (length,) = struct.unpack(">I", header)
        payload = self._recv_exact(length)
        return json.loads(payload.decode("utf-8"))

    def _recv_exact(self, n: int) -> bytes:
        assert self._sock is not None
        buf = bytearray()
        while len(buf) < n:
            chunk = self._sock.recv(n - len(buf))
            if not chunk:
                raise GodotBridgeError("Godot socket closed")
            buf.extend(chunk)
        return bytes(buf)
