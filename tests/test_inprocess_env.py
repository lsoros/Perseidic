"""In-process contract tests for episode rules and observation filtering.

These are cheap (no Godot, no Docker, no LLM). Each test locks one design rule.
"""

from __future__ import annotations

import json
from pathlib import Path

from perseidic.agent_obs import frame_b64_to_glyph
from perseidic.config import EpisodeConfig
from perseidic.environment import PerseidicEnvironment, find_repo_root
from perseidic.models import PerseidicAction
from perseidic.protocol import AlbumSlotRaw, RawSimResult
from perseidic.rewards import compute_step_reward


def _env(**kwargs) -> PerseidicEnvironment:
    """Build an in-process environment pointed at data/locales/bushwick_mst.

    Purpose:
        Give each contract test a fresh environment without Godot or Docker.

    Usage:
        Call at the start of a test. Pass max_steps or other EpisodeConfig fields as kwargs. Relies on the conftest.py fixture to redirect logs.

    Args:
        kwargs: Extra EpisodeConfig fields, such as max_steps or observation_mode.

    Returns:
        PerseidicEnvironment using the in-process backend and bushwick_mst, with album export off.

    Side effects:
        Checks for the repository root on disk. Does not reset the environment.
    """
    root = find_repo_root(Path(__file__).resolve().parents[1])
    logging = {"write_episode_jsonl": True, "export_album": False}
    cfg = EpisodeConfig(
        max_steps=kwargs.pop("max_steps", 120),
        sim={"backend": "inprocess"},
        logging=logging,
        locale={"id": "bushwick", "path": "data/locales/bushwick_mst"},
        **kwargs,
    )
    return PerseidicEnvironment(config=cfg, repo_root=root)


def test_reset_and_take_photo_submit():
    """Happy path: budget, play hides errors, RGB frame, caption, early submit ends.

    Purpose:
        Lock the default reset, take_photo, and submit contract.

    Usage:
        Run with pytest against bushwick_mst.

    Args:
        none

    Returns:
        none

    Raises:
        AssertionError: If budget, hidden errors, RGB frame, caption, or done flag is wrong.

    Side effects:
        Resets and steps the in-process sim on bushwick_mst, then closes it. Raises AssertionError on a contract miss.
    """
    env = _env()
    obs = env.reset()
    assert obs.status.budget_remaining == 120
    assert obs.step_success is None
    assert obs.frame_base64
    assert obs.frame_format in ("jpeg", "png")

    obs = env.step(PerseidicAction(name="take_photo", caption="corner light"))
    assert obs.status.album_used == 1
    assert obs.status.captions[0].caption == "corner light"
    assert obs.status.budget_remaining == 119

    obs = env.step(PerseidicAction(name="submit"))
    assert obs.done is True
    env.close()


def test_default_config_loads_task_brief():
    """configs/default.yaml points at the example task so agents see a brief.

    Purpose:
        Lock that default play loads the inhabit-use task brief and starts at n00.

    Usage:
        Run with pytest. Reads configs/default.yaml.

    Args:
        none

    Returns:
        none

    Raises:
        AssertionError: If the task path, brief, or start node is wrong.

    Side effects:
        Reads default.yaml and the task file. Resets the in-process environment, then closes it. Raises AssertionError on a contract miss.
    """
    root = find_repo_root(Path(__file__).resolve().parents[1])
    cfg = EpisodeConfig.from_yaml(root / "configs" / "default.yaml")
    assert cfg.task == "examples/tasks/bushwick_inhabit_use.yaml"
    task = cfg.resolve_task(root)
    assert task is not None
    assert task.task_brief.strip()
    cfg.logging.export_album = False
    env = PerseidicEnvironment(config=cfg, repo_root=root)
    obs = env.reset()
    assert obs.task_brief.strip()
    assert obs.status.pose_node_id == "n00"
    env.close()


def test_empty_caption_allowed():
    """take_photo with empty caption stores an empty string (still a filled slot).

    Purpose:
        Lock that an empty caption still occupies an album slot.

    Usage:
        Run with pytest against bushwick_mst.

    Args:
        none

    Returns:
        none

    Raises:
        AssertionError: If album_used is not 1 or the caption is not empty.

    Side effects:
        Resets and steps the in-process sim, then closes it. Raises AssertionError on a contract miss.
    """
    env = _env()
    env.reset()
    obs = env.step(PerseidicAction(name="take_photo", caption=""))
    assert obs.status.album_used == 1
    assert obs.status.captions[0].caption == ""
    env.close()


