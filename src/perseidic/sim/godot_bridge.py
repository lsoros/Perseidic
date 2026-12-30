"""TCP length-prefixed JSON bridge to the Godot sim process.

Play uses this when `sim.backend` is `godot`.
"""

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
    """A Godot RPC connect, protocol, or still-missing failure."""


class GodotBridgeSim:
    """Length-prefixed JSON client for the Godot still-graph server."""

    def __init__(
        self,
        *,
        host: str,
        port: int,
        repo_root: Path,
        project_dir: str,
        auto_launch: bool = False,
    ) -> None:
        """Store connection settings. Do not connect until reset or step.

        Purpose:
            Prepare a Godot RPC client without opening a socket yet.

        Usage:
            Construct from PerseidicEnvironment._make_sim when the backend is godot.

        Args:
            host: Godot RPC host.
            port: Godot RPC TCP port.
            repo_root: Repository root, used as cwd when auto-launching Godot.
            project_dir: Godot project path relative to repo_root.
            auto_launch: When true, start Godot headless if no connection exists.

        Returns:
            none

        Side effects:
            none
        """
        self.host = host
        self.port = port
        self.repo_root = repo_root
        self.project_path = (repo_root / project_dir).resolve()
        self.auto_launch = auto_launch
        self._sock: Optional[socket.socket] = None
        self._proc: Optional[subprocess.Popen] = None
        self._next_id = 1

    def reset(self, config: dict) -> RawSimResult:
        """Connect if needed and send a reset RPC.

        Purpose:
            Start a Godot episode with the reset payload.

        Usage:
            Call at episode start. The Godot server must be listening, or auto_launch must be true.

        Args:
            config: Reset payload with locale_path and budget fields.

        Returns:
            Raw sim result from Godot.

        Raises:
            GodotBridgeError: If connect or the RPC fails, including a missing still.

        Side effects:
            May launch Godot and open a TCP socket. Sends reset and reads the response. Raises GodotBridgeError on failure.
        """
        self._ensure_connected()
        return self._rpc("reset", {"config": config})

    def step(self, action: SimAction) -> RawSimResult:
        """Connect if needed and send a step RPC.

        Purpose:
            Apply one action in the Godot still-graph world.

        Usage:
            Call after reset.

        Args:
            action: Sim action to send.

        Returns:
            Raw sim result from Godot.

        Raises:
            GodotBridgeError: If connect or the RPC fails, including a missing still.

        Side effects:
            May launch Godot and open a TCP socket. Sends step and reads the response. Raises GodotBridgeError on failure.
        """
        self._ensure_connected()
        return self._rpc("step", {"action": action.model_dump()})

    def close(self) -> None:
        """Send close if connected, then drop the socket and any launched process.

        Purpose:
            End the Godot session and stop a process this bridge started.

        Usage:
            Call from environment close or before a new reset.

        Args:
            none

        Returns:
            none

        Side effects:
            May send a close RPC and ignore its errors. Closes the socket. Terminates or kills an auto-launched Godot process.
        """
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
        """Open the TCP connection, launching Godot when auto_launch is set.

        Purpose:
            Make _sock ready before the first RPC.

        Usage:
            Call from reset and step.

        Args:
            none

        Returns:
            none

        Raises:
            GodotBridgeError: If 50 connection attempts, each with a 0.1 second sleep after a failed try, do not connect.

        Side effects:
            May launch Godot. Opens a TCP socket. Sleeps between retries. Raises GodotBridgeError when connect never succeeds.
        """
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
        """Start the Godot project headless.

        Purpose:
            Bring up the RPC server when auto_launch is true.

        Usage:
            Call from _ensure_connected when no socket exists.

        Args:
            none

        Returns:
            none

        Side effects:
            Starts a Godot process using GODOT_BIN or `godot`, with cwd set to repo_root.
        """
        bin_path = os.environ.get("GODOT_BIN") or "godot"
        self._proc = subprocess.Popen(
            [bin_path, "--path", str(self.project_path), "--headless"],
            cwd=str(self.repo_root),
        )

    def _rpc(self, msg_type: str, body: dict[str, Any]) -> RawSimResult:
        """Send one RPC and return the payload, or raise on a failed result.

        Purpose:
            Speak protocol_version 1 over the open socket.

        Usage:
            Call after _ensure_connected. close may call this with type close.

        Args:
            msg_type: reset, step, or close.
            body: Extra fields merged into the request.

        Returns:
            RawSimResult payload from a successful response.

        Raises:
            GodotBridgeError: If the response is not ok, has no payload, uses the retired frame_png_base64 field, or the socket fails.

        Side effects:
            Increments the request id. Sends and receives framed JSON. Raises GodotBridgeError on a failed or broken RPC.
        """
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
        payload = resp_obj.get("payload")
        # Pydantic would drop the retired field and silently serve empty frames.
        if isinstance(payload, dict) and "frame_png_base64" in payload:
            raise GodotBridgeError("Godot sent the retired frame_png_base64 field. Restart the Godot process.")
        resp = SimResponse.model_validate(resp_obj)
        if not resp.ok or resp.payload is None:
            raise GodotBridgeError(resp.error or "godot_rpc_failed")
        return resp.payload

    def _send(self, obj: dict[str, Any]) -> None:
        """Write one length-prefixed JSON message.

        Purpose:
            Frame a request for the Godot server.

        Usage:
            Call from _rpc while the socket is open.

        Args:
            obj: JSON-serializable request object.

        Returns:
            none

        Side effects:
            Writes a 4-byte big-endian length and UTF-8 JSON to the socket.
        """
        assert self._sock is not None
        data = json.dumps(obj).encode("utf-8")
        self._sock.sendall(struct.pack(">I", len(data)) + data)

    def _recv(self) -> dict[str, Any]:
        """Read one length-prefixed JSON message.

        Purpose:
            Decode the Godot result frame.

        Usage:
            Call from _rpc after _send.

        Args:
            none

        Returns:
            Parsed JSON object.

        Raises:
            GodotBridgeError: If the socket closes mid-frame.
            json.JSONDecodeError: If the payload is not valid JSON.

        Side effects:
            Reads from the socket. Raises GodotBridgeError when the socket closes. json.loads can raise JSONDecodeError.
        """
        assert self._sock is not None
        header = self._recv_exact(4)
        (length,) = struct.unpack(">I", header)
        payload = self._recv_exact(length)
        return json.loads(payload.decode("utf-8"))

    def _recv_exact(self, n: int) -> bytes:
        """Read exactly n bytes from the socket.

        Purpose:
            Collect a full frame header or payload.

        Usage:
            Call from _recv.

        Args:
            n: Byte count to read. Header uses 4.

        Returns:
            Exactly n bytes.

        Raises:
            GodotBridgeError: If the socket closes before n bytes arrive.

        Side effects:
            Reads from the socket. Raises GodotBridgeError when the socket closes.
        """
        assert self._sock is not None
        buf = bytearray()
        while len(buf) < n:
            chunk = self._sock.recv(n - len(buf))
            if not chunk:
                raise GodotBridgeError("Godot socket closed")
            buf.extend(chunk)
        return bytes(buf)
