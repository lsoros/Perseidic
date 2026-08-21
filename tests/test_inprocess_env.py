"""In-process contract tests for episode rules and observation filtering.

These are cheap (no Godot, no Docker, no LLM). Each test locks one design rule.
"""

from __future__ import annotations

import json
from pathlib import Path

from perseidic.agent_obs import png_b64_to_glyph
from perseidic.config import EpisodeConfig
from perseidic.environment import PerseidicEnvironment, find_repo_root
from perseidic.models import PerseidicAction
from perseidic.protocol import RawSimResult
from perseidic.rewards import compute_step_reward


def _env(tmp_log: Path | None = None, **kwargs) -> PerseidicEnvironment:
    root = find_repo_root(Path(__file__).resolve().parents[1])
    logging = {"dir": str(tmp_log.relative_to(root)) if tmp_log else "logs/_test"}
    if tmp_log is not None:
        tmp_log.mkdir(parents=True, exist_ok=True)
        logging = {"dir": str(tmp_log.relative_to(root)), "write_episode_jsonl": True}
    cfg = EpisodeConfig(
        max_steps=kwargs.pop("max_steps", 120),
        sim={"backend": "inprocess"},
        logging=logging,
        **kwargs,
    )
    return PerseidicEnvironment(config=cfg, repo_root=root)


def test_reset_and_take_photo_submit():
    """Happy path: budget, play hides errors, RGB frame, caption, early submit ends."""
    env = _env()
    obs = env.reset()
    assert obs.status.budget_remaining == 120
    assert obs.step_success is None
    assert obs.frame_png_base64

    obs = env.step(PerseidicAction(name="take_photo", caption="corner light"))
    assert obs.status.album_used == 1
    assert obs.status.captions[0].caption == "corner light"
    assert obs.status.budget_remaining == 119

    obs = env.step(PerseidicAction(name="submit"))
    assert obs.done is True
    env.close()


def test_empty_caption_allowed():
    """take_photo with empty caption stores an empty string (still a filled slot)."""
    env = _env()
    env.reset()
    obs = env.step(PerseidicAction(name="take_photo", caption=""))
    assert obs.status.album_used == 1
    assert obs.status.captions[0].caption == ""
    env.close()


def test_submit_with_empty_album():
    """Agent may end with zero photos (walk-only episode)."""
    env = _env()
    env.reset()
    obs = env.step(PerseidicAction(name="submit"))
    assert obs.done is True
    assert obs.status.album_used == 0
    assert obs.status.captions == []
    env.close()


def test_auto_submit_when_budget_reaches_zero():
    """Budget exhaustion ends the episode and auto-submits current album (may be empty)."""
    env = _env(max_steps=1)
    env.reset()
    obs = env.step(PerseidicAction(name="rotate_right"))
    assert obs.status.budget_remaining == 0
    assert obs.done is True
    assert obs.status.album_used == 0
    env.close()


def test_album_full_fails_without_exposing_error_in_play():
    """Overflow take_photo: no 6th shot; play mode hides error; failure still spends budget."""
    env = _env(expose_step_errors=False)
    env.reset()
    for i in range(5):
        env.step(PerseidicAction(name="take_photo", caption=f"c{i}"))
    obs = env.step(PerseidicAction(name="take_photo", caption="overflow"))
    assert obs.status.album_used == 5
    assert obs.step_success is None
    assert obs.step_error is None
    assert obs.status.budget_remaining == 120 - 6
    env.close()


def test_expose_step_errors_in_study_mode():
    """Study mode surfaces album_full on the agent observation."""
    env = _env(max_steps=50, expose_step_errors=True)
    env.reset()
    for i in range(5):
        env.step(PerseidicAction(name="take_photo", caption=f"c{i}"))
    obs = env.step(PerseidicAction(name="take_photo", caption="overflow"))
    assert obs.step_success is False
    assert obs.step_error == "album_full"
    env.close()


def test_episode_jsonl_log_contains_failures_and_auto_submit():
    """Logs keep full fidelity (including failures) even when play hides them from the agent."""
    root = find_repo_root(Path(__file__).resolve().parents[1])
    log_dir = root / "logs" / "_test_jsonl"
    if log_dir.exists():
        for p in log_dir.glob("*.jsonl"):
            p.unlink()
    env = _env(tmp_log=log_dir, max_steps=2, expose_step_errors=False)
    env.reset()
    # Spend budget without photos → auto_submit on last step
    env.step(PerseidicAction(name="rotate_left"))
    obs = env.step(PerseidicAction(name="rotate_right"))
    assert obs.done is True
    log_path = env._logger.path
    assert log_path is not None and log_path.is_file()
    lines = [
        json.loads(line)
        for line in log_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    types = [row["type"] for row in lines]
    assert "episode_start" in types
    assert "reset" in types
    assert "step" in types
    assert "episode_end" in types
    # Auto-submit should appear in a step's raw.events
    auto = False
    for row in lines:
        if row.get("type") != "step":
            continue
        for ev in row.get("raw", {}).get("events", []):
            if ev.get("type") == "auto_submit":
                auto = True
    assert auto, "expected auto_submit event in episode log"
    env.close()


def test_move_and_rotate_update_pose():
    """Graph navigation: rotate then move changes node when an edge exists."""
    env = _env()
    obs = env.reset()
    start = obs.status.pose_node_id
    facing0 = obs.status.pose_facing
    obs = env.step(PerseidicAction(name="rotate_right"))
    assert obs.status.pose_facing == (facing0 + 90) % 360
    # Face 0 from myrtle_wyckoff goes north
    while obs.status.pose_facing != 0:
        obs = env.step(PerseidicAction(name="rotate_left"))
    obs = env.step(PerseidicAction(name="move_forward"))
    assert obs.status.pose_node_id != start
    env.close()


def test_glyph_mode_returns_glyph_not_rgb():
    """glyph observation mode transforms the still; no RGB payload to the agent."""
    env = _env(observation_mode="glyph")
    obs = env.reset()
    assert obs.frame_png_base64 == ""
    assert obs.glyph_frame
    assert "\n" in obs.glyph_frame
    env.close()


def test_reward_neg_failed_actions_on_overflow():
    """Training scheme: failed take_photo yields -1; success yields 0 for that scheme."""
    raw_fail = RawSimResult(
        budget_remaining=10,
        action_success=False,
        error="album_full",
        album_slots=[],
    )
    assert (
        compute_step_reward(
            "neg_failed_actions",
            raw=raw_fail,
            action_name="take_photo",
            episode_failed_actions=1,
        )
        == -1.0
    )
    raw_ok = RawSimResult(budget_remaining=10, action_success=True, album_slots=[])
    assert (
        compute_step_reward(
            "neg_failed_actions",
            raw=raw_ok,
            action_name="rotate_left",
            episode_failed_actions=0,
        )
        == 0.0
    )


def test_glyph_helper_tolerates_empty_frame():
    assert png_b64_to_glyph("") == ""
