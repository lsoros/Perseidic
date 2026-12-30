"""Episode configuration loaded from YAML.

Play and the server load this module to read `configs/default.yaml` or another episode file.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, PrivateAttr, field_validator

RewardScheme = Literal[
    "none",
    "neg_failed_actions",
    "photos_taken",
    "photos_submitted",
    "captioned_photos_submitted",
]
ObservationMode = Literal["rgb", "glyph", "structured_only"]
SimBackend = Literal["inprocess", "godot"]
TaskBriefPolicy = Literal["every_step", "reset_only"]


class GodotSimConfig(BaseModel):
    """Godot RPC host, port, and project path used when play selects the Godot backend."""

    host: str = "127.0.0.1"
    port: int = 8765  # TCP port the Godot RPC server listens on
    auto_launch: bool = False
    project_dir: str = "godot/perseidic_sim"


class SimConfig(BaseModel):
    """Play backend choice: in-process twin or Godot RPC."""

    backend: SimBackend = "inprocess"
    godot: GodotSimConfig = Field(default_factory=GodotSimConfig)


class LocaleConfig(BaseModel):
    """Named locale pack that play opens. `path` is required and has no silent default."""

    id: str = "bushwick"
    path: str  # required locale pack directory; no silent default

    @field_validator("path")
    @classmethod
    def require_locale_path(cls, value: str) -> str:
        """Reject a missing or blank locale pack path.

        Purpose:
            Stop play from silently opening a default pack when the path was omitted.

        Usage:
            Called by Pydantic while loading episode config.

        Args:
            value: Candidate `locale.path` string.

        Returns:
            The same path when it is non-empty.

        Raises:
            ValueError: If the path is missing or blank.

        Side effects:
            Raises ValueError when the path is missing or blank.
        """
        if not str(value).strip():
            raise ValueError("locale.path is required")
        return value


class LoggingConfig(BaseModel):
    """Directory for episode output, and switches for the JSONL log, embedded frames, and album export."""

    dir: str = "logs"
    write_episode_jsonl: bool = True
    embed_frames: bool = False  # keep base64 frame bytes in JSONL records beside the image pointer
    export_album: bool = True  # write the album JSON at episode end; independent of write_episode_jsonl


class TaskConfig(BaseModel):
    """Author-owned task text (separate from episode/runtime YAML)."""

    id: str = ""
    title: str = ""
    task_brief: str = ""

    @classmethod
    def from_yaml(cls, path: Path | str) -> TaskConfig:
        """Load a task YAML file into a TaskConfig.

        Purpose:
            Read author-owned task text without mixing it into episode runtime settings.

        Usage:
            Call from EpisodeConfig.resolve_task after the task path is resolved.

        Args:
            path: Task YAML path.

        Returns:
            Validated TaskConfig.

        Raises:
            OSError: If the file cannot be read.
            yaml.YAMLError: If the file is not valid YAML.
            ValidationError: If the parsed mapping does not match TaskConfig.

        Side effects:
            Reads the YAML file. Empty or missing YAML becomes an empty mapping. Raises on a missing file, invalid YAML, or a schema mismatch.
        """
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        return cls.model_validate(data)


class EpisodeConfig(BaseModel):
    """Episode runtime settings: budget, observation, reward scheme, locale, sim, and logging."""

    max_steps: int = 120
    rotation_degrees: int = 90  # degrees per rotate_left or rotate_right
    fail_actions_consume_budget: bool = True
    reward_scheme: RewardScheme = "none"
    observation_mode: ObservationMode = "rgb"
    expose_step_errors: bool = False
    mode_preamble_version: str = "v0.5"
    task_brief_policy: TaskBriefPolicy = "every_step"
    # Repo-relative path to a task YAML (e.g. examples/tasks/bushwick_inhabit_use.yaml)
    task: str | None = None
    sim: SimConfig = Field(default_factory=SimConfig)
    locale: LocaleConfig = Field(default_factory=LocaleConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)
    # Kept out of the schema so YAML cannot set it and model_dump() omits it.
    _source_path: Path | None = PrivateAttr(default=None)

    @property
    def source_path(self) -> Path | None:
        """Return the file this config was loaded from.

        Purpose:
            Let the environment record where its settings came from, even when a caller loads the config and passes the object in.

        Usage:
            Read through the EpisodeConfig.source_path property. Editing fields after loading keeps the path.

        Args:
            none

        Returns:
            Absolute path of the YAML file read by from_yaml, or None when the config was built in code.

        Side effects:
            none
        """
        return self._source_path

    @classmethod
    def from_yaml(cls, path: Path | str) -> EpisodeConfig:
        """Load an episode YAML file into an EpisodeConfig.

        Purpose:
            Parse the episode file that play and tests use for runtime settings.

        Usage:
            Call from load_config, or directly when a test names an episode file.

        Args:
            path: Episode YAML path.

        Returns:
            Validated EpisodeConfig whose source_path is the absolute path of that file.

        Raises:
            OSError: If the file cannot be read.
            yaml.YAMLError: If the file is not valid YAML.
            ValidationError: If the parsed mapping does not match EpisodeConfig, including a missing locale.path.

        Side effects:
            Reads the YAML file. Empty or missing YAML becomes an empty mapping. Raises on a missing file, invalid YAML, or a schema mismatch.
        """
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        config = cls.model_validate(data)
        config._source_path = Path(path).resolve()
        return config

    def resolve_task(self, repo_root: Path | None = None) -> TaskConfig | None:
        """Load the task YAML named by this episode, if any.

        Purpose:
            Attach author-owned task text to the episode without putting rewards in the task file.

        Usage:
            Call when constructing or resetting the environment.

        Args:
            repo_root: Repository root used when `task` is a relative path. Defaults to the process cwd.

        Returns:
            Loaded TaskConfig, or None when the episode names no task.

        Raises:
            FileNotFoundError: If `task` is set and the file is missing.

        Side effects:
            Reads the task YAML. Raises FileNotFoundError when the named file is missing.
        """
        if not self.task:
            return None
        root = repo_root or Path.cwd()
        path = Path(self.task)
        if not path.is_file():
            path = root / self.task
        if not path.is_file():
            raise FileNotFoundError(f"Task file not found: {self.task}")
        return TaskConfig.from_yaml(path)

    def to_sim_reset_payload(self) -> dict[str, Any]:
        """Build the reset payload forwarded to Godot or the in-process twin.

        Purpose:
            Send the sim only the fields it needs: budget, rotation, fail-consume flag, locale id, and locale path.

        Usage:
            Call from environment reset. Do not include reward or observation settings.

        Args:
            none

        Returns:
            Dict with max_steps, rotation_degrees, fail_actions_consume_budget, locale_id, and locale_path.

        Side effects:
            none
        """
        return {
            "max_steps": self.max_steps,
            "rotation_degrees": self.rotation_degrees,
            "fail_actions_consume_budget": self.fail_actions_consume_budget,
            "locale_id": self.locale.id,
            "locale_path": self.locale.path,
        }


def load_config(path: Path | str | None = None, repo_root: Path | None = None) -> EpisodeConfig:
    """Load episode config from a path, or from configs/default.yaml under the repo root.

    Purpose:
        Give the environment one loader for the default play episode and for an explicit path.

    Usage:
        Call when constructing PerseidicEnvironment without an already-built EpisodeConfig.

    Args:
        path: Optional episode YAML path. None means configs/default.yaml under repo_root.
        repo_root: Root used to find the default file. Defaults to the process cwd.

    Returns:
        Loaded EpisodeConfig, with source_path set, when the chosen file exists.

    Raises:
        ValidationError: If the chosen file is missing, because EpisodeConfig() has no locale.path default.
        OSError: If an existing file cannot be read.
        yaml.YAMLError: If an existing file is not valid YAML.
        ValidationError: If an existing file does not match EpisodeConfig.

    Side effects:
        Reads the YAML file when it exists. When the chosen file is missing, constructs EpisodeConfig() and lets Pydantic reject the missing locale.path. Can raise YAML or validation errors from from_yaml.
    """
    root = repo_root or Path.cwd()
    cfg_path = Path(path) if path else root / "configs" / "default.yaml"
    if not cfg_path.is_file():
        return EpisodeConfig()
    return EpisodeConfig.from_yaml(cfg_path)
