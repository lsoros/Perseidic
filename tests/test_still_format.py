"""Offline tests for JPEG still conversion, the size cap, format validation, and frame fields.

Images and packs are synthetic and Mapillary calls are stubbed.
"""

from __future__ import annotations

import base64
import io
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from perseidic.agent_obs import build_observation, frame_b64_to_glyph
from perseidic.config import EpisodeConfig
from perseidic.locale_fetch import pipeline, stills
from perseidic.locale_fetch.attribution import write_attribution
from perseidic.locale_fetch.bbox import parse_bbox
from perseidic.locale_fetch.constants import FACING_KEYS, FACINGS
from perseidic.locale_fetch.errors import FetchError
from perseidic.locale_fetch.fetch_config import resolve_still_max_size
from perseidic.locale_fetch.io_pack import read_json, write_json
from perseidic.locale_fetch.pose import still_relpath
from perseidic.locale_fetch.validate import validate_pack
from perseidic.protocol import RawSimResult, SimResponse, frame_format_for
from perseidic.sim.godot_bridge import GodotBridgeError, GodotBridgeSim
from perseidic.sim.inprocess import InProcessStillGraphSim

EXAMPLE_CONFIG = Path(__file__).resolve().parents[1] / "configs" / "fetch_locale.example.yaml"
BBOX = "-0.01,-0.01,0.01,0.01"
EXIF_ORIENTATION = 0x0112
EXIF_ROTATE_90 = 6  # stored pixels must turn 90 degrees clockwise for display


def _image(size=(40, 20), fmt="JPEG", orientation=None) -> bytes:
    """Encode a small synthetic image.

    Purpose:
        Give conversion and validation tests real image bytes.

    Usage:
        Pass an orientation to mimic a camera that stored its rotation in metadata.

    Args:
        size: (width, height) in pixels.
        fmt: Pillow format name.
        orientation: EXIF orientation value, or None for no metadata.

    Returns:
        Encoded image bytes.

    Side effects:
        none
    """
    buf = io.BytesIO()
    extra = {}
    if orientation is not None:
        exif = Image.Exif()
        exif[EXIF_ORIENTATION] = orientation
        extra["exif"] = exif.tobytes()
    Image.new("RGB", size, (90, 120, 150)).save(buf, format=fmt, **extra)
    return buf.getvalue()


def _pack(root: Path, suffix: str = ".jpg", fmt: str = "JPEG") -> Path:
    """Write a complete two-node pack that passes validation.

    Purpose:
        Give validation, refetch, and playback tests a known pack.

    Usage:
        Use suffix .png with fmt PNG for an older pack. Mismatch them to build an invalid one.

    Args:
        root: Directory to fill.
        suffix: Still file suffix.
        fmt: Pillow format of the still contents.

    Returns:
        root, for chaining.

    Side effects:
        Writes graph.json, authoring.json, the credits files, and eight stills under root.
    """
    (root / "stills").mkdir(parents=True, exist_ok=True)
    nodes, slots = [], {}
    for node_id, facing, other in (("n00", "0", "n01"), ("n01", "180", "n00")):
        paths = {f: f"stills/{node_id}_{f}{suffix}" for f in FACING_KEYS}
        for f, rel in paths.items():
            (root / rel).write_bytes(_image(fmt=fmt))
            slots[f"{node_id}_{f}"] = {
                "still_path": rel,
                "image_id": str(len(slots) + 1),
                "metadata": {"creator": {"username": "tester"}},
            }
        edges = {f: other if f == facing else None for f in FACING_KEYS}
        nodes.append({"id": node_id, "label": node_id, "edges": edges, "stills": paths})
    write_json(root / "graph.json", {"rotation_degrees": 90, "start": {"node_id": "n00", "facing": 0}, "nodes": nodes})
    write_json(
        root / "authoring.json",
        {
            "bbox": {"cli": list(parse_bbox(BBOX).cli_tuple())},
            "graph_mode": "s3",
            "nodes": [{"id": n["id"], "lat": 0.0, "lon": 0.0} for n in nodes],
            "stills": slots,
        },
    )
    write_attribution(root)
    return root


