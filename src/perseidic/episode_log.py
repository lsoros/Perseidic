"""Episode JSONL logging (full fidelity for humans / eval)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


class EpisodeLogger:
    def __init__(self, log_dir: Path, enabled: bool = True) -> None:
        self.enabled = enabled
        self.log_dir = log_dir
        self._path: Optional[Path] = None
        self._fh = None

    def start(self, episode_id: str, config_dump: dict[str, Any]) -> None:
        if not self.enabled:
            return
        self.log_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self._path = self.log_dir / f"{stamp}_{episode_id}.jsonl"
        self._fh = self._path.open("w", encoding="utf-8")
        self.write(
            {
                "type": "episode_start",
                "episode_id": episode_id,
                "config": config_dump,
            }
        )

    def write(self, record: dict[str, Any]) -> None:
        if not self.enabled or self._fh is None:
            return
        self._fh.write(json.dumps(record, default=str) + "\n")
        self._fh.flush()

    @property
    def path(self) -> Optional[Path]:
        return self._path

    def close(self) -> None:
        if self._fh is not None:
            self._fh.close()
            self._fh = None
