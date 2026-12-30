"""Offline tests for ring-based still selection and its settings.

Candidates are synthetic and Mapillary calls are stubbed, so no token, network, or fetch extra is needed.
"""

from __future__ import annotations

import io
import math
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from perseidic.locale_fetch import pipeline, stills
from perseidic.locale_fetch.bbox import parse_bbox
from perseidic.locale_fetch.constants import FACINGS
from perseidic.locale_fetch.errors import FetchError
from perseidic.locale_fetch.fetch_config import StillSearch, resolve_still_search
from perseidic.locale_fetch.geo import EARTH_RADIUS_M, great_circle_m
from perseidic.locale_fetch.io_pack import read_json, write_json

EXAMPLE_CONFIG = Path(__file__).resolve().parents[1] / "configs" / "fetch_locale.example.yaml"
BBOX = "-0.01,-0.01,0.01,0.01"


def _cand(image_id: str, meters: float, heading: float = 0.0, captured_at: int = 0) -> dict:
    """Build a synthetic candidate due north of the origin.

    Purpose:
        Place test images at a known distance from a pose at latitude 0, longitude 0.

    Usage:
        Use with _pick or with a pose at the origin.

    Args:
        image_id: Candidate id.
        meters: Distance north of the origin in meters.
        heading: Camera heading in degrees clockwise from north.
        captured_at: Capture time; larger is newer.

    Returns:
        Candidate record in the shape rank_slot_candidates reads.

    Side effects:
        none
    """
    return {
        "id": image_id,
        "lat": math.degrees(meters / EARTH_RADIUS_M),
        "lon": 0.0,
        "heading": heading,
        "captured_at": captured_at,
    }


def _pick(candidates, used=(), search=StillSearch()):
    """Rank candidates for a north-facing pose at the origin.

    Purpose:
        Keep each selection test down to the candidates and the expected winner.

    Usage:
        Call with candidates from _cand.

    Args:
        candidates: Candidate records.
        used: Ids treated as already assigned.
        search: Ring width and limit.

    Returns:
        (winning id or None, whether the winner was reused).

    Side effects:
        none
    """
    winner, reused = stills.rank_slot_candidates(candidates, 0.0, 0.0, 0, set(used), search)
    return (winner["id"] if winner else None), reused


def _config(root: Path, text: str) -> Path:
    """Write a fetch config file.

    Purpose:
        Give settings tests a config on disk.

    Usage:
        Call before resolving settings. A second call in the same test replaces the file.

    Args:
        root: Directory to write into.
        text: YAML content.

    Returns:
        Path of the written file.

    Side effects:
        Writes fetch.yaml under root.
    """
    path = root / "fetch.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def _stub_fetch(root: Path, monkeypatch, candidates: list[dict]) -> None:
    """Write a one-node pack at the origin and stub every Mapillary call.

    Purpose:
        Let fetch_stills run end to end without a token or network.

    Usage:
        Call before fetch_stills. The pack's bbox is BBOX.

    Args:
        root: Directory used as the pack.
        monkeypatch: Pytest fixture that undoes the stubs.
        candidates: Candidates the stubbed search returns.

    Returns:
        none

    Side effects:
        Writes graph.json and authoring.json under root and replaces functions in the stills module.
    """
    write_json(root / "graph.json", {"nodes": [{"id": "n00"}]})
    write_json(
        root / "authoring.json",
        {"bbox": {"cli": list(parse_bbox(BBOX).cli_tuple())}, "nodes": [{"id": "n00", "lat": 0.0, "lon": 0.0}]},
    )
    buf = io.BytesIO()
    Image.new("RGB", (2, 2)).save(buf, format="PNG")
    monkeypatch.setattr(stills, "load_mapillary_token", lambda: "stub")
    monkeypatch.setattr(stills, "require_mapillary", lambda: SimpleNamespace(set_access_token=lambda token: None))
    monkeypatch.setattr(stills, "collect_candidates", lambda mly, bbox, raw_dir: candidates)
    monkeypatch.setattr(stills, "_fresh_download_url", lambda mly, image_id, thumb_size: "stub")
    monkeypatch.setattr(stills, "_download_bytes", lambda url: buf.getvalue())
    monkeypatch.setattr(stills, "_image_metadata", lambda image_id: {"id": image_id})


def _run_stills_stage(root: Path, **settings) -> None:
    """Run only the stills stage through the pipeline.

    Purpose:
        Exercise how run_stage resolves and forwards settings.

    Usage:
        Stub stills.fetch_stills first unless the settings are expected to fail.

    Args:
        root: Pack directory passed through.
        settings: Extra keyword arguments for run_stage.

    Returns:
        none

    Raises:
        FetchError: If run_stage rejects the settings.

    Side effects:
        Runs the stills stage. Raises FetchError when run_stage does.
    """
    pipeline.run_stage(
        stage="stills",
        locale_id="test",
        locale_dir=root,
        bbox_text=BBOX,
        graph_mode=None,
        lattice_spacing=None,
        lattice_nodes=None,
        **settings,
    )