def _stub_mapillary(monkeypatch) -> list:
    """Replace every Mapillary call used by fetch_stills.

    Purpose:
        Run conversion through fetch_stills offline and observe downloads.

    Usage:
        Call before fetch_stills or _load_raw_still.

    Args:
        monkeypatch: Pytest fixture that undoes the stubs.

    Returns:
        List that collects the thumbnail size requested for each download.

    Side effects:
        Replaces functions in the stills module.
    """
    requested = []
    cands = [{"id": str(f), "lat": 0.0, "lon": 0.0, "heading": float(f), "captured_at": 0} for f in FACINGS]
    monkeypatch.setattr(stills, "load_mapillary_token", lambda: "stub")
    monkeypatch.setattr(stills, "require_mapillary", lambda: SimpleNamespace(set_access_token=lambda token: None))
    monkeypatch.setattr(stills, "collect_candidates", lambda mly, bbox, raw_dir: cands)
    monkeypatch.setattr(stills, "_fresh_download_url", lambda mly, image_id, thumb_size: requested.append(thumb_size) or "stub")
    monkeypatch.setattr(stills, "_download_bytes", lambda url: _image((400, 200)))
    monkeypatch.setattr(stills, "_image_metadata", lambda image_id: {"id": image_id, "creator": {"username": "tester"}})
    return requested


def test_convert_writes_capped_jpeg(tmp_path):
    """Conversion writes a JPEG within the cap and keeps the aspect ratio.

    Purpose:
        Lock the default 1024 px cap and custom caps.

    Usage:
        Run with pytest after changing still conversion.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If the format or size is wrong.

    Side effects:
        Writes a JPEG under tmp_path. Raises AssertionError on a mismatch.
    """
    dest = tmp_path / "stills" / "a.jpg"
    stills.convert_to_jpeg(_image((2048, 1024)), dest)
    with Image.open(dest) as img:
        assert (img.format, img.size) == ("JPEG", (1024, 512))
    stills.convert_to_jpeg(_image((100, 400), "PNG"), dest, 200)
    with Image.open(dest) as img:
        assert (img.format, img.size) == ("JPEG", (50, 200))


def test_convert_does_not_enlarge(tmp_path):
    """An image smaller than the cap keeps its size.

    Purpose:
        Avoid upscaling low-resolution sources.

    Usage:
        Run with pytest after changing the resize step.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If the size changed.

    Side effects:
        Writes a JPEG under tmp_path. Raises AssertionError on a mismatch.
    """
    dest = tmp_path / "a.jpg"
    stills.convert_to_jpeg(_image((64, 48)), dest)
    with Image.open(dest) as img:
        assert img.size == (64, 48)


def test_convert_applies_rotation_and_drops_metadata(tmp_path):
    """EXIF rotation is applied to the pixels before capping, and EXIF is removed.

    Purpose:
        Keep stills upright without carrying camera metadata.

    Usage:
        Run with pytest after changing metadata handling.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If the image is not rotated or metadata remains.

    Side effects:
        Writes a JPEG under tmp_path. Raises AssertionError on a mismatch.
    """
    dest = tmp_path / "a.jpg"
    stills.convert_to_jpeg(_image((400, 200), orientation=EXIF_ROTATE_90), dest, 100)
    with Image.open(dest) as img:
        assert img.size == (50, 100)
        assert len(img.getexif()) == 0


def test_convert_rejects_bad_bytes(tmp_path):
    """Unreadable bytes fail conversion with FetchError.

    Purpose:
        Keep the conversion failure contract.

    Usage:
        Run with pytest after changing conversion error handling.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If the message does not mention JPEG.
        Failed: If an expected exception is not raised.

    Side effects:
        Raises AssertionError or Failed on a mismatch.
    """
    with pytest.raises(FetchError, match="JPEG"):
        stills.convert_to_jpeg(b"not an image", tmp_path / "a.jpg")


