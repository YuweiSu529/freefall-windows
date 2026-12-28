"""Screenshot-only observations from generated widgets. No external images or desktop access."""

from dataclasses import FrozenInstanceError
from io import BytesIO

import pytest
from PIL import Image, ImageDraw, ImageOps

from freefall.brain.nav_vision import ViewImage, similar
from freefall.types import Frame


def capture(image, quality=None):
    buffer = BytesIO()
    if quality is None:
        image.save(buffer, "PNG")
    else:
        image.save(buffer, "JPEG", quality=quality)
    return ViewImage(Frame(buffer.getvalue(), *image.size, 0))


def lists(position, offset=0, sidebar=0.1):
    """Two independent scroll regions with headers, stylized rows and different track lengths."""
    image = Image.new("RGB", (740, 460), "white")
    draw = ImageDraw.Draw(image)
    draw.line((252, 30, 252, 435), "#ababab", width=2)
    for left, right, fraction, phase in [(15, 230, sidebar, 0), (270, 716, position, offset)]:
        draw.rectangle((left, 60, right - 15, 100), "#e0e0e0")
        for i in range(8):
            y = 114 + i * 40
            draw.rectangle((left + 15, y, left + 55 + ((i + phase) * 31) % 105, y + 11), "#354674")
        if fraction is not None:
            draw.rectangle((right - 13, 60, right, 419), "#e1e1e1")
            y = 63 + round(fraction * 256)
            draw.rectangle((right - 10, y, right - 3, y + 97), "#787878")
    return image


@pytest.mark.parametrize("position", [0, 0.5, 0.76, 1])
@pytest.mark.parametrize("dark", [False, True])
def test_recognizes_both_scrollbars_and_estimates_position(position, dark):
    image = lists(position)
    view = capture(ImageOps.invert(image) if dark else image, quality=75)
    left, right = view.pane(100, 199), view.pane(420, 199)
    assert view.valid
    assert left.box[2] < right.box[0]
    assert left.box[1] == pytest.approx(60, abs=3)
    assert right.box[3] == pytest.approx(420, abs=3)
    assert left.position == pytest.approx(0.1, abs=0.02)
    assert right.position == pytest.approx(position, abs=0.02)
    assert view.pane(702, 300) == right
    assert view.pane(420, 30).position is None
    with pytest.raises(FrozenInstanceError):
        left.position = 0


def test_fixed_sidebar_cannot_claim_the_primary_tables_scrollbar():
    view = capture(lists(1, sidebar=None))
    assert view.pane(100, 200).position is None
    assert view.pane(350, 200).position == 1


@pytest.mark.parametrize("dark", [False, True])
@pytest.mark.parametrize("top,expected", [(15, 0.0), (56, 0.5), (97, 1.0)])
@pytest.mark.parametrize("quality", [None, 75])
def test_strong_track_edge_cannot_be_mistaken_for_the_thumb(dark, top, expected, quality):
    # Both the full-height track and its narrower thumb can pass the edge threshold.
    image = Image.new("L", (320, 200), 250)
    draw = ImageDraw.Draw(image)
    draw.rectangle((285, 12, 298, 155), 205)
    draw.rectangle((288, top, 295, top + 55), 70)
    view = capture(ImageOps.invert(image) if dark else image, quality)
    pane = view.pane(180, 100)
    assert pane.position == pytest.approx(expected, abs=0.03)
    assert pane.box[1] == pytest.approx(12, abs=3)
    assert pane.box[3] == pytest.approx(156, abs=3)


def test_equally_contrasting_unpadded_segments_do_not_imply_a_scroll_position():
    image = Image.new("L", (320, 200), 128)
    draw = ImageDraw.Draw(image)
    draw.rectangle((285, 12, 298, 155), 70)
    draw.rectangle((285, 97, 298, 155), 186)
    assert capture(image).pane(180, 100).position is None


def test_partial_track_hidden_by_a_sticky_header_still_provides_a_position():
    image = Image.new("L", (320, 510), 255)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 30, 319, 73), 244)  # nearly the same tone as the exposed top track
    draw.rectangle((299, 30, 319, 439), 244)
    draw.rectangle((285, 30, 298, 439), 239)
    draw.rectangle((288, 115, 295, 391), 149)
    pane = capture(image).pane(180, 200)
    assert pane.position == pytest.approx(0.64, abs=0.02)
    assert pane.box[1::2] == (30, 440)


def test_a_noisy_track_sample_does_not_include_the_footer_as_scrollable_space():
    image = Image.new("L", (320, 530), 255)
    draw = ImageDraw.Draw(image)
    draw.rectangle((285, 30, 298, 439), 241)
    draw.rectangle((288, 179, 295, 424), 149)
    draw.line((285, 436, 298, 436), 244)  # compression artifact just above the footer
    draw.rectangle((0, 440, 319, 529), 251)
    pane = capture(image).pane(200, 360)
    assert pane.position == pytest.approx(0.91, abs=0.02)
    assert pane.box[3] == 440


def test_content_excludes_the_thumb_and_other_panes_and_tracks_visible_rows():
    original = capture(lists(0))
    moved = capture(lists(0.8, offset=1))
    only_thumbs = capture(lists(0.8, sidebar=1))
    left = original.pane(100, 250)
    right = original.pane(440, 250)
    assert similar(left.content, moved.pane(100, 250).content)
    for name in ("content", "first", "last"):
        ref = getattr(right, name)
        assert similar(ref, getattr(only_thumbs.pane(440, 250), name))
        assert not similar(ref, getattr(moved.pane(440, 250), name))


def test_signatures_are_small_repeatable_and_tolerate_jpeg_noise():
    original = lists(0.5)
    first, second, lossy = capture(original), capture(original), capture(original, 75)
    assert 0 < len(first.fingerprint()) <= 1024
    assert first.fingerprint() == second.fingerprint()
    assert first.fingerprint((-5, -8, 750, 500)) == first.fingerprint()
    assert similar(first.fingerprint(), lossy.fingerprint())
    assert similar(first.pane(420, 250).content, lossy.pane(420, 250).content)
    assert not similar(first.fingerprint(), capture(ImageOps.invert(original)).fingerprint())
    assert not similar(first.fingerprint(), first.fingerprint()[:-1])


def test_bars_without_tracks_and_tiny_views_do_not_fabricate_positions():
    image = Image.new("L", (400, 250), 255)
    draw = ImageDraw.Draw(image)
    draw.rectangle((325, 50, 335, 160), 30)
    draw.line((97, 0, 97, 250), 20)
    view = capture(image)
    assert view.pane(42, 80).position is None
    assert capture(Image.new("L", (1, 1))).pane(0, 0).position is None
    assert not view.pane(-1, 42).content
    assert not view.fingerprint((402, 20, 430, 45))


def test_missing_or_inconsistent_observations_are_unknown_not_identical():
    broken = ViewImage(Frame(b"not an image", 32, 32, 0))
    assert not broken.valid
    assert not broken.fingerprint()
    assert not broken.pane(10, 10).content
    assert not similar(b"", b"")
    buffer = BytesIO()
    Image.new("L", (32, 32)).save(buffer, "PNG")
    assert not ViewImage(Frame(buffer.getvalue(), 128, 32, 0)).valid
