"""Random baseline agent, registered as `random`."""

from __future__ import annotations

import random
from typing import Optional, get_args

from perseidic.agents.base import Policy
from perseidic.models import ActionName, PerseidicAction, PerseidicObservation

ACTIONS: tuple[str, ...] = get_args(ActionName)
PHOTO_CAPTION = "random still"


class RandomPolicy(Policy):
    """Picks uniformly among all actions and ignores the observation except for album size."""

    def __init__(self) -> None:
        """Create an unseeded random policy.

        Purpose:
            Make the policy usable even before reset.

        Usage:
            Construct directly or through create_policy("random").

        Args:
            none

        Returns:
            none

        Side effects:
            none
        """
        self._rng = random.Random()

    def reset(self, seed: Optional[int] = None) -> None:
        """Start a new random sequence.

        Purpose:
            Make episodes repeatable for a given seed.

        Usage:
            Called by run_episode before the first act.

        Args:
            seed: Seed for the generator. None seeds from the operating system.

        Returns:
            none

        Side effects:
            Replaces the generator.
        """
        self._rng = random.Random(seed)

    def act(self, obs: PerseidicObservation) -> PerseidicAction:
        """Pick one action uniformly.

        Purpose:
            Provide a baseline with no strategy.

        Usage:
            Call once per step.

        Args:
            obs: Current observation. Only album_capacity is used.

        Returns:
            An action. take_photo carries PHOTO_CAPTION, and delete_photo names a uniformly chosen slot.

        Side effects:
            Advances the generator.
        """
        name = self._rng.choice(ACTIONS)
        if name == "take_photo":
            return PerseidicAction(name=name, caption=PHOTO_CAPTION)
        if name == "delete_photo":
            return PerseidicAction(name=name, slot=self._rng.randrange(obs.status.album_capacity))
        return PerseidicAction(name=name)