def test_nearer_ring_beats_better_heading():
    """A candidate in a nearer ring wins over a better-aimed one farther out.

    Purpose:
        Lock the fix for distant images winning on heading alone.

    Usage:
        Run with pytest after changing the ranking order.

    Args:
        none

    Returns:
        none

    Raises:
        AssertionError: If the farther candidate wins.

    Side effects:
        Raises AssertionError on a mismatch.
    """
    assert _pick([_cand("far", 120, 0), _cand("near", 30, 40)]) == ("near", False)


def test_heading_then_distance_then_recency_inside_ring():
    """Inside one ring, heading decides first, then distance, then recency.

    Purpose:
        Keep the original ranking inside a ring.

    Usage:
        Run with pytest after changing tie-breaking.

    Args:
        none

    Returns:
        none

    Raises:
        AssertionError: If any tie-break picks the wrong candidate.

    Side effects:
        Raises AssertionError on a mismatch.
    """
    assert _pick([_cand("close", 10, 20), _cand("aimed", 40, 5)]) == ("aimed", False)
    assert _pick([_cand("a", 40, 5, 9), _cand("b", 20, 5, 1)]) == ("b", False)
    assert _pick([_cand("a_old", 20, 5, 1), _cand("z_new", 20, 5, 9)]) == ("z_new", False)


def test_search_expands_past_empty_rings():
    """The search moves outward when nearer rings hold nothing suitable.

    Purpose:
        Confirm empty rings and wrong-facing images are skipped.

    Usage:
        Run with pytest after changing how rings are searched.

    Args:
        none

    Returns:
        none

    Raises:
        AssertionError: If the wrong candidate wins.

    Side effects:
        Raises AssertionError on a mismatch.
    """
    cands = [_cand("wrong_way", 10, 90), _cand("third", 130, 30), _cand("fifth", 220, 0)]
    assert _pick(cands) == ("third", False)


def test_max_distance_is_inclusive_limit():
    """Candidates beyond the limit are ignored and one exactly on it is kept.

    Purpose:
        Lock the outer limit of the search.

    Usage:
        Run with pytest after changing the distance cutoff.

    Args:
        none

    Returns:
        none

    Raises:
        AssertionError: If the cutoff is off in either direction.

    Side effects:
        Raises AssertionError on a mismatch.
    """
    assert _pick([_cand("out", 310)]) == (None, False)
    edge = _cand("edge", 200)
    exact = great_circle_m(0.0, 0.0, edge["lat"], edge["lon"])
    assert _pick([edge], search=StillSearch(max_distance_m=exact)) == ("edge", False)
    assert _pick([edge], search=StillSearch(max_distance_m=exact - 1)) == (None, False)


def test_custom_ring_width_changes_winner():
    """A wider ring lets heading decide between candidates that default rings separate.

    Purpose:
        Confirm a custom ring width changes which candidates compete.

    Usage:
        Run with pytest after changing how rings are computed.

    Args:
        none

    Returns:
        none

    Raises:
        AssertionError: If the ring width has no effect.

    Side effects:
        Raises AssertionError on a mismatch.
    """
    cands = [_cand("near", 30, 30), _cand("aimed", 80, 0)]
    assert _pick(cands) == ("near", False)
    assert _pick(cands, search=StillSearch(ring_width_m=100)) == ("aimed", False)


def test_reuse_only_when_no_unused_candidate_in_range():
    """An unused candidate in range beats a nearer used one, and reuse stays inside the limit.

    Purpose:
        Keep the preference for unused images under the new limit.

    Usage:
        Run with pytest after changing reuse handling.

    Args:
        none

    Returns:
        none

    Raises:
        AssertionError: If reuse happens too early or reaches past the limit.

    Side effects:
        Raises AssertionError on a mismatch.
    """
    cands = [_cand("used", 20), _cand("free", 200)]
    assert _pick(cands, used={"used"}) == ("free", False)
    assert _pick(cands, used={"used", "free"}) == ("used", True)
    assert _pick([_cand("used", 20), _cand("out", 400)], used={"used"}) == ("used", True)


def test_default_and_example_config_settings():
    """Defaults are 50 m rings out to 300 m, and the example config matches them.

    Purpose:
        Catch drift between the code defaults and the shipped example.

    Usage:
        Run with pytest after editing defaults or the example config.

    Args:
        none

    Returns:
        none

    Raises:
        AssertionError: If either source differs.

    Side effects:
        Reads configs/fetch_locale.example.yaml. Raises AssertionError on a mismatch.
    """
    assert resolve_still_search() == StillSearch(ring_width_m=50, max_distance_m=300)
    assert resolve_still_search(config_path=EXAMPLE_CONFIG) == StillSearch()


