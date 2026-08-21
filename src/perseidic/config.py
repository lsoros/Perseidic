"""Episode configuration loaded from YAML."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field

RewardScheme = Literal[
    "none",
    "neg_failed_actions",
    "photos_taken",
    "photos_submitted",
]
ObservationMode = Literal["rgb", "glyph", "structured_only"]
SimBackend = Literal["inprocess", "godot"]


class GodotSimConfig(BaseModel):
    host: str = "127.0.0.1"
    port: int = 8765
    auto_launch: bool = False
    project_dir: str = "godot/perseidic_sim"


class SimConfig(BaseModel):
    backend: SimBackend = "inprocess"
    godot: GodotSimConfig = Field(default_factory=GodotSimConfig)


class LocaleConfig(BaseModel):
    id: str = "bushwick"
    path: str = "data/locales/bushwick"


class LoggingConfig(BaseModel):
    dir: str = "logs"
    write_episode_jsonl: bool = True


class EpisodeConfig(BaseModel):
    max_steps: int = 120
    rotation_degrees: int = 90
    fail_actions_consume_budget: bool = True
    reward_scheme: RewardScheme = "none"
    observation_mode: ObservationMode = "rgb"
    expose_step_errors: bool = False
    mode_preamble_version: str = "v0.5"
    sim: SimConfig = Field(default_factory=SimConfig)
    locale: LocaleConfig = Field(default_factory=LocaleConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)

    @classmethod
    def from_yaml(cls, path: Path | str) -> EpisodeConfig:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        return cls.model_validate(data)

    def to_sim_reset_payload(self) -> dict[str, Any]:
        """Subset forwarded to the sim on reset (Godot / in-process)."""
        return {
            "max_steps": self.max_steps,
            "rotation_degrees": self.rotation_degrees,
            "fail_actions_consume_budget": self.fail_actions_consume_budget,
            "locale_id": self.locale.id,
            "locale_path": self.locale.path,
        }


def load_config(path: Path | str | None = None, repo_root: Path | None = None) -> EpisodeConfig:
    root = repo_root or Path.cwd()
    cfg_path = Path(path) if path else root / "configs" / "default.yaml"
    if not cfg_path.is_file():
        return EpisodeConfig()
    return EpisodeConfig.from_yaml(cfg_path)