def test_max_size_setting_precedence(tmp_path):
    """The size cap comes from the flag, then config, then 1024.

    Purpose:
        Lock precedence and the shipped example value.

    Usage:
        Run with pytest after changing how the cap is resolved.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If the cap comes from the wrong source.

    Side effects:
        Reads the example config and writes a config under tmp_path. Raises AssertionError on a mismatch.
    """
    assert resolve_still_max_size() == 1024
    assert resolve_still_max_size(config_path=EXAMPLE_CONFIG) == 1024
    cfg = tmp_path / "fetch.yaml"
    cfg.write_text("still_max_size_px: 512\n", encoding="utf-8")
    assert resolve_still_max_size(config_path=cfg) == 512
    assert resolve_still_max_size(cli_max_size_px=800, config_path=cfg) == 800


def test_invalid_max_size_is_rejected(tmp_path):
    """Caps that are not positive whole numbers fail.

    Purpose:
        Stop unusable caps before downloading.

    Usage:
        Run with pytest after changing cap validation.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If the error message omits the setting name.
        Failed: If an expected exception is not raised.

    Side effects:
        Writes configs under tmp_path. Raises AssertionError or Failed on a mismatch.
    """
    cfg = tmp_path / "fetch.yaml"
    for bad in ("0", "-1", "10.5", "true", "big"):
        cfg.write_text(f"still_max_size_px: {bad}\n", encoding="utf-8")
        with pytest.raises(FetchError, match="still_max_size_px"):
            resolve_still_max_size(config_path=cfg)
    with pytest.raises(FetchError, match="still_max_size_px"):
        resolve_still_max_size(cli_max_size_px=0)


def test_run_stage_forwards_max_size(tmp_path, monkeypatch):
    """run_stage passes the resolved cap to fetch_stills.

    Purpose:
        Confirm the pipeline wiring for the cap.

    Usage:
        Run with pytest after changing run_stage arguments.

    Args:
        tmp_path: Pytest temp directory.
        monkeypatch: Pytest fixture used to replace network-facing functions.

    Returns:
        none

    Raises:
        AssertionError: If the forwarded cap differs.

    Side effects:
        Stubs fetch_stills. Raises AssertionError on a mismatch.
    """
    seen = []
    monkeypatch.setattr(stills, "fetch_stills", lambda locale_dir, bbox, search, max_size_px: seen.append(max_size_px))
    pipeline.run_stage(
        stage="stills", locale_id="t", locale_dir=tmp_path, bbox_text=BBOX, graph_mode=None,
        lattice_spacing=None, lattice_nodes=None, still_max_size_px=640,
    )
    assert seen == [640]


def test_download_prefers_matching_thumbnail(monkeypatch):
    """Downloads ask for the smallest thumbnail that covers the cap.

    Purpose:
        Avoid full-size downloads for small caps.

    Usage:
        Run with pytest after changing thumbnail choice.

    Args:
        monkeypatch: Pytest fixture used to replace network-facing functions.

    Returns:
        none

    Raises:
        AssertionError: If the wrong size or URL is chosen.

    Side effects:
        Stubs the Mapillary field lookup. Raises AssertionError on a mismatch.
    """
    assert [stills.thumbnail_size_for(n) for n in (200, 256, 800, 1024, 1500, 4000)] == [256, 256, 1024, 1024, 2048, None]
    urls = {"thumb_1024_url": "u1024", "thumb_2048_url": "u2048", "thumb_original_url": "orig"}
    monkeypatch.setattr(stills, "_load_image_fields", lambda image_id, fields: {f: urls[f] for f in fields if f in urls})
    assert stills._fresh_download_url(None, "1", 1024) == "u1024"
    assert stills._fresh_download_url(None, "1", 256) == "u1024"
    assert stills._fresh_download_url(None, "1", None) == "orig"