def test_submit_with_empty_album():
    """Agent may end with zero photos (walk-only episode).

    Purpose:
        Lock that submit with an empty album ends the episode.

    Usage:
        Run with pytest against bushwick_mst.

    Args:
        none

    Returns:
        none

    Raises:
        AssertionError: If the episode is not done or the album is not empty.

    Side effects:
        Resets and steps the in-process sim, then closes it. Raises AssertionError on a contract miss.
    """
    env = _env()
    env.reset()
    obs = env.step(PerseidicAction(name="submit"))
    assert obs.done is True
    assert obs.status.album_used == 0
    assert obs.status.captions == []
    env.close()


def test_auto_submit_when_budget_reaches_zero():
    """Budget exhaustion ends the episode and auto-submits current album (may be empty).

    Purpose:
        Lock auto-submit when max_steps is 1 and the first action spends the last budget unit.

    Usage:
        Run with pytest against bushwick_mst.

    Args:
        none

    Returns:
        none

    Raises:
        AssertionError: If budget is not 0, the episode is not done, or a photo was stored.

    Side effects:
        Resets and steps the in-process sim, then closes it. Raises AssertionError on a contract miss.
    """
    env = _env(max_steps=1)
    env.reset()
    obs = env.step(PerseidicAction(name="rotate_right"))
    assert obs.status.budget_remaining == 0
    assert obs.done is True
    assert obs.status.album_used == 0
    env.close()


def test_album_full_fails_without_exposing_error_in_play():
    """Overflow take_photo: no 6th shot; play mode hides error; failure still spends budget.

    Purpose:
        Lock album capacity 5, hidden play errors, and budget spend on a failed overflow photo.

    Usage:
        Run with pytest against bushwick_mst.

    Args:
        none

    Returns:
        none

    Raises:
        AssertionError: If a sixth photo is stored, errors leak, or budget is wrong.

    Side effects:
        Resets and takes six photos in-process, then closes the environment. Raises AssertionError on a contract miss.
    """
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
    """Study mode surfaces album_full on the agent observation.

    Purpose:
        Lock that expose_step_errors puts album_full on the observation.

    Usage:
        Run with pytest against bushwick_mst.

    Args:
        none

    Returns:
        none

    Raises:
        AssertionError: If step_success is not false or step_error is not album_full.

    Side effects:
        Resets and takes six photos in-process, then closes the environment. Raises AssertionError on a contract miss.
    """
    env = _env(max_steps=50, expose_step_errors=True)
    env.reset()
    for i in range(5):
        env.step(PerseidicAction(name="take_photo", caption=f"c{i}"))
    obs = env.step(PerseidicAction(name="take_photo", caption="overflow"))
    assert obs.step_success is False
    assert obs.step_error == "album_full"
    env.close()


def test_episode_jsonl_log_contains_failures_and_auto_submit(isolated_log_dir):
    """Logs keep full fidelity (including failures) even when play hides them from the agent.

    Purpose:
        Lock JSONL record types and that auto_submit appears in a step's raw events.

    Usage:
        Run with pytest. Writes under the temp log directory from conftest.py.

    Args:
        isolated_log_dir: Per-test temp directory that receives redirected logs.

    Returns:
        none

    Raises:
        AssertionError: If the log is outside isolated_log_dir, or expected log types or the auto_submit event are missing.

    Side effects:
        Resets and steps a logged environment, then closes it. Raises AssertionError on a contract miss.
    """
    env = _env(max_steps=2, expose_step_errors=False)
    env.reset()
    # Spend budget without photos → auto_submit on last step
    env.step(PerseidicAction(name="rotate_left"))
    obs = env.step(PerseidicAction(name="rotate_right"))
    assert obs.done is True
    log_path = env._logger.path
    assert log_path is not None and log_path.is_file()
    assert log_path.parent == isolated_log_dir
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
    """Graph navigation: rotate then move changes node when an edge exists.

    Purpose:
        Lock that rotate_right changes facing by 90 degrees and that facing 0 can move off the start node.

    Usage:
        Run with pytest against bushwick_mst.

    Args:
        none

    Returns:
        none

    Raises:
        AssertionError: If facing does not advance by 90, or move_forward leaves the start node unchanged.

    Side effects:
        Resets and steps the in-process sim, rotating until facing 0, then moves. Closes the environment. Raises AssertionError on a contract miss.
    """
    env = _env()
    obs = env.reset()
    start = obs.status.pose_node_id
    facing0 = obs.status.pose_facing
    obs = env.step(PerseidicAction(name="rotate_right"))
    assert obs.status.pose_facing == (facing0 + 90) % 360
    # Face 0 from the start node goes north
    while obs.status.pose_facing != 0:
        obs = env.step(PerseidicAction(name="rotate_left"))
    obs = env.step(PerseidicAction(name="move_forward"))
    assert obs.status.pose_node_id != start
    env.close()


