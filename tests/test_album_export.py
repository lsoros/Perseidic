"""Unit tests for image pointers in logs and environment-owned album export.

Each test builds a tiny two-node locale pack in a temp directory, so no real pack is needed.
"""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path

from perseidic.album import read_album
from perseidic.config import EpisodeConfig, LoggingConfig
from perseidic.environment import PerseidicEnvironment
from perseidic.models import PerseidicAction
from perseidic.sim.godot_bridge import GodotBridgeSim


def _sha(data: bytes) -> str:
    """Return the hex SHA-256 of data.

    Purpose:
        Compute expected checksums independently of the code under test.

    Usage:
        Call in assertions about image pointers.

    Args:
        data: Bytes to hash.

    Returns:
        Lowercase hex digest.

    Side effects:
        none
    """
    return hashlib.sha256(data).hexdigest()


def _env(root: Path, backend: str = "inprocess", **kwargs) -> PerseidicEnvironment:
    """Build a synthetic pack under root and an environment that plays it.

    Purpose:
        Give each test a known graph: node a links north to node b, and each still holds its own name as bytes.

    Usage:
        Call once per test with tmp_path as root.

    Args:
        root: Temp directory used as the repo root.
        backend: inprocess or godot.
        kwargs: Extra EpisodeConfig fields. logging defaults to album export off.

    Returns:
        Environment that has not been reset.

    Side effects:
        Writes graph.json and eight still files under root/pack.
    """
    (root / "pack" / "stills").mkdir(parents=True)
    nodes = []
    for node_id, edges in (("a", {"0": "b"}), ("b", {"180": "a"})):
        stills = {}
        for facing in ("0", "90", "180", "270"):
            rel = f"stills/{node_id}_{facing}.png"
            (root / "pack" / rel).write_bytes(rel.encode())
            stills[facing] = rel
        nodes.append({"id": node_id, "edges": edges, "stills": stills})
    graph = {"start": {"node_id": "a", "facing": 0}, "nodes": nodes}
    (root / "pack" / "graph.json").write_text(json.dumps(graph), encoding="utf-8")
    kwargs.setdefault("logging", {"dir": "out", "export_album": False})
    cfg = EpisodeConfig(
        sim={"backend": backend},
        locale={"id": "synthetic", "path": "pack"},
        **kwargs,
    )
    return PerseidicEnvironment(config=cfg, repo_root=root)


def _log_rows(env: PerseidicEnvironment) -> list[dict]:
    """Read the JSONL records of the environment's current episode.

    Purpose:
        Let tests inspect what was logged.

    Usage:
        Call after reset with logging on.

    Args:
        env: Environment whose log to read.

    Returns:
        Parsed records in file order.

    Raises:
        AttributeError: If logging is off and there is no log path.

    Side effects:
        Reads the log file. Raises AttributeError when there is no log path.
    """
    return [json.loads(line) for line in env._logger.path.read_text(encoding="utf-8").splitlines()]


def test_logging_defaults():
    """Frames are off and album export is on by default.

    Purpose:
        Lock the default logging switches.

    Usage:
        Run with pytest.

    Args:
        none

    Returns:
        none

    Raises:
        AssertionError: If a default differs.

    Side effects:
        Raises AssertionError on a mismatch.
    """
    cfg = LoggingConfig()
    assert cfg.embed_frames is False
    assert cfg.export_album is True


def test_log_records_pointer_without_frame(tmp_path):
    """Reset and step records carry a checksummed pointer and no frame bytes.

    Purpose:
        Lock the default log contents for images.

    Usage:
        Run with pytest.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If a pointer is wrong or frame bytes were logged.

    Side effects:
        Writes a pack and a log under tmp_path. Raises AssertionError on a mismatch.
    """
    env = _env(tmp_path)
    env.reset()
    env.step(PerseidicAction(name="move_forward"))
    rows = {row["type"]: row for row in _log_rows(env)}
    env.close()
    assert rows["reset"]["image"] == {"path": "pack/stills/a_0.png", "sha256": _sha(b"stills/a_0.png")}
    assert rows["step"]["image"] == {"path": "pack/stills/b_0.png", "sha256": _sha(b"stills/b_0.png")}
    assert "frame_base64" not in rows["reset"]["raw"]
    assert "frame_base64" not in rows["step"]["raw"]