def test_cache_reuses_only_large_enough_downloads(tmp_path, monkeypatch):
    """A cached thumbnail serves equal or smaller caps only.

    Purpose:
        Keep a raised cap from silently reusing a small download.

    Usage:
        Run with pytest after changing the download cache.

    Args:
        tmp_path: Pytest temp directory.
        monkeypatch: Pytest fixture used to replace network-facing functions.

    Returns:
        none

    Raises:
        AssertionError: If the cache is reused or bypassed wrongly.

    Side effects:
        Writes cache files under tmp_path and stubs Mapillary calls. Raises AssertionError on a mismatch.
    """
    requested = _stub_mapillary(monkeypatch)
    first, _ = stills._load_raw_still(None, tmp_path, "7", 1024)
    assert first.name == "7_1024.jpg"
    assert stills._load_raw_still(None, tmp_path, "7", 200)[0] == first
    assert stills._load_raw_still(None, tmp_path, "7", 2048)[0].name == "7_2048.jpg"
    assert stills._load_raw_still(None, tmp_path, "7", 4000)[0].name == "7.jpg"
    assert requested == [1024, 2048, None]
    (tmp_path / "stills" / "8.jpg").write_bytes(b"legacy")
    assert stills._load_raw_still(None, tmp_path, "8", 1024)[1] == b"legacy"


def test_refetch_moves_png_pack_to_jpeg(tmp_path, monkeypatch):
    """Refetching a PNG pack writes capped JPEGs and keeps curated PNGs.

    Purpose:
        Let older packs be refetched without losing curated stills.

    Usage:
        Run with pytest after changing how fetch_stills writes paths.

    Args:
        tmp_path: Pytest temp directory.
        monkeypatch: Pytest fixture used to replace network-facing functions.

    Returns:
        none

    Raises:
        AssertionError: If paths, sizes, or the recorded cap are wrong.
        FetchError: If the refetched pack fails validation.

    Side effects:
        Writes and refetches a pack under tmp_path and stubs Mapillary calls. Raises AssertionError or FetchError on a mismatch.
    """
    _pack(tmp_path, ".png", "PNG")
    authoring = read_json(tmp_path / "authoring.json")
    authoring["stills"]["n00_0"]["curated"] = True
    authoring["stills"]["n00_0"]["credit"] = {"creator": "tester", "license": "CC0 1.0"}
    write_json(tmp_path / "authoring.json", authoring)
    _stub_mapillary(monkeypatch)
    stills.fetch_stills(tmp_path, parse_bbox(BBOX), max_size_px=100)
    paths = read_json(tmp_path / "graph.json")["nodes"][0]["stills"]
    assert paths["0"] == "stills/n00_0.png"
    assert paths["90"] == still_relpath("n00", 90) == "stills/n00_90.jpg"
    assert read_json(tmp_path / "authoring.json")["still_max_size_px"] == 100
    with Image.open(tmp_path / paths["90"]) as img:
        assert (img.format, img.size) == ("JPEG", (100, 50))
    write_attribution(tmp_path)
    validate_pack(tmp_path)


def test_validate_accepts_jpeg_and_png(tmp_path):
    """Validation accepts JPEG and PNG packs.

    Purpose:
        Keep older PNG packs valid.

    Usage:
        Run with pytest after changing still validation.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If the expected format lookup is wrong.
        FetchError: If a valid pack is rejected.

    Side effects:
        Writes packs under tmp_path. Raises AssertionError or FetchError on a mismatch.
    """
    assert frame_format_for("stills/a.jpeg") == "jpeg"
    validate_pack(_pack(tmp_path / "jpg"))
    validate_pack(_pack(tmp_path / "jpeg", ".jpeg"))
    validate_pack(_pack(tmp_path / "png", ".png", "PNG"))


def test_validate_rejects_bad_formats(tmp_path):
    """Validation rejects other suffixes and contents that disagree with the suffix.

    Purpose:
        Keep frame_format, which trusts the suffix, accurate for fetched packs.

    Usage:
        Run with pytest after changing still validation.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If an error message is unexpected.
        Failed: If an expected exception is not raised.

    Side effects:
        Writes packs under tmp_path. Raises AssertionError or Failed on a mismatch.
    """
    with pytest.raises(FetchError, match="JPEG or PNG"):
        validate_pack(_pack(tmp_path / "gif", ".gif", "GIF"))
    with pytest.raises(FetchError, match="not a JPEG"):
        validate_pack(_pack(tmp_path / "mixed", ".jpg", "PNG"))
    with pytest.raises(FetchError, match="not a PNG"):
        validate_pack(_pack(tmp_path / "mixed2", ".png", "JPEG"))


