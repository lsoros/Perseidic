"""Run one in-process episode with a registered agent on the default play pack.

The runner loads `configs/default.yaml`, forces the in-process backend, and
prints the submitted album and where the album JSON was saved.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Allow `python scripts/run_episode.py` from the repo root without an editable install.
_REPO_ROOT = Path(__file__).resolve().parents[1]
_SRC = _REPO_ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from perseidic.agents import EpisodeResult, create_policy, policy_names, run_episode
from perseidic.config import load_config
from perseidic.environment import PerseidicEnvironment


def format_report(result: EpisodeResult) -> str:
    """Describe a finished episode as plain text.

    Purpose:
        Show which photos the agent submitted and where the album was saved.

    Usage:
        Call from `main` with the result of run_episode.

    Args:
        result: Outcome of the finished episode.

    Returns:
        Multi-line report with steps, end reason, reward, each photo's details, and the album path.

    Side effects:
        none
    """
    album = result.album
    lines = [
        f"steps: {album.steps}",
        f"end reason: {album.end_reason}",
        f"reward: {album.reward}",
    ]
    if album.photos:
        lines.append("photos:")
        for photo in album.photos:
            lines.append(f"  slot {photo.slot}: {photo.caption}")
            lines.append(f"    node: {photo.node_id}, facing: {photo.facing}, step taken: {photo.step_taken}")
            if photo.image is None:
                lines.append("    image: none")
            else:
                lines.append(f"    image: {photo.image.path}")
                lines.append(f"    sha256: {photo.image.sha256}")
    else:
        lines.append("photos: none")
    path = result.album_path
    lines.append(f"album: {path if path is not None else 'not saved (logging.export_album is off)'}")
    return "\n".join(lines)


def main() -> None:
    """Parse flags, run one episode, and print its album report.

    Purpose:
        Give a one-command way to try a registered agent on the default episode.

    Usage:
        Run as `python scripts/run_episode.py --agent NAME` after activating the virtualenv. No server is needed.

    Args:
        none

    Returns:
        none

    Raises:
        SystemExit: If arguments are invalid or help was requested.
        ValidationError: If default.yaml or the task file does not match its schema.
        yaml.YAMLError: If default.yaml or the task file is not valid YAML.
        OSError: If a config, task, pack, log, or album file cannot be read or written, including MissingStillError.
        ValueError: If graph.json is invalid.
        KeyError: If graph.json lacks a required key or node.

    Side effects:
        Loads default.yaml and plays one episode, writing the log and album JSON that config enables. Prints the report. Raises on invalid arguments or a failed episode.
    """
    parser = argparse.ArgumentParser(description="Run one in-process Perseidic episode.")
    parser.add_argument("--agent", choices=policy_names(), required=True, help="Registered agent to run.")
    parser.add_argument("--seed", type=int, default=None, help="Seed for a repeatable episode.")
    args = parser.parse_args()

    config = load_config(repo_root=_REPO_ROOT)
    config.sim.backend = "inprocess"
    env = PerseidicEnvironment(config=config, repo_root=_REPO_ROOT)
    print(format_report(run_episode(env, create_policy(args.agent), seed=args.seed)))


if __name__ == "__main__":
    main()