def test_log_embeds_frames_when_enabled(tmp_path):
    """embed_frames keeps frame bytes beside the pointer.

    Purpose:
        Lock the opt-in frame embedding.

    Usage:
        Run with pytest.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If the embedded frame or pointer is missing.

    Side effects:
        Writes a pack and a log under tmp_path. Raises AssertionError on a mismatch.
    """
    env = _env(tmp_path, logging={"dir": "out", "embed_frames": True, "export_album": False})
    env.reset()
    env.step(PerseidicAction(name="rotate_right"))
    rows = [row for row in _log_rows(env) if row["type"] in ("reset", "step")]
    env.close()
    assert len(rows) == 2
    for row in rows:
        frame = base64.b64decode(row["raw"]["frame_base64"])
        assert row["raw"]["frame_format"] == "png"
        assert _sha(frame) == row["image"]["sha256"]


def test_album_export_records_surviving_photos(tmp_path):
    """The exported album lists surviving photos with pose, step, and pointer.

    Purpose:
        Lock the album JSON contents, including a reused slot after a delete.

    Usage:
        Run with pytest. Enables export inside tmp_path.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If the album file or its contents are wrong.

    Side effects:
        Writes a pack and an album under tmp_path. Raises AssertionError on a mismatch.
    """
    env = _env(
        tmp_path,
        reward_scheme="captioned_photos_submitted",
        logging={"dir": "out", "write_episode_jsonl": False, "export_album": True},
    )
    env.reset(episode_id="ep1")
    env.step(PerseidicAction(name="take_photo", caption="gone"))
    env.step(PerseidicAction(name="move_forward"))
    env.step(PerseidicAction(name="take_photo", caption="kept"))
    env.step(PerseidicAction(name="delete_photo", slot=0))
    env.step(PerseidicAction(name="rotate_right"))
    env.step(PerseidicAction(name="take_photo", caption="again"))
    assert env.album is None and env.album_path is None
    env.step(PerseidicAction(name="submit"))
    path = env.album_path
    env.step(PerseidicAction(name="rotate_left"))
    env.close()

    assert path is not None and path.name.endswith("_ep1.album.json")
    assert [p.name for p in (tmp_path / "out").iterdir()] == [path.name]
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["episode_id"] == "ep1"
    assert data["locale_path"] == "pack"
    assert data["end_reason"] == "submitted"
    assert data["steps"] == 7
    assert data["reward"] == 2.0
    assert data["photos"] == [
        {
            "slot": 0,
            "caption": "again",
            "node_id": "b",
            "facing": 90,
            "step_taken": 6,
            "image": {"path": "pack/stills/b_90.png", "sha256": _sha(b"stills/b_90.png")},
        },
        {
            "slot": 1,
            "caption": "kept",
            "node_id": "b",
            "facing": 0,
            "step_taken": 3,
            "image": {"path": "pack/stills/b_0.png", "sha256": _sha(b"stills/b_0.png")},
        },
    ]


def test_album_auto_submit_and_total_reward(tmp_path):
    """Budget exhaustion is recorded as auto_submit with the summed reward.

    Purpose:
        Lock the end reason and reward for per-step reward schemes.

    Usage:
        Run with pytest. Enables export inside tmp_path.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If the end reason, steps, or reward is wrong.

    Side effects:
        Writes a pack, log, and album under tmp_path. Raises AssertionError on a mismatch.
    """
    env = _env(
        tmp_path,
        max_steps=3,
        reward_scheme="photos_taken",
        logging={"dir": "out", "export_album": True},
    )
    env.reset()
    env.step(PerseidicAction(name="take_photo", caption="one"))
    env.step(PerseidicAction(name="take_photo", caption="two"))
    env.step(PerseidicAction(name="rotate_right"))
    record = read_album(env.album_path)
    assert env.album_path.name == env._logger.path.name.replace(".jsonl", ".album.json")
    env.close()
    assert record.end_reason == "auto_submit"
    assert record.steps == 3
    assert record.reward == 2.0


def test_album_export_off_writes_nothing(tmp_path):
    """With export off, the album stays in memory only and reset clears it.

    Purpose:
        Lock the off switch.

    Usage:
        Run with pytest.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If a file was written or the in-memory album is wrong.

    Side effects:
        Writes a pack under tmp_path. Raises AssertionError on a mismatch.
    """
    env = _env(tmp_path, logging={"dir": "out", "write_episode_jsonl": False, "export_album": False})
    env.reset()
    env.step(PerseidicAction(name="submit"))
    assert env.album is not None and env.album.photos == []
    assert env.album_path is None
    assert not (tmp_path / "out").exists()
    env.reset()
    assert env.album is None
    env.close()