def test_glyph_mode_returns_glyph_not_rgb():
    """glyph observation mode transforms the still; no RGB payload to the agent.

    Purpose:
        Lock that glyph mode fills glyph_frame and leaves frame_base64 and frame_format empty.

    Usage:
        Run with pytest against bushwick_mst.

    Args:
        none

    Returns:
        none

    Raises:
        AssertionError: If RGB is present, glyph is empty, or glyph has no newline.

    Side effects:
        Resets a glyph-mode environment, then closes it. Raises AssertionError on a contract miss.
    """
    env = _env(observation_mode="glyph")
    obs = env.reset()
    assert obs.frame_base64 == ""
    assert obs.frame_format == ""
    assert obs.glyph_frame
    assert "\n" in obs.glyph_frame
    env.close()


def test_reward_neg_failed_actions_on_overflow():
    """Training scheme: failed take_photo yields -1; success yields 0 for that scheme.

    Purpose:
        Lock neg_failed_actions scoring without running the sim.

    Usage:
        Run with pytest. Builds RawSimResult fixtures.

    Args:
        none

    Returns:
        none

    Raises:
        AssertionError: If a failed take_photo is not -1 or a successful rotate is not 0.

    Side effects:
        Raises AssertionError on a contract miss.
    """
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


def test_reward_captioned_photos_submitted_on_album_end():
    """Submitted-album scheme: 1 per non-empty caption, only when the episode ends.

    Purpose:
        Lock that captioned_photos_submitted scores 0 mid-episode and 2 on submit or auto-submit for this fixture album.

    Usage:
        Run with pytest. Builds RawSimResult fixtures. Whitespace-only and empty captions score 0.

    Args:
        none

    Returns:
        none

    Raises:
        AssertionError: If mid-episode reward is not 0 or ending reward is not 2.

    Side effects:
        Raises AssertionError on a contract miss.
    """
    album = [
        AlbumSlotRaw(caption="corner store"),
        AlbumSlotRaw(caption="   "),
        None,
        AlbumSlotRaw(caption="park bench"),
        AlbumSlotRaw(caption=""),
    ]
    mid = RawSimResult(
        budget_remaining=10,
        action_success=True,
        album_slots=album,
        done=False,
    )
    assert (
        compute_step_reward(
            "captioned_photos_submitted",
            raw=mid,
            action_name="take_photo",
            episode_failed_actions=0,
        )
        == 0.0
    )
    submitted = RawSimResult(
        budget_remaining=8,
        action_success=True,
        album_slots=album,
        done=True,
    )
    assert (
        compute_step_reward(
            "captioned_photos_submitted",
            raw=submitted,
            action_name="submit",
            episode_failed_actions=0,
        )
        == 2.0
    )
    auto_submitted = RawSimResult(
        budget_remaining=0,
        action_success=True,
        album_slots=album,
        done=True,
    )
    assert (
        compute_step_reward(
            "captioned_photos_submitted",
            raw=auto_submitted,
            action_name="move_forward",
            episode_failed_actions=0,
        )
        == 2.0
    )


def test_glyph_helper_tolerates_empty_frame():
    """Empty base64 input yields an empty glyph string.

    Purpose:
        Lock that frame_b64_to_glyph does not decode an empty frame.

    Usage:
        Run with pytest. Does not load a locale pack.

    Args:
        none

    Returns:
        none

    Raises:
        AssertionError: If the helper does not return an empty string.

    Side effects:
        Raises AssertionError on a contract miss.
    """
    assert frame_b64_to_glyph("") == ""