def test_cli_overrides_config_per_setting(tmp_path):
    """Each flag overrides only its own config key.

    Purpose:
        Lock the order of command line, config, then default.

    Usage:
        Run with pytest after changing settings precedence.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If a setting comes from the wrong source.

    Side effects:
        Writes a config under tmp_path. Raises AssertionError on a mismatch.
    """
    cfg = _config(tmp_path, "still_ring_width_m: 25\nstill_max_distance_m: 150\n")
    assert resolve_still_search(config_path=cfg) == StillSearch(25, 150)
    assert resolve_still_search(cli_ring_width_m=10, config_path=cfg) == StillSearch(10, 150)
    assert resolve_still_search(cli_max_distance_m=500, config_path=cfg) == StillSearch(25, 500)
    assert resolve_still_search(config_path=_config(tmp_path, "graph_mode: mst\n")) == StillSearch()


def test_invalid_settings_are_rejected(tmp_path):
    """Zero, negative, non-finite, and non-numeric settings fail.

    Purpose:
        Confirm unusable distances are refused when settings are resolved.

    Usage:
        Run with pytest after changing settings validation.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If the error message omits the setting's name.
        Failed: If an expected FetchError is not raised.

    Side effects:
        Writes configs under tmp_path. Raises AssertionError or Failed on a mismatch.
    """
    for bad in ("0", "-5", ".nan", ".inf", "true", "far"):
        for key in ("still_ring_width_m", "still_max_distance_m"):
            cfg = _config(tmp_path, f"{key}: {bad}\n")
            with pytest.raises(FetchError, match=key):
                resolve_still_search(config_path=cfg)
    with pytest.raises(FetchError, match="still_ring_width_m"):
        resolve_still_search(cli_ring_width_m=0.0)


def test_run_stage_forwards_settings(tmp_path, monkeypatch):
    """run_stage passes resolved settings to fetch_stills and rejects bad ones first.

    Purpose:
        Confirm the pipeline wiring between config and selection.

    Usage:
        Run with pytest after changing run_stage arguments.

    Args:
        tmp_path: Pytest temp directory.
        monkeypatch: Pytest fixture used to replace network-facing functions.

    Returns:
        none

    Raises:
        AssertionError: If the forwarded settings differ or fetch_stills runs more than once.
        Failed: If an expected FetchError is not raised.

    Side effects:
        Writes a config under tmp_path and stubs fetch_stills. Raises AssertionError or Failed on a mismatch.
    """
    seen = []
    monkeypatch.setattr(stills, "fetch_stills", lambda locale_dir, bbox, search, max_size_px: seen.append(search))
    cfg = _config(tmp_path, "still_ring_width_m: 25\nstill_max_distance_m: 150\n")
    _run_stills_stage(tmp_path, config_path=cfg, still_max_distance_m=200)
    assert seen == [StillSearch(25, 200)]
    with pytest.raises(FetchError):
        _run_stills_stage(tmp_path, still_max_distance_m=-1)
    assert len(seen) == 1


def test_fetch_stills_records_search_and_distance(tmp_path, monkeypatch):
    """fetch_stills applies the settings and records them with each distance.

    Purpose:
        Confirm fetch_stills uses custom settings and saves how stills were chosen.

    Usage:
        Run with pytest after changing what fetch_stills writes.

    Args:
        tmp_path: Pytest temp directory.
        monkeypatch: Pytest fixture used to replace network-facing functions.

    Returns:
        none

    Raises:
        AssertionError: If a choice or recorded value is wrong.

    Side effects:
        Writes a pack under tmp_path and stubs Mapillary calls. Raises AssertionError on a mismatch.
    """
    cands = [_cand(f"{f}a", 30, f + 30) for f in FACINGS] + [_cand(f"{f}b", 80, f) for f in FACINGS]
    _stub_fetch(tmp_path, monkeypatch, cands)
    stills.fetch_stills(tmp_path, parse_bbox(BBOX), StillSearch(ring_width_m=100, max_distance_m=200))
    saved = read_json(tmp_path / "authoring.json")
    assert saved["still_search"] == {"ring_width_m": 100, "max_distance_m": 200}
    for f in FACINGS:
        slot = saved["stills"][f"n00_{f}"]
        assert slot["image_id"] == f"{f}b"
        assert slot["distance_m"] == pytest.approx(80, abs=0.1)


def test_fetch_stills_fails_when_nothing_in_range(tmp_path, monkeypatch):
    """fetch_stills fails and names the limit when no image is in range.

    Purpose:
        Confirm an image outside the limit counts as a missing still.

    Usage:
        Run with pytest after changing the missing-still path.

    Args:
        tmp_path: Pytest temp directory.
        monkeypatch: Pytest fixture used to replace network-facing functions.

    Returns:
        none

    Raises:
        AssertionError: If the message omits the limit or a stills folder was created.
        Failed: If an expected FetchError is not raised.

    Side effects:
        Writes a pack under tmp_path and stubs Mapillary calls. Raises AssertionError or Failed on a mismatch.
    """
    _stub_fetch(tmp_path, monkeypatch, [_cand(str(f), 400, f) for f in FACINGS])
    with pytest.raises(FetchError, match="within 300 m"):
        stills.fetch_stills(tmp_path, parse_bbox(BBOX))
    assert not (tmp_path / "stills").exists()
