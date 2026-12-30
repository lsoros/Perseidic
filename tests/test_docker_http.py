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
import yaml

pytestmark = pytest.mark.docker

IMAGE = "perseidic-env:test"
CONTAINER = "perseidic-env-test"
HOST_PORT = "18000"
CONTAINER_LOCALE = "data/locales/test_pack"  # relative to /app; the host pack is mounted here
WS_REPLY_TIMEOUT_S = 30  # per WebSocket reply
CONTAINER_LOG_DIR = "/tmp/perseidic-logs"  # in-memory mount inside the container, discarded with it


def _docker_skip_reason() -> str | None:
    """Return a skip reason, or None if the Docker smoke can run.

    Purpose:
        Decide whether the optional Docker test should run in this environment.

    Usage:
        Call once at import. The test is skipped when this returns a reason string.

    Args:
        none

    Returns:
        None when PERSEIDIC_DOCKER_TEST is 1, docker is on PATH, and docker info succeeds. Otherwise a human-readable skip reason.

    Side effects:
        May run `docker info` with a 30 second timeout. Does not start a container.
    """
    flag = os.environ.get("PERSEIDIC_DOCKER_TEST", "").strip()
    if flag != "1":
        return (
            f"PERSEIDIC_DOCKER_TEST is {flag!r} (need '1'). "
            "Run: export PERSEIDIC_DOCKER_TEST=1"
        )
    if shutil.which("docker") is None:
        return "docker CLI not found on PATH"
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
            "Is the Docker daemon running and usable by this user?"
        )
    return None


_SKIP = _docker_skip_reason()


def _docker_logs() -> str:
    """Collect the last 200 log lines from the test container.

    Purpose:
        Attach container logs to a health-check failure.

    Usage:
        Call from the smoke test when health never becomes ready.

    Args:
        none

    Returns:
        Combined stdout and stderr from `docker logs`.

    Side effects:
        Runs `docker logs --tail 200` on CONTAINER.
    """
    proc = subprocess.run(
        ["docker", "logs", "--tail", "200", CONTAINER],
        capture_output=True,
        text=True,
    )
    return (proc.stdout or "") + (proc.stderr or "")


@pytest.mark.skipif(_SKIP is not None, reason=_SKIP or "docker smoke disabled")
def test_docker_openenv_ws_reset_and_empty_submit(tmp_path):
    """Build/run local image; reset + empty-album submit over WebSocket.

    Purpose:
        Confirm the local Docker image can reset and submit an empty album over /ws using a mounted locale pack.

    Usage:
        Run only when PERSEIDIC_DOCKER_TEST=1 and Docker is available. Uses the local image, not Hugging Face Spaces.

    Args:
        tmp_path: Pytest temp directory that holds a copy of the default config with album export off, logs sent to CONTAINER_LOG_DIR, and the locale path set to CONTAINER_LOCALE.

    Returns:
        none

    Raises:
        AssertionError: If the configured pack is missing, docker build or run fails, health never becomes ready, a WebSocket reply times out, or the WebSocket contract fails.
        pytest.skip: If websockets is not installed.

    Side effects:
        Removes any old CONTAINER, builds IMAGE, writes the modified config to tmp_path, runs a detached container on HOST_PORT with that config, a read-only mount of the pack named in configs/default.yaml, and a temp log mount, then removes the container and its logs. Raises AssertionError or skips when the smoke cannot complete.
    """
    websockets = pytest.importorskip("websockets")

    root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    with open(os.path.join(root, "configs", "default.yaml"), encoding="utf-8") as fh:
        config = yaml.safe_load(fh)
    host_locale = os.path.abspath(os.path.join(root, config["locale"]["path"]))
    # Checked up front because `docker run -v` would create an empty directory for a missing path.
    assert os.path.isfile(os.path.join(host_locale, "graph.json")), f"no locale pack at {host_locale}"
    config["locale"]["path"] = CONTAINER_LOCALE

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

    logging = config.setdefault("logging", {})
    logging["export_album"] = False
    logging["dir"] = CONTAINER_LOG_DIR
    config_file = tmp_path / "default.yaml"
    config_file.write_text(yaml.safe_dump(config), encoding="utf-8")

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
            "-v",
            f"{config_file}:/app/configs/default.yaml:ro",
            "-v",
            f"{host_locale}:/app/{CONTAINER_LOCALE}:ro",
            "--tmpfs",
            CONTAINER_LOG_DIR,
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
            asyncio.run(_ws_reset_submit(f"ws://127.0.0.1:{HOST_PORT}/ws", websockets))
        except AssertionError as e:
            raise AssertionError(f"{e}\n--- docker logs ---\n{_docker_logs()}") from e
    finally:
        subprocess.run(["docker", "rm", "-f", CONTAINER], capture_output=True)


async def _recv_json(ws, awaiting: str) -> dict:
    """Wait a bounded time for one WebSocket reply and decode it.

    Purpose:
        Fail the test when the server stops answering, so it cannot hang.

    Usage:
        Call after sending each request that expects a reply.

    Args:
        ws: Open WebSocket connection.
        awaiting: Name of the request, shown in the timeout message.

    Returns:
        Decoded JSON reply.

    Raises:
        AssertionError: If no reply arrives within WS_REPLY_TIMEOUT_S seconds.
        json.JSONDecodeError: If the reply is not valid JSON.

    Side effects:
        Consumes one message from ws. Raises AssertionError on timeout or JSONDecodeError on a malformed reply.
    """
    try:
        message = await asyncio.wait_for(ws.recv(), timeout=WS_REPLY_TIMEOUT_S)
    except asyncio.TimeoutError as e:
        raise AssertionError(f"no WebSocket reply to {awaiting} within {WS_REPLY_TIMEOUT_S}s") from e
    return json.loads(message)


async def _ws_reset_submit(url: str, websockets) -> None:
    """Reset and empty-submit over one WebSocket, then close.

    Purpose:
        Exercise the multi-step /ws session against a running server.

    Usage:
        Call from the Docker smoke test after health is ready.

    Args:
        url: WebSocket URL, such as ws://127.0.0.1:18000/ws.
        websockets: The websockets module returned by importorskip.

    Returns:
        none

    Raises:
        AssertionError: If a reply times out, reset is done, submit is not done, or either message is not an observation.

    Side effects:
        Opens a WebSocket, sends reset, submit, and close. Raises AssertionError on a timeout or contract miss.
    """
    async with websockets.connect(url, max_size=16 * 1024 * 1024) as ws:
        await ws.send(json.dumps({"type": "reset", "data": {}}))
        reset_msg = await _recv_json(ws, "reset")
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
        step_msg = await _recv_json(ws, "submit")
        assert step_msg.get("type") == "observation"
        assert (step_msg.get("data") or {}).get("done") is True

        await ws.send(json.dumps({"type": "close"}))


def _wait_health(url: str, timeout_s: float) -> None:
    """Poll an HTTP health URL until it returns 200 or the timeout expires.

    Purpose:
        Wait for the Docker server to finish booting.

    Usage:
        Call after starting the container. Timeout is in seconds.

    Args:
        url: Health URL.
        timeout_s: Seconds to keep retrying.

    Returns:
        none

    Raises:
        AssertionError: If health never returns 200 before the timeout.

    Side effects:
        Sends HTTP GET requests and sleeps 0.5 seconds between failures. Raises AssertionError on timeout.
    """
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
