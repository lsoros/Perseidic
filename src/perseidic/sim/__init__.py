"""Sim backend protocol.

Play selects an implementation: in-process twin or Godot TCP bridge.
"""

from __future__ import annotations

from typing import Optional, Protocol

from perseidic.protocol import RawSimResult, SimAction


class SimBackend(Protocol):
    """Reset, step, and close contract shared by both sim backends."""

    def reset(self, config: dict) -> RawSimResult:
        """Load a pack and return the starting raw result.

        Purpose:
            Start an episode at the graph start pose.

        Usage:
            Call before step. config must include a non-empty locale_path.

        Args:
            config: Reset payload forwarded from EpisodeConfig.

        Returns:
            Raw sim result for the start pose.

        Side effects:
            Backend-specific pack load and still read.
        """
        ...

    def step(self, action: SimAction) -> RawSimResult:
        """Apply one action and return the raw result.

        Purpose:
            Advance the still-graph episode by one discrete action.

        Usage:
            Call after reset.

        Args:
            action: Sim action name, caption, and optional slot.

        Returns:
            Raw sim result after the action.

        Side effects:
            Backend-specific pose, album, and budget mutation, and still read.
        """
        ...

    def close(self) -> None:
        """Release backend resources.

        Purpose:
            End the sim process or connection.

        Usage:
            Call from environment close or before a new reset.

        Args:
            none

        Returns:
            none

        Side effects:
            Backend-specific teardown.
        """
        ...
