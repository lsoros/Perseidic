"""OpenEnv server smoke via health HTTP + WebSocket session (multi-step).

Note: In openenv 0.4.x, POST /reset and POST /step each construct a *new*
Environment, call once, then close(). Multi-step episodes must use /ws.
"""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from perseidic import environment
from perseidic.config import load_config
from perseidic.server import app


def test_openenv_http_health():
    """GET /health responds (HTTP control plane is up).

    Purpose:
        Confirm the OpenEnv app answers the health route.

    Usage:
        Run with pytest. Uses the in-process TestClient against perseidic.server.app.

    Args:
        none

    Returns:
        none

    Raises:
        AssertionError: If GET /health is not status 200.

    Side effects:
        Constructs a TestClient. Raises AssertionError when health is not 200.
    """
    client = TestClient(app)
    health = client.get("/health")
    assert health.status_code == 200


def test_openenv_ws_reset_step_submit_empty_album(monkeypatch, isolated_log_dir):
    """WebSocket session: reset then submit with empty album ends the episode.

    Purpose:
        Lock the multi-step /ws path: reset is not done, empty submit ends the episode.

    Usage:
        Run with pytest. Multi-step play must use /ws because HTTP reset and step are not sessionful.

    Args:
        monkeypatch: Pytest fixture used to set logging and turn album export off for the server's environments.
        isolated_log_dir: Per-test temp directory that receives redirected logs.

    Returns:
        none

    Raises:
        AssertionError: If reset or submit messages are not observations, done flags are wrong, or no log reached isolated_log_dir.

    Side effects:
        Replaces the environment's config loader for this test. Opens a WebSocket session against the in-process app. Uses the default locale pack and writes a log under isolated_log_dir. Raises AssertionError on a contract miss.
    """
    config = load_config(repo_root=environment.find_repo_root())
    config.logging.dir = "logs"
    config.logging.write_episode_jsonl = True
    config.logging.export_album = False
    monkeypatch.setattr(environment, "load_config", lambda *args, **kwargs: config)
    client = TestClient(app)
    with client.websocket_connect("/ws") as ws:
        ws.send_text(json.dumps({"type": "reset", "data": {}}))
        reset_msg = json.loads(ws.receive_text())
        assert reset_msg.get("type") == "observation"
        data = reset_msg.get("data") or {}
        # OpenEnv puts done/reward on the envelope, not inside observation
        assert data.get("done") is False

        ws.send_text(
            json.dumps(
                {
                    "type": "step",
                    "data": {"name": "submit", "caption": "", "slot": None},
                }
            )
        )
        step_msg = json.loads(ws.receive_text())
        assert step_msg.get("type") == "observation"
        step_data = step_msg.get("data") or {}
        assert step_data.get("done") is True

        ws.send_text(json.dumps({"type": "close"}))
    assert list(isolated_log_dir.glob("*.jsonl"))
