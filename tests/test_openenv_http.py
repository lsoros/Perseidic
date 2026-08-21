"""OpenEnv server smoke via health HTTP + WebSocket session (multi-step).

Note: In openenv 0.4.x, POST /reset and POST /step each construct a *new*
Environment, call once, then close(). Multi-step episodes must use /ws.
"""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from perseidic.server import app


def test_openenv_http_health():
    """GET /health responds (HTTP control plane is up)."""
    client = TestClient(app)
    health = client.get("/health")
    assert health.status_code == 200


def test_openenv_ws_reset_step_submit_empty_album():
    """WebSocket session: reset then submit with empty album ends the episode."""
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
