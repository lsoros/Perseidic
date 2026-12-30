"""Seeded tests for the baseline agents, the policy registry, and the episode loop.

Episodes run on synthetic packs in a temp directory, so no real pack is needed.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from perseidic.agents import (
    GreedyExplorerPolicy,
    Policy,
    RandomPolicy,
    base,
    create_policy,
    policy_names,
    register_policy,
    run_episode,
)
from perseidic.agents.random_policy import ACTIONS, PHOTO_CAPTION
from perseidic.config import EpisodeConfig
from perseidic.environment import PerseidicEnvironment
from perseidic.models import PerseidicAction, PerseidicObservation

# Grid cells (x east, y south). The first cell is the start, a dead end, so visiting all five needs backtracking.
STAR = [(0, 1), (1, 1), (1, 0), (2, 1), (1, 2)]
_NEIGHBORS = {"0": (0, -1), "90": (1, 0), "180": (0, 1), "270": (-1, 0)}


def _env(root: Path, cells: list[tuple[int, int]], max_steps: int = 120) -> PerseidicEnvironment:
    """Build a pack from grid cells and an environment that plays it.

    Purpose:
        Give agent tests a known map. Adjacent cells are linked both ways.

    Usage:
        Call once per test with tmp_path as root.

    Args:
        root: Temp directory used as the repo root.
        cells: Grid cells. The episode starts on the first, facing north.
        max_steps: Episode budget.

    Returns:
        Environment in structured_only mode with the captioned reward, and with logging and export off.

    Side effects:
        Writes graph.json and placeholder still files under root/pack.
    """
    (root / "pack" / "stills").mkdir(parents=True)
    ids = {cell: f"c{i}" for i, cell in enumerate(cells)}
    nodes = []
    for (x, y), node_id in ids.items():
        edges = {f: ids.get((x + dx, y + dy)) for f, (dx, dy) in _NEIGHBORS.items()}
        stills = {f: f"stills/{node_id}_{f}.png" for f in _NEIGHBORS}
        for rel in stills.values():
            (root / "pack" / rel).write_bytes(rel.encode())
        nodes.append({"id": node_id, "edges": edges, "stills": stills})
    graph = {"start": {"node_id": "c0", "facing": 0}, "nodes": nodes}
    (root / "pack" / "graph.json").write_text(json.dumps(graph), encoding="utf-8")
    cfg = EpisodeConfig(
        max_steps=max_steps,
        reward_scheme="captioned_photos_submitted",
        observation_mode="structured_only",
        sim={"backend": "inprocess"},
        locale={"id": "synthetic", "path": "pack"},
        logging={"dir": "out", "write_episode_jsonl": False, "export_album": False},
    )
    return PerseidicEnvironment(config=cfg, repo_root=root)


class _RecordingPolicy(Policy):
    """Stub policy that plays a script and records its lifecycle calls."""

    def __init__(self, script: list[str]) -> None:
        """Store the scripted actions.

        Purpose:
            Control what the stub does in loop tests.

        Usage:
            Pass an empty script to make the first act fail.

        Args:
            script: Action names to play in order.

        Returns:
            none

        Side effects:
            none
        """
        self.script = list(script)
        self.calls: list[str] = []

    def reset(self, seed=None) -> None:
        """Record the reset call.

        Purpose:
            Capture the seed the loop passed.

        Usage:
            Called by run_episode.

        Args:
            seed: Seed from the loop.

        Returns:
            none

        Side effects:
            Appends to calls.
        """
        self.calls.append(f"reset:{seed}")

    def act(self, obs: PerseidicObservation) -> PerseidicAction:
        """Record the call and return the next scripted action.

        Purpose:
            Drive the loop along a known path.

        Usage:
            Called by run_episode.

        Args:
            obs: Current observation. Unused.

        Returns:
            The next scripted action.

        Raises:
            LookupError: If the script is exhausted.

        Side effects:
            Appends to calls and consumes one scripted action. Raises LookupError when none remain.
        """
        self.calls.append("act")
        if not self.script:
            raise LookupError("script exhausted")
        return PerseidicAction(name=self.script.pop(0))

    def close(self) -> None:
        """Record the close call.

        Purpose:
            Show that the loop cleaned up.

        Usage:
            Called by run_episode.

        Args:
            none

        Returns:
            none

        Side effects:
            Appends to calls.
        """
        self.calls.append("close")


@pytest.mark.parametrize("name", ["random", "greedy"])
def test_episode_ends_within_budget(tmp_path, name):
    """Every baseline finishes with valid actions inside the budget.

    Purpose:
        Lock the basic contract for each built-in agent.

    Usage:
        Run with pytest.

    Args:
        tmp_path: Pytest temp directory.
        name: Registered policy name.

    Returns:
        none

    Raises:
        AssertionError: If the episode overruns the budget or an action is invalid.

    Side effects:
        Writes a pack under tmp_path and plays episodes on it. Raises AssertionError on a mismatch.
    """
    result = run_episode(_env(tmp_path, STAR), create_policy(name), seed=0)
    assert 1 <= result.steps <= 120
    assert result.steps == result.album.steps
    assert result.total_reward == result.album.reward
    assert all(action.name in ACTIONS for action in result.actions)
    assert result.album_path is None


@pytest.mark.parametrize("name", ["random", "greedy"])
def test_same_seed_repeats_actions(tmp_path, name):
    """The same seed gives the same actions, on a fresh or a reused policy.

    Purpose:
        Lock repeatability and that reset clears policy memory.

    Usage:
        Run with pytest.

    Args:
        tmp_path: Pytest temp directory.
        name: Registered policy name.

    Returns:
        none

    Raises:
        AssertionError: If the action sequences differ.

    Side effects:
        Writes a pack under tmp_path and plays episodes on it. Raises AssertionError on a mismatch.
    """
    env = _env(tmp_path, STAR)
    policy = create_policy(name)
    first = run_episode(env, policy, seed=7).actions
    run_episode(env, policy, seed=8)
    assert run_episode(env, policy, seed=7).actions == first
    assert run_episode(env, create_policy(name), seed=7).actions == first


def test_random_policy_covers_action_space():
    """Random draws cover every action with valid captions and slots.

    Purpose:
        Lock the random baseline's action choices.

    Usage:
        Run with pytest.

    Args:
        none

    Returns:
        none

    Raises:
        AssertionError: If an action is missing or a caption or slot is wrong.

    Side effects:
        Raises AssertionError on a mismatch.
    """
    policy = RandomPolicy()
    policy.reset(0)
    obs = PerseidicObservation()
    actions = [policy.act(obs) for _ in range(300)]
    assert {a.name for a in actions} == set(ACTIONS)
    assert len(ACTIONS) == 6
    for action in actions:
        assert action.caption == (PHOTO_CAPTION if action.name == "take_photo" else "")
        if action.name == "delete_photo":
            assert action.slot in range(5)
        else:
            assert action.slot is None


def test_greedy_photographs_distinct_nodes(tmp_path):
    """The explorer fills the album from five distinct nodes and submits.

    Purpose:
        Lock full reward and coverage on a map that forces backtracking.

    Usage:
        Run with pytest.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If reward, coverage, or end reason is wrong.

    Side effects:
        Writes a pack under tmp_path and plays episodes on it. Raises AssertionError on a mismatch.
    """
    result = run_episode(_env(tmp_path, STAR), GreedyExplorerPolicy(), seed=0)
    assert result.total_reward == 5.0
    assert result.album.end_reason == "submitted"
    assert len({p.node_id for p in result.album.photos}) == 5


def test_greedy_fills_album_on_tight_budget(tmp_path):
    """With little budget the explorer still submits a full album.

    Purpose:
        Lock the budget reserve.

    Usage:
        Run with pytest.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If the album is short or the episode auto-submits.

    Side effects:
        Writes a pack under tmp_path and plays episodes on it. Raises AssertionError on a mismatch.
    """
    result = run_episode(_env(tmp_path, STAR, max_steps=8), GreedyExplorerPolicy(), seed=0)
    assert result.total_reward == 5.0
    assert result.album.end_reason == "submitted"
    assert result.steps <= 8


def test_greedy_fills_album_on_single_node(tmp_path):
    """With nowhere to go the explorer fills the album in place.

    Purpose:
        Lock the fallback when exploration is exhausted.

    Usage:
        Run with pytest.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If the album is short or the explorer keeps walking.

    Side effects:
        Writes a pack under tmp_path and plays episodes on it. Raises AssertionError on a mismatch.
    """
    result = run_episode(_env(tmp_path, [(0, 0)]), GreedyExplorerPolicy(), seed=0)
    assert result.total_reward == 5.0
    assert result.album.end_reason == "submitted"
    assert [a.name for a in result.actions].count("move_forward") == 4


def test_loop_lifecycle(tmp_path):
    """The loop resets, steps, and closes the policy in order.

    Purpose:
        Lock the order of policy hooks.

    Usage:
        Run with pytest.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If hooks run out of order or the environment stays open.

    Side effects:
        Writes a pack under tmp_path and plays episodes on it. Raises AssertionError on a mismatch.
    """
    env = _env(tmp_path, STAR)
    policy = _RecordingPolicy(["rotate_right", "submit"])
    result = run_episode(env, policy, seed=3)
    assert policy.calls == ["reset:3", "act", "act", "close"]
    assert result.steps == 2
    assert env._sim is None


def test_loop_cleans_up_after_error(tmp_path):
    """A failing policy is still closed along with the environment.

    Purpose:
        Lock cleanup on errors.

    Usage:
        Run with pytest.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If the policy or environment stays open.
        Failed: If an expected exception is not raised.

    Side effects:
        Writes a pack under tmp_path and plays episodes on it. Raises AssertionError or Failed on a mismatch.
    """
    env = _env(tmp_path, STAR)
    policy = _RecordingPolicy([])
    with pytest.raises(LookupError):
        run_episode(env, policy, seed=3)
    assert policy.calls == ["reset:3", "act", "close"]
    assert env._sim is None


def test_policy_registry(monkeypatch):
    """Registered policies can be built by name.

    Purpose:
        Lock policy registration and its error cases.

    Usage:
        Run with pytest.

    Args:
        monkeypatch: Pytest fixture used to isolate the registry.

    Returns:
        none

    Raises:
        AssertionError: If registration or lookup misbehaves.
        Failed: If an expected exception is not raised.

    Side effects:
        Swaps in a copy of the registry for this test. Raises AssertionError or Failed on a mismatch.
    """
    monkeypatch.setattr(base, "_POLICIES", dict(base._POLICIES))
    assert {"random", "greedy"} <= set(policy_names())
    register_policy("stub", lambda: _RecordingPolicy([]))
    assert isinstance(create_policy("stub"), _RecordingPolicy)
    with pytest.raises(ValueError):
        register_policy("stub", RandomPolicy)
    with pytest.raises(ValueError):
        create_policy("nope")
