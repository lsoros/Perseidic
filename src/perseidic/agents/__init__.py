"""Agents and the episode loop that runs them.

To add an agent, subclass Policy in a new module and register it below.
"""

from perseidic.agents.base import Policy, create_policy, policy_names, register_policy
from perseidic.agents.greedy import GreedyExplorerPolicy
from perseidic.agents.random_policy import RandomPolicy
from perseidic.agents.runner import EpisodeResult, run_episode

register_policy("random", RandomPolicy)
register_policy("greedy", GreedyExplorerPolicy)

__all__ = [
    "EpisodeResult",
    "GreedyExplorerPolicy",
    "Policy",
    "RandomPolicy",
    "create_policy",
    "policy_names",
    "register_policy",
    "run_episode",
]
