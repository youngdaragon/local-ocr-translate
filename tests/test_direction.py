"""Unit tests for text direction detection, using small rendered images."""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from local_ocr.direction import detect_direction, METHODS

ROOT = Path(__file__).resolve().parents[1]
FONT = ROOT / "testdata" / "fonts" / "ShipporiMincho-Regular.ttf"
TEXT = "春夏秋冬東西南北山川草木日月星雲風雨雪花鳥魚虫犬猫馬牛羊海空道町村橋"


def _font(size):
    return ImageFont.truetype(str(FONT), size)


def render_horizontal(n_lines=6, per_line=14, size=28, gap=0.6):
    f = _font(size)
    pitch = int(size * (1 + gap))
    img = Image.new("L", (per_line * size + 60, n_lines * pitch + 60), 255)
    d = ImageDraw.Draw(img)
    k = 0
    for i in range(n_lines):
        for j in range(per_line):
            d.text((30 + j * size, 30 + i * pitch), TEXT[k % len(TEXT)], font=f, fill=0)
            k += 1
    return np.array(img)


def render_vertical(n_cols=6, per_col=14, size=28, gap=0.6):
    f = _font(size)
    pitch = int(size * (1 + gap))
    img = Image.new("L", (n_cols * pitch + 60, per_col * size + 60), 255)
    d = ImageDraw.Draw(img)
    k = 0
    for i in range(n_cols):
        x = img.width - 30 - size - i * pitch  # right to left
        for j in range(per_col):
            d.text((x, 30 + j * size), TEXT[k % len(TEXT)], font=f, fill=0)
            k += 1
    return np.array(img)


@pytest.mark.parametrize("method", METHODS)
def test_horizontal_paragraph(method):
    r = detect_direction(render_horizontal(), method=method)
    assert r["direction"] == "horizontal", r


@pytest.mark.parametrize("method", METHODS)
def test_vertical_paragraph(method):
    r = detect_direction(render_vertical(), method=method)
    assert r["direction"] == "vertical", r


@pytest.mark.parametrize("method", METHODS)
def test_vertical_low_contrast_small(method):
    img = render_vertical(n_cols=5, per_col=10, size=18)
    img = (180 + img.astype(np.float32) * (60 / 255)).astype(np.uint8)  # grey on light grey
    r = detect_direction(img, method=method)
    assert r["direction"] == "vertical", r


@pytest.mark.parametrize("method", METHODS)
def test_blank_page_is_unknown(method):
    r = detect_direction(np.full((400, 300), 255, np.uint8), method=method)
    assert r["direction"] == "unknown", r


@pytest.mark.parametrize("method", METHODS)
def test_single_glyph_is_unknown(method):
    img = Image.new("L", (300, 300), 255)
    ImageDraw.Draw(img).text((130, 130), "山", font=_font(40), fill=0)
    r = detect_direction(np.array(img), method=method)
    assert r["direction"] == "unknown", r


@pytest.mark.parametrize("method", METHODS)
def test_square_grid_is_unknown(method):
    """Equal character and line spacing: no way to tell the axis."""
    r = detect_direction(render_horizontal(n_lines=10, per_line=10, gap=0.0), method=method)
    assert r["direction"] == "unknown", r


@pytest.mark.parametrize("method", METHODS)
def test_mixed_page(method):
    h = render_horizontal(n_lines=4, per_line=24)
    v = render_vertical(n_cols=14, per_col=12)
    w = max(h.shape[1], v.shape[1])
    page = np.full((h.shape[0] + v.shape[0] + 80, w), 255, np.uint8)
    page[: h.shape[0], : h.shape[1]] = h
    page[h.shape[0] + 80 :, : v.shape[1]] = v
    r = detect_direction(page, method=method)
    assert r["direction"] == "mixed", r
    assert {b["direction"] for b in r["regions"]} >= {"horizontal", "vertical"}


