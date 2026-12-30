"""Unit tests for the album viewer interface and the HTML viewer.

Albums and image files are built in a temp directory, so no real pack is needed.
"""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path

import pytest

from perseidic.album import AlbumPhoto, AlbumRecord, ImagePointer, read_album, write_album
from perseidic.viewers import base, load_view, register_viewer, render_album, viewer_names
from perseidic.viewers.base import AlbumView, AlbumViewer
from perseidic.viewers.cli import main

IMAGE_BYTES = b"synthetic image bytes"


def _album(root: Path, caption: str = "corner light", photos: int = 1) -> Path:
    """Write an album and its image under root.

    Purpose:
        Give each viewer test a small album whose image matches its checksum.

    Usage:
        Call once per test with tmp_path as root.

    Args:
        root: Temp directory used as the repo root.
        caption: Caption for every photo.
        photos: Number of photos, all pointing at the same image.

    Returns:
        Path of the album JSON in root/out.

    Side effects:
        Writes root/pack/my still.png and the album JSON.
    """
    (root / "pack").mkdir()
    (root / "pack" / "my still.png").write_bytes(IMAGE_BYTES)
    pointer = ImagePointer(path="pack/my still.png", sha256=hashlib.sha256(IMAGE_BYTES).hexdigest())
    record = AlbumRecord(
        episode_id="ep1",
        locale_id="synthetic",
        locale_path="pack",
        end_reason="submitted",
        steps=4,
        reward=1.0,
        photos=[
            AlbumPhoto(slot=i, caption=caption, node_id="n07", facing=90, step_taken=2, image=pointer)
            for i in range(photos)
        ],
    )
    return write_album(record, root / "out", "ep1")


def _render(root: Path, source: Path) -> str:
    """Render an album as HTML and return the page.

    Purpose:
        Shorten the HTML viewer tests.

    Usage:
        Call after _album.

    Args:
        root: Temp repo root.
        source: Album JSON path.

    Returns:
        HTML text.

    Side effects:
        Reads the album and image, and writes the HTML page beside the album.
    """
    return render_album(load_view(source, root), "html").read_text(encoding="utf-8")


def test_html_links_original_image(tmp_path):
    """The page links to the original image and shows the photo details.

    Purpose:
        Lock that the HTML viewer neither copies nor embeds image data.

    Usage:
        Run with pytest.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If the link or details are missing, or image data was copied or embedded.

    Side effects:
        Writes files under tmp_path. Raises AssertionError on a mismatch.
    """
    page = _render(tmp_path, _album(tmp_path))
    assert 'src="../pack/my%20still.png"' in page
    for expected in ("corner light", "n07", "90°", "submitted", "ep1"):
        assert expected in page
    assert 'class="warning"' not in page
    assert "data:image" not in page
    assert base64.b64encode(IMAGE_BYTES).decode() not in page
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["ep1.album.json", "ep1.html"]


def test_html_escapes_captions(tmp_path):
    """Markup in a caption is shown as text.

    Purpose:
        Lock caption escaping.

    Usage:
        Run with pytest.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If markup survives unescaped.

    Side effects:
        Writes files under tmp_path. Raises AssertionError on a mismatch.
    """
    page = _render(tmp_path, _album(tmp_path, caption='<script>alert("x")</script> & co'))
    assert "<script>" not in page
    assert "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt; &amp; co" in page


def test_changed_image_is_flagged(tmp_path):
    """A replaced image is marked changed.

    Purpose:
        Lock the checksum safeguard.

    Usage:
        Run with pytest.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If the change is not flagged.

    Side effects:
        Writes files under tmp_path. Raises AssertionError on a mismatch.
    """
    source = _album(tmp_path)
    (tmp_path / "pack" / "my still.png").write_bytes(b"replaced")
    assert load_view(source, tmp_path).photos[0].status == "changed"
    page = _render(tmp_path, source)
    assert "Image changed" in page
    assert "1 of 1 images need attention." in page


def test_missing_image_is_flagged(tmp_path):
    """A deleted image is marked missing and not linked.

    Purpose:
        Lock missing-image handling.

    Usage:
        Run with pytest.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If the missing image is not flagged or is still linked.

    Side effects:
        Writes and deletes files under tmp_path. Raises AssertionError on a mismatch.
    """
    source = _album(tmp_path)
    (tmp_path / "pack" / "my still.png").unlink()
    item = load_view(source, tmp_path).photos[0]
    assert item.status == "missing" and item.image_path is None
    page = _render(tmp_path, source)
    assert "Image missing" in page
    assert "<img" not in page


