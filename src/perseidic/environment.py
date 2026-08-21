"""OpenEnv Environment: config, reward, observation filter, episode logs."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional
from uuid import uuid4

from openenv.core.env_server.interfaces import Environment

from perseidic.agent_obs import build_observation
from perseidic.config import EpisodeConfig, load_config
from perseidic.episode_log import EpisodeLogger
from perseidic.models import PerseidicAction, PerseidicObservation, PerseidicState
from perseidic.protocol import SimAction
from perseidic.rewards import compute_step_reward
from perseidic.sim.godot_bridge import GodotBridgeSim
from perseidic.sim.inprocess import InProcessStillGraphSim


def find_repo_root(start: Optional[Path] = None) -> Path:
    cur = (start or Path.cwd()).resolve()
    for p in [cur, *cur.parents]:
        if (p / "configs" / "default.yaml").is_file() and (p / "pyproject.toml").is_file():
            return p
    return cur


class PerseidicEnvironment(Environment[PerseidicAction, PerseidicObservation, PerseidicState]):
    """Agent facade. Sim authority is Godot (or in-process twin)."""

    SUPPORTS_CONCURRENT_SESSIONS: bool = False

    def __init__(
        self,
        config: Optional[EpisodeConfig] = None,
        config_path: Optional[str | Path] = None,
        repo_root: Optional[Path] = None,
    ) -> None:
        super().__init__()
        self.repo_root = repo_root or find_repo_root()
        if config is not None:
            self.config = config
        else:
            self.config = load_config(config_path, repo_root=self.repo_root)
        self._state = PerseidicState(episode_id=str(uuid4()), step_count=0)
        self._sim: Any = None
        self._logger = EpisodeLogger(
            self.repo_root / self.config.logging.dir,
            enabled=self.config.logging.write_episode_jsonl,
        )

    def reset(
        self,
        seed: Optional[int] = None,
        episode_id: Optional[str] = None,
        **kwargs: Any,
    ) -> PerseidicObservation:
        self.close()
        self._state = PerseidicState(
            episode_id=episode_id or str(uuid4()),
            step_count=0,
            config_path=str(self.repo_root / "configs" / "default.yaml"),
            locale_id=self.config.locale.id,
            backend=self.config.sim.backend,
            failed_action_count=0,
            photos_taken=0,
        )
        self._sim = self._make_sim()
        raw = self._sim.reset(self.config.to_sim_reset_payload())
        self._logger.start(
            self._state.episode_id or "",
            self.config.model_dump(),
        )
        self._logger.write(
            {
                "type": "reset",
                "seed": seed,
                "raw": raw.model_dump(),
            }
        )
        obs = build_observation(self.config, raw, reward=0.0)
        return obs

    def step(self, action: PerseidicAction) -> PerseidicObservation:  # type: ignore[override]
        if self._sim is None:
            raise RuntimeError("Call reset() before step()")

        sim_action = SimAction(
            name=action.name,
            caption=action.caption,
            slot=action.slot,
        )
        raw = self._sim.step(sim_action)
        self._state.step_count += 1
        if not raw.action_success:
            self._state.failed_action_count += 1
        self._state.photos_taken = raw.photos_taken_total
        self._state.last_events = list(raw.events)

        reward = compute_step_reward(
            self.config.reward_scheme,
            raw=raw,
            action_name=action.name,
            episode_failed_actions=self._state.failed_action_count,
        )

        self._logger.write(
            {
                "type": "step",
                "step": self._state.step_count,
                "action": action.model_dump(),
                "raw": raw.model_dump(),
                "reward": reward,
            }
        )

        if raw.done:
            self._logger.write({"type": "episode_end", "state": self._state.model_dump()})
            self._logger.close()

        return build_observation(self.config, raw, reward=reward)

    @property
    def state(self) -> PerseidicState:
        return self._state

    def close(self) -> None:
        if self._sim is not None:
            try:
                self._sim.close()
            finally:
                self._sim = None
        self._logger.close()

    def _make_sim(self) -> Any:
        if self.config.sim.backend == "godot":
            g = self.config.sim.godot
            return GodotBridgeSim(
                host=g.host,
                port=g.port,
                repo_root=self.repo_root,
                project_dir=g.project_dir,
                auto_launch=g.auto_launch,
            )
        return InProcessStillGraphSim(self.repo_root)