def test_result_has_evidence():
    r = detect_direction(render_vertical(), method="projection")
    for key in ("direction", "confidence", "method", "scores", "regions"):
        assert key in r
    json.dumps(r)  # JSON serialisable


def test_cli_outputs_json(tmp_path):
    p = tmp_path / "v.png"
    Image.fromarray(render_vertical()).save(p)
    out = subprocess.run([sys.executable, "-m", "local_ocr", "direction", str(p)],
                         capture_output=True, text=True, check=True, cwd=ROOT)
    r = json.loads(out.stdout)
    assert r["direction"] == "vertical"
    assert r["image"].endswith("v.png")


@pytest.mark.parametrize("method", METHODS)
def test_vertical_with_paper_grain(method):
    """Grain like the synthetic "aged" variant. (Guard only: the small test image does not reproduce
    the old failure.)"""
    rng = np.random.default_rng(0)
    ink = 255 - render_vertical().astype(np.float32)
    paper = 214 + rng.normal(0, 9, ink.shape)
    img = paper * (1 - ink / 255 * 0.85)
    r = detect_direction(np.clip(img, 0, 255).astype(np.uint8), method=method)
    assert r["direction"] == "vertical", r


def test_glyph_size_ignores_few_large_components():
    from local_ocr.direction import _glyph_size
    sizes = np.array([28] * 200 + [12] * 150 + [90] * 25)  # body glyphs, radicals, display text
    assert 24 <= _glyph_size(sizes) <= 34


@pytest.mark.parametrize("method", METHODS)
def test_tiny_specks_do_not_crash(method):
    img = np.full((100, 100), 255, np.uint8)
    for i in range(8):
        img[10 + i * 10:12 + i * 10, 10 + i * 9:12 + i * 9] = 0
    assert detect_direction(img, method=method)["direction"] == "unknown"


@pytest.mark.parametrize("method", METHODS)
def test_very_thin_image_does_not_crash(method):
    assert detect_direction(np.full((1, 5000), 255, np.uint8), method=method)["direction"] == "unknown"


def test_transparent_png_is_composited_on_white(tmp_path):
    from local_ocr.direction import detect_file
    ink = 255 - render_vertical()
    rgba = np.zeros(ink.shape + (4,), np.uint8)  # black glyphs, alpha = ink, transparent background
    rgba[..., 3] = ink
    p = tmp_path / "t.png"
    Image.fromarray(rgba, "RGBA").save(p)
    assert detect_file(p, method="boxes")["direction"] == "vertical"


def test_gap_score_rewards_regular_spacing():
    from local_ocr.direction import _gap_score
    s = 20.0
    regular = np.ones(400)
    irregular = np.ones(400)
    for c in (100, 200, 300):
        regular[c:c + 10] = 0
    for c in (60, 90, 300):
        irregular[c:c + 10] = 0
    assert _gap_score(regular, s) > _gap_score(irregular, s)


def test_cli_handles_non_cp949_path(tmp_path):
    p = tmp_path / "\U00020bb7.png"
    Image.fromarray(render_vertical()).save(p)
    import os
    env = dict(os.environ, PYTHONIOENCODING="cp949")  # the default console encoding on Korean Windows
    out = subprocess.run([sys.executable, "-m", "local_ocr", "direction", str(p)],
                         capture_output=True, cwd=ROOT, check=True, env=env)
    assert json.loads(out.stdout.decode("utf-8"))["direction"] == "vertical"


def test_transparency_colour_key_is_composited_on_white(tmp_path):
    from local_ocr.direction import detect_file
    img = np.where(render_vertical() < 128, 60, 0).astype(np.uint8)  # grey glyphs on a black background
    p = tmp_path / "trns.png"
    Image.fromarray(img, "L").save(p, transparency=0)  # black background marked transparent (tRNS)
    assert detect_file(p, method="boxes")["direction"] == "vertical"
