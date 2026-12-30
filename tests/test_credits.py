"""Offline tests for pack credits, their validation, and their display in the album viewer."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

import pytest
from PIL import Image

from perseidic.album import AlbumPhoto, AlbumRecord, ImagePointer, write_album
from perseidic.credits import (
    ATTRIBUTION_FILE,
    CREDITS_FILE,
    ImageCredit,
    ImageSource,
    License,
    PackCredits,
    read_credits,
    write_credits,
)
from perseidic.locale_fetch import pipeline
from perseidic.locale_fetch.attribution import build_credits, write_attribution
from perseidic.locale_fetch.constants import FACING_KEYS
from perseidic.locale_fetch.errors import FetchError
from perseidic.locale_fetch.io_pack import read_json, write_json
from perseidic.locale_fetch.validate import validate_pack
from perseidic.viewers import load_view, render_album
from perseidic.viewers.cli import main

LICENSE_URL = "https://creativecommons.org/licenses/by-sa/4.0/"


def _pack(root: Path) -> Path:
    """Write a credited two-node pack that passes validation.

    Purpose:
        Give credit tests a known pack with two photographers.

    Usage:
        Call once per test. root/pack becomes the locale pack.

    Args:
        root: Temp directory used as the repo root.

    Returns:
        Path of the pack directory.

    Side effects:
        Writes graph.json, authoring.json, eight stills, and the credits files under root/pack.
    """
    pack = root / "pack"
    (pack / "stills").mkdir(parents=True)
    buf = io.BytesIO()
    Image.new("RGB", (4, 2)).save(buf, format="JPEG")
    nodes, slots = [], {}
    for node_id, facing, other, creator in (("n00", "0", "n01", "ana"), ("n01", "180", "n00", "ben")):
        paths = {f: f"stills/{node_id}_{f}.jpg" for f in FACING_KEYS}
        for f, rel in paths.items():
            (pack / rel).write_bytes(buf.getvalue())
            slots[f"{node_id}_{f}"] = {
                "image_id": str(100 + len(slots)),
                "distance_m": 12.5,
                "still_path": rel,
                "metadata": {"creator": {"username": creator, "id": "private-user-id"}},
            }
        edges = {f: other if f == facing else None for f in FACING_KEYS}
        nodes.append({"id": node_id, "label": node_id, "edges": edges, "stills": paths})
    write_json(pack / "graph.json", {"rotation_degrees": 90, "start": {"node_id": "n00", "facing": 0}, "nodes": nodes})
    write_json(
        pack / "authoring.json",
        {
            "graph_mode": "s3",
            "osm_extract_date": "2026-01-02",
            "nodes": [{"id": n["id"], "lat": 1.25, "lon": 2.5} for n in nodes],
            "stills": slots,
        },
    )
    write_attribution(pack)
    return pack


def _edit_slot(pack: Path, **changes) -> dict:
    """Change fields of the first still slot in authoring.json.

    Purpose:
        Set up one altered slot per test.

    Usage:
        Call after _pack and before rerunning attribution or validation.

    Args:
        pack: Pack directory.
        changes: Slot fields to replace.

    Returns:
        The updated authoring data.

    Side effects:
        Reads and rewrites authoring.json.
    """
    authoring = read_json(pack / "authoring.json")
    authoring["stills"]["n00_0"].update(changes)
    write_json(pack / "authoring.json", authoring)
    return authoring


def _album(root: Path, rel: str = "stills/n00_0.jpg") -> Path:
    """Write an album holding one photo from root/pack.

    Purpose:
        Give viewer tests a photo whose checksum matches.

    Usage:
        Call after _pack.

    Args:
        root: Temp repo root.
        rel: Pack-relative path of the photographed still.

    Returns:
        Path of the album JSON in root/out.

    Side effects:
        Reads the still and writes the album JSON.
    """
    digest = hashlib.sha256((root / "pack" / rel).read_bytes()).hexdigest()
    photo = AlbumPhoto(slot=0, caption="c", image=ImagePointer(path=f"pack/{rel}", sha256=digest))
    record = AlbumRecord(episode_id="ep", locale_path="pack", end_reason="submitted", steps=1, reward=0.0, photos=[photo])
    return write_album(record, root / "out", "ep")


def _render(root: Path, source: Path) -> str:
    """Render an album as HTML and return the page.

    Purpose:
        Shorten the viewer tests.

    Usage:
        Call after _album.

    Args:
        root: Temp repo root.
        source: Album JSON path.

    Returns:
        HTML text.

    Side effects:
        Reads the album, image, and credits, and writes the page beside the album.
    """
    return render_album(load_view(source, root), "html").read_text(encoding="utf-8")


def test_credits_record_shared_terms_once(tmp_path):
    """credits.json stores terms once per source and one short entry per image.

    Purpose:
        Lock the compact layout and keep private authoring data out of it.

    Usage:
        Run with pytest.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If a result differs from what is expected.

    Side effects:
        Writes files under tmp_path. Raises AssertionError on a mismatch.
    """
    pack = _pack(tmp_path)
    text = (pack / CREDITS_FILE).read_text(encoding="utf-8")
    data = json.loads(text)
    assert data["schema_version"] == 1
    assert data["map_data"]["license"]["name"] == "ODbL 1.0"
    assert data["sources"]["mapillary"]["license"] == {"name": "CC BY-SA 4.0", "url": LICENSE_URL}
    assert data["images"]["stills/n00_0.jpg"] == {"source": "mapillary", "creator": "ana", "id": "100"}
    assert len(data["images"]) == 8
    assert text.count(LICENSE_URL) == 1
    for private in ("private-user-id", "1.25", "distance_m"):
        assert private not in text
    assert read_credits(pack) == build_credits(read_json(pack / "authoring.json"))


def test_attribution_text_links_each_image(tmp_path):
    """DATA_ATTRIBUTION.md states shared terms and links each file to its original.

    Purpose:
        Lock the readable credits generated from credits.json.

    Usage:
        Run with pytest.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If a result differs from what is expected.

    Side effects:
        Writes files under tmp_path. Raises AssertionError on a mismatch.
    """
    pack = _pack(tmp_path)
    text = (pack / ATTRIBUTION_FILE).read_text(encoding="utf-8")
    for expected in (
        "[© OpenStreetMap contributors](https://www.openstreetmap.org/copyright)",
        "[ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/)",
        f"[CC BY-SA 4.0]({LICENSE_URL})",
        "resized and re-encoded as JPEG",
        '<a href="https://www.mapillary.com/"><img src="mapillary_logo.png" alt="Mapillary logo" height="48"></a>',
        "- **[ana](https://www.mapillary.com/app/user/ana)**: [stills/n00_0.jpg](https://www.mapillary.com/app/?pKey=100)",
        "2026-01-02",
    ):
        assert expected in text
    assert text.count(LICENSE_URL) == 1
    assert (pack / "mapillary_logo.png").is_file()


def test_older_png_packs_report_conversion():
    """Credits for a pack of PNG stills describe conversion only.

    Purpose:
        Avoid claiming that older full-size stills were resized.

    Usage:
        Run with pytest.

    Args:
        none

    Returns:
        none

    Raises:
        AssertionError: If a result differs from what is expected.

    Side effects:
        Raises AssertionError on a mismatch.
    """
    slot = {"image_id": "7", "still_path": "stills/n00_0.png", "metadata": {"creator": {"username": "ana"}}}
    assert build_credits({"stills": {"n00_0": slot}}).sources["mapillary"].changes == "converted to PNG"


def test_incomplete_credits_are_rejected(tmp_path):
    """A still without a creator, image id, or curated credit fails attribution.

    Purpose:
        Never publish an image credit with a made-up or empty author.

    Usage:
        Run with pytest.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If a result differs from what is expected.
        Failed: If an expected exception is not raised.

    Side effects:
        Writes files under tmp_path. Raises AssertionError or Failed on a mismatch.
    """
    pack = _pack(tmp_path)
    before = (pack / CREDITS_FILE).read_text(encoding="utf-8")
    _edit_slot(pack, metadata={})
    with pytest.raises(FetchError, match="creator.username"):
        write_attribution(pack)
    _edit_slot(pack, image_id="")
    with pytest.raises(FetchError, match="image_id"):
        write_attribution(pack)
    _edit_slot(pack, curated=True)
    with pytest.raises(FetchError, match="credit.creator"):
        write_attribution(pack)
    _edit_slot(pack, credit={"creator": "cy", "license": "CC0 1.0", "url": "javascript:alert(1)"})
    with pytest.raises(FetchError, match="invalid credit"):
        write_attribution(pack)
    assert (pack / CREDITS_FILE).read_text(encoding="utf-8") == before


def test_curated_stills_use_their_own_credit(tmp_path):
    """A curated still is credited from its own credit object.

    Purpose:
        Ignore Mapillary metadata left over from the replaced image.

    Usage:
        Run with pytest.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If a result differs from what is expected.
        FetchError: If the curated credit is rejected.

    Side effects:
        Writes files under tmp_path. Raises AssertionError or FetchError on a mismatch.
    """
    pack = _pack(tmp_path)
    _edit_slot(pack, curated=True, credit={"creator": "cy_*", "license": "CC0 1.0", "url": "https://example.org/a"})
    write_attribution(pack)
    credit = read_credits(pack).resolve("stills/n00_0.jpg")
    assert (credit.creator, credit.license.name, credit.image_url) == ("cy_*", "CC0 1.0", "https://example.org/a")
    assert "**cy\\_\\***: [stills/n00_0.jpg](https://example.org/a)" in (pack / ATTRIBUTION_FILE).read_text(encoding="utf-8")
    validate_pack(pack)


def test_credits_file_round_trip_and_errors(tmp_path):
    """Credits survive a round trip, and malformed files are rejected.

    Purpose:
        Lock reading and writing for any source, including an empty pack.

    Usage:
        Run with pytest.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If a result differs from what is expected.
        Failed: If an expected exception is not raised.

    Side effects:
        Writes files under tmp_path. Raises AssertionError or Failed on a mismatch.
    """
    assert read_credits(tmp_path) is None
    write_credits(PackCredits(), tmp_path)
    assert read_credits(tmp_path) == PackCredits()
    source = ImageSource(name="Other", license=License(name="CC0 1.0"), image_url_template="https://example.org/{id}")
    credits = PackCredits(sources={"o": source}, images={"a.jpg": ImageCredit(source="o", creator="zoë", id="a b")})
    write_credits(credits, tmp_path)
    assert read_credits(tmp_path) == credits
    assert credits.resolve("a.jpg").image_url == "https://example.org/a%20b"
    assert credits.resolve("b.jpg") is None
    path = tmp_path / CREDITS_FILE
    for bad in ({"schema_version": 99}, {"images": {"a.jpg": {"source": "nope", "creator": "x"}}}):
        path.write_text(json.dumps(bad), encoding="utf-8")
        with pytest.raises(ValueError):
            read_credits(tmp_path)


def test_validate_requires_current_credits(tmp_path):
    """Validation rejects missing, incomplete, and stale credits.

    Purpose:
        Keep a pack from passing with credits that do not cover its images.

    Usage:
        Run with pytest.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If a result differs from what is expected.
        FetchError: If a valid pack is rejected.
        Failed: If an expected exception is not raised.

    Side effects:
        Writes files under tmp_path. Raises AssertionError or FetchError or Failed on a mismatch.
    """
    pack = _pack(tmp_path)
    validate_pack(pack)

    (pack / "mapillary_logo.png").unlink()
    with pytest.raises(FetchError, match="mapillary_logo.png"):
        validate_pack(pack)
    write_attribution(pack)

    (pack / ATTRIBUTION_FILE).write_text("old credits", encoding="utf-8")
    with pytest.raises(FetchError, match=ATTRIBUTION_FILE):
        validate_pack(pack)
    write_attribution(pack)

    _edit_slot(pack, image_id="999")
    with pytest.raises(FetchError, match="disagrees with authoring.json"):
        validate_pack(pack)
    write_attribution(pack)
    validate_pack(pack)

    credits = read_credits(pack)
    del credits.images["stills/n00_0.jpg"]
    write_credits(credits, pack)
    with pytest.raises(FetchError, match="no credit for"):
        validate_pack(pack)

    (pack / CREDITS_FILE).unlink()
    with pytest.raises(FetchError, match="credits.json is missing"):
        validate_pack(pack)


def test_attribution_stage_runs_offline(tmp_path, capsys):
    """The attribution and validate stages run on their own without a bbox.

    Purpose:
        Let existing packs get new credits without another fetch.

    Usage:
        Run with pytest.

    Args:
        tmp_path: Pytest temp directory.
        capsys: Pytest fixture that captures output.

    Returns:
        none

    Raises:
        AssertionError: If a result differs from what is expected.
        FetchError: If a valid pack is rejected.

    Side effects:
        Writes files under tmp_path. Raises AssertionError or FetchError on a mismatch.
    """
    pack = _pack(tmp_path)
    (pack / CREDITS_FILE).unlink()
    for stage in ("attribution", "validate"):
        pipeline.run_stage(
            stage=stage,
            locale_id="test",
            locale_dir=pack,
            bbox_text="",
            graph_mode=None,
            lattice_spacing=None,
            lattice_nodes=None,
        )
    out = capsys.readouterr().out
    assert "wrote credits.json and DATA_ATTRIBUTION.md" in out
    assert "validation passed" in out


def test_viewer_shows_photo_credit_and_footer(tmp_path):
    """The page credits each photo and ends with source and map credits.

    Purpose:
        Lock that credits travel inside the rendered page.

    Usage:
        Run with pytest.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If a result differs from what is expected.

    Side effects:
        Writes files under tmp_path. Raises AssertionError on a mismatch.
    """
    _pack(tmp_path)
    page = _render(tmp_path, _album(tmp_path))
    assert (
        '<p class="credit"><a href="https://www.mapillary.com/app/?pKey=100">Photo</a> by '
        '<a href="https://www.mapillary.com/app/user/ana">ana</a>, '
        f'<a href="{LICENSE_URL}">CC BY-SA 4.0</a>, resized and re-encoded as JPEG</p>'
    ) in page
    footer = page[page.index("<footer>") :]
    assert '<a href="https://www.mapillary.com/"><img class="logo" src="data:image/png;base64,' in footer
    assert "© OpenStreetMap contributors" in footer and "ODbL 1.0" in footer
    assert 'class="warning"' not in page


def test_viewer_escapes_credits(tmp_path):
    """Markup in a credit is shown as text.

    Purpose:
        Lock escaping of author-supplied credits.

    Usage:
        Run with pytest.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If a result differs from what is expected.

    Side effects:
        Writes files under tmp_path. Raises AssertionError on a mismatch.
    """
    pack = _pack(tmp_path)
    _edit_slot(pack, curated=True, credit={"creator": "<b>cy</b>", "license": "<i>L</i>", "changes": "<u>x</u>"})
    write_attribution(pack)
    page = _render(tmp_path, _album(tmp_path))
    for raw in ("<b>", "<i>", "<u>"):
        assert raw not in page
    assert "Photo by &lt;b&gt;cy&lt;/b&gt;, &lt;i&gt;L&lt;/i&gt;, &lt;u&gt;x&lt;/u&gt;" in page
    assert "mapillary.com" not in page


def test_viewer_warns_about_missing_credits(tmp_path, capsys):
    """Uncredited images and older packs produce warnings, and an invalid credits file stops rendering.

    Purpose:
        Make gaps in credits visible to the person rendering the album.

    Usage:
        Run with pytest.

    Args:
        tmp_path: Pytest temp directory.
        capsys: Pytest fixture that captures output.

    Returns:
        none

    Raises:
        AssertionError: If a result differs from what is expected.
        Failed: If an expected exception is not raised.

    Side effects:
        Writes files under tmp_path. Raises AssertionError or Failed on a mismatch.
    """
    pack = _pack(tmp_path)
    source = _album(tmp_path)
    credits = read_credits(pack)
    del credits.images["stills/n00_0.jpg"]
    write_credits(credits, pack)
    assert main([str(source), "--repo-root", str(tmp_path)]) == 0
    assert "No credit is recorded for the image in slot 0." in capsys.readouterr().err
    assert "No credit is recorded" in _render(tmp_path, source)

    (pack / CREDITS_FILE).write_text("{", encoding="utf-8")
    with pytest.raises(SystemExit):
        main([str(source), "--repo-root", str(tmp_path)])

    (pack / CREDITS_FILE).unlink()
    assert "has no credits.json" in _render(tmp_path, source)
    (pack / ATTRIBUTION_FILE).write_text("placeholder assets", encoding="utf-8")
    assert load_view(source, tmp_path).credit_warnings == []