def test_observation_hides_album_details(tmp_path):
    """The agent observation carries no image path, checksum, or capture step.

    Purpose:
        Lock that album export leaves the observation filtered.

    Usage:
        Run with pytest.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If review-only details appear in the observation.

    Side effects:
        Writes a pack and a log under tmp_path. Raises AssertionError on a mismatch.
    """
    env = _env(tmp_path, observation_mode="structured_only")
    env.reset()
    env.step(PerseidicAction(name="take_photo", caption="c"))
    obs = env.step(PerseidicAction(name="submit"))
    env.close()
    assert set(obs.status.captions[0].model_dump()) == {"slot", "caption"}
    dumped = obs.model_dump_json()
    for hidden in ("stills/a_0.png", _sha(b"stills/a_0.png"), "step_taken", "frame_ref", "image_ref"):
        assert hidden not in dumped


def test_album_export_through_godot_bridge(tmp_path, monkeypatch):
    """Godot-shaped RPC payloads produce the same album record.

    Purpose:
        Lock that export reads album_slots and frame_ref, because Godot submit events carry no album.

    Usage:
        Run with pytest. The bridge transport is stubbed, so Godot is not started.

    Args:
        tmp_path: Pytest temp directory.
        monkeypatch: Pytest fixture used to stub the bridge transport.

    Returns:
        none

    Raises:
        AssertionError: If the exported album is wrong.

    Side effects:
        Patches GodotBridgeSim for this test. Writes a pack, log, and album under tmp_path. Raises AssertionError on a mismatch.
    """
    frame = base64.b64encode(b"stills/a_90.png").decode()
    slot = {
        "caption": "from godot",
        "image_ref": "stills/a_90.png",
        "node_id": "a",
        "facing": 90,
        "step_taken": 1,
    }
    base = {
        "budget_remaining": 10,
        "pose_node_id": "a",
        "pose_facing": 90,
        "frame_base64": frame,
        "frame_ref": "stills/a_90.png",
    }
    payloads = iter(
        [
            {**base, "album_slots": [None] * 5},
            {**base, "album_slots": [slot] + [None] * 4, "events": [{"type": "photo_taken", "slot": 0}]},
            {**base, "album_slots": [slot] + [None] * 4, "done": True, "events": [{"type": "submitted"}]},
        ]
    )
    monkeypatch.setattr(GodotBridgeSim, "_ensure_connected", lambda self: setattr(self, "_sock", object()))
    monkeypatch.setattr(GodotBridgeSim, "_send", lambda self, obj: None)
    monkeypatch.setattr(GodotBridgeSim, "_recv", lambda self: {"id": 1, "ok": True, "payload": next(payloads)})
    monkeypatch.setattr(GodotBridgeSim, "close", lambda self: None)

    env = _env(tmp_path, backend="godot", logging={"dir": "out", "export_album": True})
    env.reset()
    env.step(PerseidicAction(name="take_photo", caption="from godot"))
    env.step(PerseidicAction(name="submit"))
    record = read_album(env.album_path)
    rows = _log_rows(env)
    env.close()

    assert rows[1]["image"]["path"] == "pack/stills/a_90.png"
    assert record.end_reason == "submitted"
    photo = record.photos[0]
    assert (photo.slot, photo.caption, photo.node_id, photo.facing, photo.step_taken) == (0, "from godot", "a", 90, 1)
    assert photo.image.path == "pack/stills/a_90.png"
    assert photo.image.sha256 == _sha(b"stills/a_90.png")


def test_config_path_records_loaded_file(tmp_path):
    """state.config_path and the end log name the loaded YAML file, or null.

    Purpose:
        Lock that the recorded config path is the file actually read.

    Usage:
        Run with pytest. Uses tmp_path as the repo root.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If a recorded path is wrong.

    Side effects:
        Writes a pack, two config files, and logs under tmp_path. Raises AssertionError on a mismatch.
    """
    built = _env(tmp_path)
    built.reset()
    built.step(PerseidicAction(name="submit"))
    assert built.state.config_path is None
    assert _log_rows(built)[-1]["state"]["config_path"] is None
    built.close()

    text = json.dumps(built.config.model_dump())  # JSON is valid YAML
    (tmp_path / "configs").mkdir()
    default_file = tmp_path / "configs" / "default.yaml"
    custom_file = tmp_path / "custom.yaml"
    default_file.write_text(text, encoding="utf-8")
    custom_file.write_text(text, encoding="utf-8")

    cases = [
        (PerseidicEnvironment(repo_root=tmp_path), default_file),
        (PerseidicEnvironment(config_path=custom_file, repo_root=tmp_path), custom_file),
        (PerseidicEnvironment(config=EpisodeConfig.from_yaml(custom_file), repo_root=tmp_path), custom_file),
    ]
    for env, expected in cases:
        env.reset()
        env.step(PerseidicAction(name="submit"))
        assert env.state.config_path == str(expected.resolve())
        assert _log_rows(env)[-1]["state"]["config_path"] == str(expected.resolve())
        env.close()