def test_absent_pointer_and_checksum(tmp_path):
    """No pointer counts as missing, and no checksum counts as unverified.

    Purpose:
        Lock handling of incomplete pointers.

    Usage:
        Run with pytest.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If either status is wrong.

    Side effects:
        Writes files under tmp_path. Raises AssertionError on a mismatch.
    """
    record = read_album(_album(tmp_path, photos=2))
    record.photos[0].image = None
    record.photos[1].image = ImagePointer(path="pack/my still.png")
    source = write_album(record, tmp_path / "out", "ep2")
    assert [p.status for p in load_view(source, tmp_path).photos] == ["missing", "unverified"]


def test_empty_album_page(tmp_path):
    """An album with no photos still renders.

    Purpose:
        Lock the empty state.

    Usage:
        Run with pytest.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        AssertionError: If the empty message is absent.

    Side effects:
        Writes files under tmp_path. Raises AssertionError on a mismatch.
    """
    assert "No photos were submitted." in _render(tmp_path, _album(tmp_path, photos=0))


def test_unsupported_schema_is_rejected(tmp_path):
    """An album from an unknown schema version fails to load.

    Purpose:
        Lock the schema version check.

    Usage:
        Run with pytest.

    Args:
        tmp_path: Pytest temp directory.

    Returns:
        none

    Raises:
        Failed: If read_album accepts the file.

    Side effects:
        Writes files under tmp_path. Raises pytest's Failed when no ValueError occurs.
    """
    source = _album(tmp_path)
    data = json.loads(source.read_text(encoding="utf-8"))
    data["schema_version"] = 999
    source.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="schema_version"):
        read_album(source)


class _TextViewer(AlbumViewer):
    """Stand-in for a future viewer format."""

    name = "text"
    suffix = ".txt"

    def render(self, view: AlbumView, output: Path) -> Path:
        """Write one status per photo.

        Purpose:
            Show that a plugged-in viewer receives checked photos.

        Usage:
            Reached through render_album in the registry test.

        Args:
            view: Checked album.
            output: File to write.

        Returns:
            The output path.

        Raises:
            OSError: If the file cannot be written.

        Side effects:
            Writes output. Raises OSError on a write failure.
        """
        output.write_text(",".join(p.status for p in view.photos), encoding="utf-8")
        return output


def test_viewer_registry(tmp_path, monkeypatch):
    """A newly registered viewer renders through the shared entry point.

    Purpose:
        Lock viewer registration and its error cases.

    Usage:
        Run with pytest.

    Args:
        tmp_path: Pytest temp directory.
        monkeypatch: Pytest fixture used to isolate the registry.

    Returns:
        none

    Raises:
        AssertionError: If registration or rendering misbehaves.
        Failed: If an expected ValueError is not raised.

    Side effects:
        Swaps in a copy of the registry for this test. Writes files under tmp_path. Raises AssertionError or Failed on a mismatch.
    """
    monkeypatch.setattr(base, "_VIEWERS", dict(base._VIEWERS))
    register_viewer(_TextViewer())
    assert {"html", "text"} <= set(viewer_names())
    source = _album(tmp_path)
    view = load_view(source, tmp_path)
    out = render_album(view, "text")
    assert out == tmp_path / "out" / "ep1.txt"
    assert out.read_text(encoding="utf-8") == "ok"
    with pytest.raises(ValueError):
        register_viewer(_TextViewer())
    with pytest.raises(ValueError):
        render_album(view, "nope")
    with pytest.raises(ValueError):
        render_album(view, "html", source)


def test_cli_writes_page_and_warns(tmp_path, capsys):
    """The command writes to --out and warns about flagged images.

    Purpose:
        Lock the viewer command line.

    Usage:
        Run with pytest.

    Args:
        tmp_path: Pytest temp directory.
        capsys: Pytest fixture that captures output.

    Returns:
        none

    Raises:
        AssertionError: If the exit code, output, or link is wrong.
        Failed: If a missing album does not exit.

    Side effects:
        Writes files under tmp_path. Raises AssertionError or Failed on a mismatch.
    """
    source = _album(tmp_path)
    (tmp_path / "pack" / "my still.png").write_bytes(b"replaced")
    out = tmp_path / "pages" / "deep" / "album.html"
    assert main([str(source), "--out", str(out), "--repo-root", str(tmp_path)]) == 0
    captured = capsys.readouterr()
    assert f"wrote {out}" in captured.out
    assert "slot 0 image changed" in captured.err
    assert 'src="../../pack/my%20still.png"' in out.read_text(encoding="utf-8")
    with pytest.raises(SystemExit):
        main([str(tmp_path / "absent.album.json")])
