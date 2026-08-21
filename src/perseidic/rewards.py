"""Configurable reward schemes (decoupled from failure reasons in logs)."""

from __future__ import annotations

from perseidic.config import RewardScheme
from perseidic.protocol import RawSimResult


def compute_step_reward(
    scheme: RewardScheme,
    *,
    raw: RawSimResult,
    action_name: str,
    episode_failed_actions: int,
) -> float:
    if scheme == "none":
        return 0.0
    if scheme == "neg_failed_actions":
        return -1.0 if not raw.action_success else 0.0
    if scheme == "photos_taken":
        if action_name == "take_photo" and raw.action_success:
            return 1.0
        return 0.0
    if scheme == "photos_submitted":
        if raw.done and action_name == "submit":
            filled = sum(1 for s in raw.album_slots if s is not None)
            return float(filled)
        if raw.done and raw.budget_remaining <= 0:
            filled = sum(1 for s in raw.album_slots if s is not None)
            return float(filled)
        return 0.0
    return 0.0
