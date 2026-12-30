"""Episode loop shared by every policy.

Scripts and tests call run_episode to play one in-process episode.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from perseidic.agents.base import Policy
from perseidic.album import AlbumRecord
from perseidic.environment import PerseidicEnvironment
from perseidic.models import PerseidicAction


@dataclass(frozen=True)
class EpisodeResult:
    """Outcome of one finished episode."""

    actions: list[PerseidicAction]
    total_reward: float
    album: AlbumRecord  # review-side record; the policy never sees it
    album_path: Optional[Path]  # None when album export is off

    @property
    def steps(self) -> int:
        """Return the number of steps taken.

        Purpose:
            Report episode length without storing a second counter.

        Usage:
            Read after run_episode returns.

        Args:
            none

        Returns:
            Number of actions sent to the environment.

        Side effects:
            none
        """
        return len(self.actions)


def run_episode(env: PerseidicEnvironment, policy: Policy, seed: Optional[int] = None) -> EpisodeResult:
    """Play one episode with a policy until the environment reports done.

    Purpose:
        Drive any agent through the same reset and step loop.

    Usage:
        Call with a constructed environment. The loop closes both the environment and the policy.

    Args:
        env: Environment to play.
        policy: Agent that chooses actions.
        seed: Seed passed to the policy and recorded by the environment. None means unseeded.

    Returns:
        EpisodeResult with the actions, summed reward, album, and exported album path.

    Raises:
        RuntimeError: If the episode ended without an album record.
        Exception: Any error from the environment or the policy propagates after cleanup.

    Side effects:
        Resets and steps the environment, which may write a log and an album. Calls the policy. Closes both. Propagates errors and raises RuntimeError when no album record exists.
    """
    actions: list[PerseidicAction] = []
    total = 0.0
    try:
        policy.reset(seed)
        obs = env.reset(seed=seed)
        while not obs.done:
            action = policy.act(obs)
            obs = env.step(action)
            actions.append(action)
            total += float(obs.reward or 0.0)
        if env.album is None:
            raise RuntimeError("Episode ended without an album record")
        return EpisodeResult(actions, total, env.album, env.album_path)
    finally:
        try:
            policy.close()
        finally:
            env.close()
