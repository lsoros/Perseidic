"""Episode JSONL logging (full fidelity for humans / eval).

The environment writes reset, step, and episode_end records here when logging is enabled.
Images appear as pointers, and frame bytes are included only when configured.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from perseidic.protocol import RawSimResult


def episode_stem(episode_id: str) -> str:
    """Build the shared file stem for one episode's output files.

    Purpose:
        Give an episode's JSONL log and album JSON matching names.

    Usage:
        Call once at reset and reuse the result for every output file.

    Args:
        episode_id: Episode identifier.

    Returns:
        `<UTC timestamp>_<episode_id>`.

    Side effects:
        Reads the system clock.
    """
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"{stamp}_{episode_id}"


def raw_for_log(raw: RawSimResult, embed_frames: bool) -> dict[str, Any]:
    """Serialize a raw sim result for a JSONL record.

    Purpose:
        Keep logs small by leaving out frame bytes unless they were requested.

    Usage:
        Call when building reset and step log records.

    Args:
        raw: Full sim result.
        embed_frames: True keeps frame_base64 in the output.

    Returns:
        Dict of the raw result, without frame_base64 when embed_frames is false.

    Side effects:
        none
    """
    return raw.model_dump(exclude=None if embed_frames else {"frame_base64"})


class EpisodeLogger:
    """Append-only JSONL writer for one episode at a time."""

    def __init__(self, log_dir: Path, enabled: bool = True) -> None:
        """Remember the log directory and whether writes are enabled.

        Purpose:
            Create a logger that stays idle until start() opens a file.

        Usage:
            Construct from PerseidicEnvironment.__init__.

        Args:
            log_dir: Directory for JSONL files. Created on start when enabled.
            enabled: When false, start, write, and close do nothing.

        Returns:
            none

        Side effects:
            none
        """
        self.enabled = enabled
        self.log_dir = log_dir
        self._path: Optional[Path] = None
        self._fh = None

    def start(self, episode_id: str, config_dump: dict[str, Any], stem: Optional[str] = None) -> None:
        """Open a new JSONL file and write the episode_start record.

        Purpose:
            Begin a full-fidelity log for one episode.

        Usage:
            Call from environment reset after the sim has started.

        Args:
            episode_id: Episode identifier stored on the start record.
            config_dump: Episode config dict stored on the start record.
            stem: Optional file name without .jsonl. None builds one with episode_stem.

        Returns:
            none

        Side effects:
            When enabled, creates log_dir, opens a new JSONL file, and writes episode_start. When disabled, does nothing.
        """
        if not self.enabled:
            return
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self._path = self.log_dir / f"{stem or episode_stem(episode_id)}.jsonl"
        self._fh = self._path.open("w", encoding="utf-8")
        self.write(
            {
                "type": "episode_start",
                "episode_id": episode_id,
                "config": config_dump,
            }
        )

    def write(self, record: dict[str, Any]) -> None:
        """Append one JSON object as a line and flush.

        Purpose:
            Record a reset, step, or episode_end event with full fidelity.

        Usage:
            Call after start. Writes are ignored when logging is disabled or the file is closed.

        Args:
            record: JSON-serializable mapping. Non-JSON values are converted with str.

        Returns:
            none

        Side effects:
            Writes and flushes one line when a file is open. Otherwise does nothing.
        """
        if not self.enabled or self._fh is None:
            return
        self._fh.write(json.dumps(record, default=str) + "\n")
        self._fh.flush()

    @property
    def path(self) -> Optional[Path]:
        """Return the current JSONL path, if start has opened one.

        Purpose:
            Let tests and callers find the log file for this episode.

        Usage:
            Read after start. None before start or after a disabled start.

        Args:
            none

        Returns:
            Path of the open or last-started file, or None.

        Side effects:
            none
        """
        return self._path

    def close(self) -> None:
        """Close the JSONL file if it is open.

        Purpose:
            Finish the episode log and release the file handle.

        Usage:
            Call from environment close, and when an episode ends.

        Args:
            none

        Returns:
            none

        Side effects:
            Closes the file handle and sets it to None. The path value is kept.
        """
        if self._fh is not None:
            self._fh.close()
            self._fh = None