def test_observation_carries_frame_and_format(tmp_path):
    """RGB observations carry the still bytes and their format.

    Purpose:
        Lock the neutral frame fields for both formats.

    Usage:
        Run with pytest after changing frame fields.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If the bytes or format are wrong.

    Side effects:
        Writes packs under tmp_path and resets the in-process sim. Raises AssertionError on a mismatch.
    """
    for suffix, fmt, name in ((".jpg", "JPEG", "jpeg"), (".png", "PNG", "png")):
        root = _pack(tmp_path / name, suffix, fmt)
        raw = InProcessStillGraphSim(tmp_path).reset({"locale_path": name})
        cfg = EpisodeConfig(locale={"path": name})
        obs = build_observation(cfg, raw, reward=0.0)
        assert obs.frame_format == name
        assert base64.b64decode(obs.frame_base64) == (root / f"stills/n00_0{suffix}").read_bytes()


def test_non_rgb_modes_omit_frame_format(tmp_path):
    """Glyph and structured-only modes send neither frame nor format.

    Purpose:
        Confirm glyph mode decodes JPEG and other modes hide the frame.

    Usage:
        Run with pytest after changing observation filtering.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If a frame field leaks or the glyph is empty.

    Side effects:
        Writes a pack under tmp_path and resets the in-process sim. Raises AssertionError on a mismatch.
    """
    _pack(tmp_path / "pack")
    raw = InProcessStillGraphSim(tmp_path).reset({"locale_path": "pack"})
    assert frame_b64_to_glyph(raw.frame_base64)
    for mode in ("glyph", "structured_only"):
        obs = build_observation(EpisodeConfig(locale={"path": "pack"}, observation_mode=mode), raw, reward=0.0)
        assert (obs.frame_base64, obs.frame_format) == ("", "")


def test_frame_format_from_godot_payload():
    """Godot payloads get frame_format from frame_ref.

    Purpose:
        Keep both backends consistent.

    Usage:
        Run with pytest after changing how frame_format is derived.

    Args:
        none

    Returns:
        none

    Raises:
        AssertionError: If the derived or explicit format is wrong.

    Side effects:
        Raises AssertionError on a mismatch.
    """
    resp = SimResponse.model_validate({"id": 1, "payload": {"budget_remaining": 1, "frame_base64": "eA==", "frame_ref": "stills/a.JPG"}})
    assert resp.payload.frame_format == "jpeg"
    assert RawSimResult(budget_remaining=1).frame_format == ""
    assert RawSimResult(budget_remaining=1, frame_ref="a.webp").frame_format == ""
    assert RawSimResult(budget_remaining=1, frame_ref="a.png", frame_format="jpeg").frame_format == "jpeg"


def test_bridge_rejects_retired_frame_field(tmp_path, monkeypatch):
    """The bridge fails clearly on a Godot process that sends the old field.

    Purpose:
        Prevent silently empty frames from a stale Godot process.

    Usage:
        Run with pytest after changing the bridge response handling.

    Args:
        tmp_path: Pytest temp directory.
        monkeypatch: Pytest fixture used to replace network-facing functions.

    Returns:
        none

    Raises:
        AssertionError: If the error message is unexpected.
        Failed: If an expected exception is not raised.

    Side effects:
        Stubs the bridge transport. Raises AssertionError or Failed on a mismatch.
    """
    bridge = GodotBridgeSim(host="127.0.0.1", port=1, repo_root=tmp_path, project_dir=".")
    bridge._sock = object()
    monkeypatch.setattr(bridge, "_send", lambda obj: None)
    monkeypatch.setattr(bridge, "_recv", lambda: {"id": 1, "payload": {"budget_remaining": 1, "frame_png_base64": ""}})
    with pytest.raises(GodotBridgeError, match="Restart"):
        bridge._rpc("reset", {})
