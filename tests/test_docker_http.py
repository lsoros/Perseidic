"""Optional Docker smoke for the OpenEnv server (local image, not Hugging Face).

Uses WebSocket /ws for multi-step (openenv HTTP /reset+/step are not sessionful).
Skipped unless PERSEIDIC_DOCKER_TEST=1. Requires Docker daemon + docker CLI.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.request

import pytest

pytestmark = pytest.mark.docker

IMAGE = "perseidic-env:test"
CONTAINER = "perseidic-env-test"
HOST_PORT = "18000"


def _docker_skip_reason() -> str | None:
    """Return a skip reason, or None if the Docker smoke can run."""
    flag = os.environ.get("PERSEIDIC_DOCKER_TEST", "").strip()
    if flag != "1":
        return (
            f"PERSEIDIC_DOCKER_TEST is {flag!r} (need '1'). "
            "In WSL: export PERSEIDIC_DOCKER_TEST=1"
        )
    if shutil.which("docker") is None:
        return "docker CLI not found on PATH in this WSL environment"
    try:
        proc = subprocess.run(
            ["docker", "info"],
            check=False,
            capture_output=True,
            timeout=30,
            text=True,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"docker info failed to run: {e}"
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip().splitlines()
        tail = err[-1] if err else f"exit {proc.returncode}"
        return (
            f"docker info failed ({tail}). "
            "Is Docker Desktop running with WSL integration enabled?"
        )
    return None


_SKIP = _docker_skip_reason()


def _docker_logs() -> str:
    proc = subprocess.run(
        ["docker", "logs", "--tail", "200", CONTAINER],
        capture_output=True,
        text=True,
    )
    return (proc.stdout or "") + (proc.stderr or "")


@pytest.mark.skipif(_SKIP is not None, reason=_SKIP or "docker smoke disabled")
def test_docker_openenv_ws_reset_and_empty_submit():
    """Build/run local image; reset + empty-album submit over WebSocket."""
    websockets = pytest.importorskip("websockets")

    root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    subprocess.run(
        ["docker", "rm", "-f", CONTAINER],
        cwd=root,
        capture_output=True,
    )
    build = subprocess.run(
        ["docker", "build", "-t", IMAGE, "."],
        cwd=root,
        capture_output=True,
        text=True,
    )
    assert build.returncode == 0, build.stderr or build.stdout

    run = subprocess.run(
        [
            "docker",
            "run",
            "-d",
            "--name",
            CONTAINER,
            "-p",
            f"{HOST_PORT}:8000",
            "-e",
            "PYTHONUNBUFFERED=1",
            IMAGE,
        ],
        cwd=root,
        capture_output=True,
        text=True,
    )
    assert run.returncode == 0, run.stderr or run.stdout

    try:
        # Brief settle; then poll health (retries include connection resets while booting)
        time.sleep(2)
        try:
            _wait_health(f"http://127.0.0.1:{HOST_PORT}/health", timeout_s=90)
        except AssertionError as e:
            raise AssertionError(f"{e}\n--- docker logs ---\n{_docker_logs()}") from e
        asyncio.run(_ws_reset_submit(f"ws://127.0.0.1:{HOST_PORT}/ws", websockets))
    finally:
        subprocess.run(["docker", "rm", "-f", CONTAINER], capture_output=True)


async def _ws_reset_submit(url: str, websockets) -> None:
    async with websockets.connect(url) as ws:
        await ws.send(json.dumps({"type": "reset", "data": {}}))
        reset_msg = json.loads(await ws.recv())
        assert reset_msg.get("type") == "observation"
        assert (reset_msg.get("data") or {}).get("done") is False

        await ws.send(
            json.dumps(
                {
                    "type": "step",
                    "data": {"name": "submit", "caption": "", "slot": None},
                }
            )
        )
        step_msg = json.loads(await ws.recv())
        assert step_msg.get("type") == "observation"
        assert (step_msg.get("data") or {}).get("done") is True

        await ws.send(json.dumps({"type": "close"}))


def _wait_health(url: str, timeout_s: float) -> None:
    deadline = time.time() + timeout_s
    last: BaseException | None = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as resp:
                if resp.status == 200:
                    return
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            last = e
            time.sleep(0.5)
    raise AssertionError(f"health never became ready: {last}")
