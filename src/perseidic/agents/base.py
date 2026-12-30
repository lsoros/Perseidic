"""Policy interface and registry shared by baseline and future model-driven agents.

To add an agent, subclass Policy and register a factory for it.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Callable, Optional

from perseidic.models import PerseidicAction, PerseidicObservation


class Policy(ABC):
    """Chooses one action per observation. Subclasses see only what the environment shows an agent."""

    def reset(self, seed: Optional[int] = None) -> None:
        """Prepare the policy for a new episode.

        Purpose:
            Clear per-episode memory so one policy object can play several episodes.

        Usage:
            Called by run_episode before the first act. Subclasses with memory override this.

        Args:
            seed: Seed for any randomness. None leaves the choice to the policy.

        Returns:
            none

        Side effects:
            none in this base version. Overrides replace their per-episode state.
        """

    @abstractmethod
    def act(self, obs: PerseidicObservation) -> PerseidicAction:
        """Choose the next action.

        Purpose:
            Turn the current observation into one environment action.

        Usage:
            Called once per step while the episode is running.

        Args:
            obs: Filtered agent observation.

        Returns:
            The action to take.

        Side effects:
            Implementation-specific, such as updating memory or calling a model.
        """

    def close(self) -> None:
        """Release resources held by the policy.

        Purpose:
            Give policies that own clients or files a teardown hook.

        Usage:
            Called by run_episode when the episode finishes or fails.

        Args:
            none

        Returns:
            none

        Side effects:
            none in this base version. Overrides release their resources.
        """


_POLICIES: dict[str, Callable[[], Policy]] = {}


def register_policy(name: str, factory: Callable[[], Policy]) -> None:
    """Make a policy available by name.

    Purpose:
        Add an agent without changing the episode loop or the command line.

    Usage:
        Call at import time from perseidic.agents or from plugin code.

    Args:
        name: Unique name accepted by --agent.
        factory: Callable with no arguments that returns a new policy.

    Returns:
        none

    Raises:
        ValueError: If the name is already registered.

    Side effects:
        Adds the factory to the shared registry. Raises ValueError on a duplicate name.
    """
    if name in _POLICIES:
        raise ValueError(f"Policy {name!r} is already registered")
    _POLICIES[name] = factory


def policy_names() -> list[str]:
    """List registered policy names.

    Purpose:
        Offer the available agents on the command line.

    Usage:
        Call after importing perseidic.agents, which registers the built-in policies.

    Args:
        none

    Returns:
        Sorted policy names.

    Side effects:
        none
    """
    return sorted(_POLICIES)


def create_policy(name: str) -> Policy:
    """Build a new policy from its registered name.

    Purpose:
        Give callers one way to construct any registered agent.

    Usage:
        Call with a name from policy_names().

    Args:
        name: Registered policy name.

    Returns:
        A new policy.

    Raises:
        ValueError: If the name is not registered.

    Side effects:
        Runs the registered factory. Raises ValueError for an unknown name.
    """
    factory = _POLICIES.get(name)
    if factory is None:
        raise ValueError(f"Unknown policy {name!r}. Available: {', '.join(policy_names())}")
    return factory()
