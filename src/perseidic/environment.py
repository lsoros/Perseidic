"""OpenEnv Environment: config, reward, observation filter, episode logs, album export.

The HTTP/WebSocket server constructs this environment for each session.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional
from uuid import uuid4

from openenv.core.env_server.interfaces import Environment

from perseidic.agent_obs import build_observation
from perseidic.album import AlbumRecord, EpisodeRecorder, write_album
from perseidic.config import EpisodeConfig, TaskConfig, load_config
from perseidic.episode_log import EpisodeLogger, episode_stem, raw_for_log
from perseidic.models import PerseidicAction, PerseidicObservation, PerseidicState
from perseidic.protocol import SimAction
from perseidic.rewards import compute_step_reward
from perseidic.sim.godot_bridge import GodotBridgeSim
from perseidic.sim.inprocess import InProcessStillGraphSim


def find_repo_root(start: Optional[Path] = None) -> Path:
    """Find the Perseidic repo root by walking parents for default.yaml and pyproject.toml.

    Purpose:
        Resolve relative locale paths and the default config from any working directory inside the tree.

    Usage:
        Call when constructing the environment without an explicit repo_root.

    Args:
        start: Directory to start from. None means the process cwd.

    Returns:
        The first ancestor, including start, that has both configs/default.yaml and pyproject.toml. If none match, the resolved start path.

    Side effects:
        Reads directory entries on disk.
    """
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
        """Load episode config, resolve the task file, and create an idle logger.

        Purpose:
            Prepare a session that can reset the chosen sim backend.

        Usage:
            The OpenEnv server constructs this with no arguments. Tests pass config and repo_root.

        Args:
            config: Optional already-built episode config. When set, config_path is ignored.
            config_path: Optional YAML path used when config is None.
            repo_root: Optional repository root. None means find_repo_root().

        Returns:
            none

        Raises:
            FileNotFoundError: If the episode names a missing task file.
            ValidationError: If YAML cannot be loaded into EpisodeConfig.

        Side effects:
            Reads episode and task YAML when those paths are used. Creates an EpisodeLogger. Raises when config or the task file cannot be loaded.
        """
        super().__init__()
        self.repo_root = repo_root or find_repo_root()
        if config is not None:
            self.config = config
        else:
            self.config = load_config(config_path, repo_root=self.repo_root)
        self._task: Optional[TaskConfig] = self.config.resolve_task(self.repo_root)
        self._state = PerseidicState(episode_id=str(uuid4()), step_count=0)
        self._sim: Any = None
        self._logger = EpisodeLogger(
            self.repo_root / self.config.logging.dir,
            enabled=self.config.logging.write_episode_jsonl,
        )
        self._recorder: Optional[EpisodeRecorder] = None
        self._stem = ""
        self._album: Optional[AlbumRecord] = None
        self._album_path: Optional[Path] = None

    def reset(
        self,
        seed: Optional[int] = None,
        episode_id: Optional[str] = None,
        **kwargs: Any,
    ) -> PerseidicObservation:
        """Close any prior sim, start a new episode, and return the first observation.

        Purpose:
            Put the agent at the pack start pose with reward 0.0 and a fresh log.

        Usage:
            Call before the first step, and whenever a new episode should begin.

        Args:
            seed: Optional seed recorded in the reset log. The still-graph sim does not use it.
            episode_id: Optional episode id. None generates a UUID.
            kwargs: Extra OpenEnv reset fields. Unused.

        Returns:
            Agent observation after reset, with reward 0.0.

        Raises:
            FileNotFoundError: If the episode task file is missing.
            MissingStillError: If the in-process start still is missing.
            GodotBridgeError: If the Godot backend cannot connect or the sim reports failure.

        Side effects:
            Closes any previous sim and logger. Reloads the task. Records the config's source file, or None, in state.config_path. Clears the previous album and starts a new recorder. Starts the sim. Writes episode_start and reset log records when logging is enabled. Raises when reset cannot load the pack or connect.
        """
        self.close()
        self._album = None
        self._album_path = None
        self._task = self.config.resolve_task(self.repo_root)
        self._state = PerseidicState(
            episode_id=episode_id or str(uuid4()),
            step_count=0,
            config_path=str(self.config.source_path) if self.config.source_path else None,
            locale_id=self.config.locale.id,
            backend=self.config.sim.backend,
            failed_action_count=0,
            photos_taken=0,
        )
        self._sim = self._make_sim()
        raw = self._sim.reset(self.config.to_sim_reset_payload())
        episode = self._state.episode_id or ""
        self._stem = episode_stem(episode)
        self._recorder = EpisodeRecorder(
            self.repo_root, episode, self.config.locale.id, self.config.locale.path
        )
        pointer = self._recorder.image_pointer(raw.frame_ref, raw.frame_base64)
        self._logger.start(episode, self.config.model_dump(), stem=self._stem)
        self._logger.write(
            {
                "type": "reset",
                "seed": seed,
                "task_id": self._task.id if self._task else None,
                "image": pointer.model_dump() if pointer else None,
                "raw": raw_for_log(raw, self.config.logging.embed_frames),
            }
        )
        return self._obs(raw, reward=0.0, at_reset=True)

    def step(self, action: PerseidicAction) -> PerseidicObservation:  # type: ignore[override]
        """Send one agent action to the sim, score it, and return the filtered observation.

        Purpose:
            Advance the episode by one discrete action.

        Usage:
            Call after reset. Raises if reset has not run.

        Args:
            action: Agent action with name, caption, and optional slot.

        Returns:
            Agent observation after the step, including the computed reward.

        Raises:
            RuntimeError: If step is called before reset.
            MissingStillError: If the in-process still for the new facing is missing.
            GodotBridgeError: If the Godot backend fails.
            OSError: If the album JSON cannot be written.

        Side effects:
            Mutates episode state and step count. Calls the sim. Writes a step log with an image pointer, and episode_end when the sim reports done. Closes the logger when the episode ends. On the first done step, builds the album record and writes it when export_album is on. Raises if reset was skipped, the sim fails, or the album write fails.
        """
        if self._sim is None or self._recorder is None:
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

        pointer = self._recorder.image_pointer(raw.frame_ref, raw.frame_base64)
        self._logger.write(
            {
                "type": "step",
                "step": self._state.step_count,
                "action": action.model_dump(),
                "image": pointer.model_dump() if pointer else None,
                "raw": raw_for_log(raw, self.config.logging.embed_frames),
                "reward": reward,
            }
        )

        if raw.done:
            self._logger.write({"type": "episode_end", "state": self._state.model_dump()})
            self._logger.close()

        # Later steps after the end also report done, so the album is built only once.
        if self._album is None:
            self._recorder.record_step(raw, reward, pointer)
            if raw.done:
                self._album = self._recorder.finish(action.name, self._state.step_count)
                if self.config.logging.export_album:
                    self._album_path = write_album(self._album, self._logger.log_dir, self._stem)

        return self._obs(raw, reward=reward, at_reset=False)

    def _obs(self, raw, *, reward: float, at_reset: bool) -> PerseidicObservation:
        """Apply the observation filter and task-brief policy.

        Purpose:
            Keep the agent-facing view separate from the raw sim result.

        Usage:
            Call from reset and step after the sim returns.

        Args:
            raw: Raw sim result.
            reward: Reward to attach.
            at_reset: True on reset, used when task_brief_policy is reset_only.

        Returns:
            Filtered PerseidicObservation.

        Side effects:
            Glyph mode may decode the still in memory.
        """
        brief = self._task.task_brief if self._task else ""
        include = True
        if self.config.task_brief_policy == "reset_only":
            include = at_reset
        return build_observation(
            self.config,
            raw,
            reward=reward,
            task_brief=brief,
            include_task_brief=include,
        )

    @property
    def state(self) -> PerseidicState:
        """Return the current internal episode state.

        Purpose:
            Expose OpenEnv state, which is not the scenic observation.

        Usage:
            Read through the Environment.state property.

        Args:
            none

        Returns:
            Current PerseidicState.

        Side effects:
            none
        """
        return self._state

    @property
    def album(self) -> Optional[AlbumRecord]:
        """Return the review album of the finished episode.

        Purpose:
            Let in-process callers inspect submitted photos. This stays off the observation and off OpenEnv state.

        Usage:
            Read after a step reports done. Available even when export_album is off.

        Args:
            none

        Returns:
            AlbumRecord, or None until the current episode ends.

        Side effects:
            none
        """
        return self._album

    @property
    def album_path(self) -> Optional[Path]:
        """Return where the album JSON was written.

        Purpose:
            Let callers report or open the exported album.

        Usage:
            Read after a step reports done.

        Args:
            none

        Returns:
            Path of the album JSON, or None when the episode has not ended or export_album is off.

        Side effects:
            none
        """
        return self._album_path

    def close(self) -> None:
        """Close the sim and the episode logger.

        Purpose:
            Release Godot or in-process resources and finish the log file.

        Usage:
            Call at session end, and at the start of reset.

        Args:
            none

        Returns:
            none

        Side effects:
            Closes the sim if one is open, then sets _sim to None. Closes the logger.
        """
        if self._sim is not None:
            try:
                self._sim.close()
            finally:
                self._sim = None
        self._logger.close()

    def _make_sim(self) -> Any:
        """Construct the configured sim backend.

        Purpose:
            Choose the in-process twin or the Godot TCP bridge from episode config.

        Usage:
            Call from reset after the previous sim is closed.

        Args:
            none

        Returns:
            A GodotBridgeSim or InProcessStillGraphSim. The Godot process is not launched until the first RPC.

        Side effects:
            none
        """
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
