"""Configurable reward schemes (decoupled from failure reasons in logs).

The environment calls compute_step_reward after each step.
"""

from __future__ import annotations

from perseidic.config import RewardScheme
from perseidic.protocol import RawSimResult


def _episode_ended(raw: RawSimResult, action_name: str) -> bool:
    """True when this step submitted or auto-submitted the album.

    Purpose:
        Score submitted-album schemes only on the ending step.

    Usage:
        Call from `photos_submitted` and `captioned_photos_submitted`.

    Args:
        raw: Sim result after the step.
        action_name: Action verb for this step.

    Returns:
        True if the agent submitted, or budget exhaustion ended the episode.

    Side effects:
        none
    """
    if raw.done and action_name == "submit":
        return True
    if raw.done and raw.budget_remaining <= 0:
        return True
    return False


def _filled_album_slots(raw: RawSimResult) -> int:
    """Count album slots that still hold a photo.

    Purpose:
        Score `photos_submitted` from the submitted album, ignoring empty slots.

    Usage:
        Call on the ending step. Deleted photos are stored as empty slots.

    Args:
        raw: Sim result that includes the current album.

    Returns:
        Number of occupied slots.

    Side effects:
        none
    """
    return sum(1 for slot in raw.album_slots if slot is not None)


def _captioned_album_slots(raw: RawSimResult) -> int:
    """Count submitted slots whose caption is non-empty.

    Purpose:
        Score `captioned_photos_submitted` without grading caption wording.

    Usage:
        Call on the ending step. Empty captions and deleted slots score 0.
        The album capacity caps the result at 5.

    Args:
        raw: Sim result that includes the current album.

    Returns:
        Number of occupied slots with a non-empty caption, at most 5.

    Side effects:
        none
    """
    captioned = 0
    for slot in raw.album_slots:
        if slot is None:
            continue
        if slot.caption.strip():
            captioned += 1
    return min(captioned, 5)


def compute_step_reward(
    scheme: RewardScheme,
    *,
    raw: RawSimResult,
    action_name: str,
    episode_failed_actions: int,
) -> float:
    """Return the step reward for the configured scheme.

    Purpose:
        Convert one sim step into a scalar reward. Submitted-album schemes pay
        only when the episode ends.

    Usage:
        Call from the environment after each step. Reset does not use this function.

    Args:
        scheme: Episode `reward_scheme` name.
        raw: Sim result after the step.
        action_name: Action verb for this step.
        episode_failed_actions: Running failed-action count. Unused by current schemes.

    Returns:
        Step reward as a float. An unrecognized scheme name returns 0.0. Submitted-album schemes return 0.0 until the episode ends.

    Side effects:
        none
    """
    if scheme == "none":
        return 0.0
    if scheme == "neg_failed_actions":
        return -1.0 if not raw.action_success else 0.0
    if scheme == "photos_taken":
        if action_name == "take_photo" and raw.action_success:
            return 1.0
        return 0.0
    if scheme == "photos_submitted":
        if _episode_ended(raw, action_name):
            return float(_filled_album_slots(raw))
        return 0.0
    if scheme == "captioned_photos_submitted":
        if _episode_ended(raw, action_name):
            return float(_captioned_album_slots(raw))
        return 0.0
    return 0.0
