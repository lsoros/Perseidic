"""Shared pytest fixtures that keep test output out of the repository.

Pytest loads this file automatically for every test under tests/.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Iterator

import pytest

from perseidic import environment
from perseidic.episode_log import EpisodeLogger

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def isolated_log_dir() -> Iterator[Path]:
    """Redirect episode output aimed at the repository into a per-test temp directory.

    Purpose:
        Stop any in-process test, including server tests, from writing logs or albums inside the repository.

    Usage:
        Applied to every test automatically. Request it by name to inspect the redirected files. The Docker test runs in another process and isolates its own logs.

    Args:
        none

    Yields:
        Temp directory that receives redirected logs and albums.

    Side effects:
        Creates the temp directory and replaces the EpisodeLogger used by perseidic.environment for the test. Afterward restores it, closes every logger created during the test, and deletes the temp directory.
    """
    created: list[EpisodeLogger] = []
    with tempfile.TemporaryDirectory(prefix="perseidic-test-logs-", ignore_cleanup_errors=True) as tmp:
        temp_dir = Path(tmp).resolve()

        def make_logger(log_dir: Path, enabled: bool = True) -> EpisodeLogger:
            """Build an EpisodeLogger that cannot write inside the repository.

            Purpose:
                Move output bound for the repository to temp_dir while leaving other directories, such as tmp_path, alone.

            Usage:
                Stands in for the EpisodeLogger constructor in perseidic.environment during one test.

            Args:
                log_dir: Directory the environment asked for.
                enabled: Whether JSONL writes are enabled.

            Returns:
                Logger writing to temp_dir when log_dir is inside the repository, otherwise to log_dir.

            Side effects:
                Adds the logger to the list closed after the test.
            """
            target = temp_dir if Path(log_dir).resolve().is_relative_to(REPO_ROOT) else log_dir
            logger = EpisodeLogger(target, enabled=enabled)
            created.append(logger)
            return logger

        # A private patcher, so a test that calls monkeypatch.undo() keeps this isolation.
        with pytest.MonkeyPatch.context() as patcher:
            patcher.setattr(environment, "EpisodeLogger", make_logger)
            try:
                yield temp_dir
            finally:
                # Windows cannot delete files that are still open.
                for logger in created:
                    logger.close()
