"""Text direction detection without any language model.

Pipeline (shared by both methods):
  1. ink mask: background estimated by a large max-filter, ink = pixels clearly darker than it.
  2. glyph size `s`: high percentile of connected-component sizes; components much larger than
     a glyph (frames, rules, balloon outlines, drawings) and specks are dropped.
  3. regions: the glyph mask is dilated by about one glyph so that a paragraph / column group /
     balloon becomes one region.
  4. each region is classified by one of two methods; the page result is the vote of region
     results weighted by glyph count ("mixed" when both directions hold a large share).

Methods:
  projection  gaps in the row/column projection profile of the region. The axis along which
              lines run has wide, regularly spaced empty bands (line spacing) in the perpendicular
              profile; the other axis only has narrow inter-character gaps.
  boxes       line boxes from merging glyph components with small isotropic dilations; the
              ink-weighted share of wide boxes vs tall boxes decides.

Directions describe the axis of text lines as they appear in the image. A vertical page that was
rotated by 90 degrees therefore reads as "horizontal" (rotation is not detected).
"""
from __future__ import annotations

import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

METHODS = ("projection", "boxes")

MAX_SIDE = 2000          # larger images are downscaled first
MIN_GLYPHS = 8           # fewer kept components on a page -> unknown
MIN_REGION_GLYPHS = 6    # regions with fewer components are not judged
REGION_THRESHOLD = 0.25  # |score| needed for a region to count as h or v
DECIDED_SHARE = 0.35     # share of glyphs (in regions with >= MIN_REGION_GLYPHS) that must be decided
MIXED_SHARE = 0.10       # minority direction share (of decided glyphs) that makes a page "mixed"


def load_gray(path: str | Path) -> np.ndarray:
    with Image.open(path) as im:
        if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:  # alpha or tRNS colour key
            rgba = im.convert("RGBA")
            white = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            im = Image.alpha_composite(white, rgba)  # transparent background -> white paper
        return np.array(im.convert("L"))


# ---------------------------------------------------------------- preprocessing

def _ink_mask(gray: np.ndarray) -> np.ndarray:
    h, w = gray.shape
    k = max(15, (min(h, w) // 40) | 1)
    if min(h, w) > 300:  # light smoothing removes paper grain / jpeg speckle
        gray = cv2.GaussianBlur(gray, (0, 0), 1.0)
    bg = cv2.dilate(gray, cv2.getStructuringElement(cv2.MORPH_RECT, (k, k)))
    bg = cv2.blur(bg, (k, k))
    diff = cv2.subtract(bg, gray)
    otsu, _ = cv2.threshold(diff, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    thr = max(6.0, otsu)
    return (diff > thr).astype(np.uint8)


def _glyphs(ink: np.ndarray):
    """Return (glyph mask, glyph size s, number of kept components)."""
    h, w = ink.shape
    n, labels, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    if n <= 1:
        return np.zeros_like(ink), 0.0, 0
    st = stats[1:]
    bw, bh, area = st[:, 2], st[:, 3], st[:, 4]
    size = np.maximum(bw, bh)
    cand = (area >= 4) & (size <= 0.15 * min(h, w))
    if cand.sum() < 3:
        return np.zeros_like(ink), 0.0, 0
    s = max(_glyph_size(size[cand]), 4.0)
    keep = cand & (size >= max(2, 0.12 * s)) & (size <= 3.0 * s)
    lut = np.zeros(n, np.uint8)
    lut[1:][keep] = 1
    return lut[labels], s, int(keep.sum())


def _glyph_size(sizes: np.ndarray) -> float:
    """Body glyph size: the peak of the size histogram, each component weighted by its size.

    Weighting by size favours whole characters over their separate strokes/radicals; taking the
    peak (not a high percentile) keeps display text, drawings and frames from inflating it.
    """
    edges = 4.0 * 1.2 ** np.arange(0, 30)
    hist, _ = np.histogram(sizes, bins=edges, weights=sizes.astype(np.float64))
    if hist.sum() == 0:  # every component is smaller than the first bin
        return float(sizes.max())
    i = int(np.argmax(hist))
    inbin = sizes[(sizes >= edges[i]) & (sizes < edges[i + 1])]
    return float(inbin.max())


def _regions(mask: np.ndarray, s: float):
    k = max(3, int(round(1.0 * s)) | 1)
    grown = cv2.dilate(mask, cv2.getStructuringElement(cv2.MORPH_RECT, (k, k)))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(grown, connectivity=8)
    out = []
    for i in range(1, n):
        x, y, w, h, _ = stats[i]
        sub = mask[y:y + h, x:x + w] * (labels[y:y + h, x:x + w] == i)
        ink = int(sub.sum())
        if ink == 0:
            continue
        ncomp = cv2.connectedComponents(sub.astype(np.uint8), connectivity=8)[0] - 1
        out.append({"bbox": [int(x), int(y), int(w), int(h)], "mask": sub.astype(np.uint8),
                    "ink": ink, "glyphs": int(ncomp)})
    return out


# ---------------------------------------------------------------- methods

def _gap_score(profile: np.ndarray, s: float) -> float:
    """Line-spacing evidence in a projection profile.

    Empty runs at least 0.25*s long are candidate line gaps. Their extent share (each run weighted
    by min(run/s, 2)) is multiplied by a regularity factor 0.5 + 0.5*max(0, 1 - CV of the spacing
    between consecutive gap centres); with fewer than two spacings the factor is 0.75 (undecided).
    """
    nz = np.nonzero(profile)[0]
    if len(nz) == 0:
        return 0.0
    p = profile[nz[0]:nz[-1] + 1]
    empty = p <= 0.02 * p.max()
    total, run, centres = 0.0, 0, []
    for i, e in enumerate(np.append(empty, False)):
        if e:
            run += 1
        else:
            if run >= 0.25 * s:
                total += run * min(run / s, 2.0)
                centres.append(i - run / 2)
            run = 0
    spacing = np.diff(centres)
    if len(spacing) >= 2:
        regularity = max(0.0, 1.0 - float(spacing.std() / spacing.mean()))
    else:
        regularity = 0.5
    return total / len(p) * (0.5 + 0.5 * regularity)


def score_projection(mask: np.ndarray, s: float) -> dict:
    """Positive score: horizontal lines. Negative: vertical columns."""
    rows = _gap_score(mask.sum(axis=1).astype(np.float64), s)  # gaps between horizontal lines
    cols = _gap_score(mask.sum(axis=0).astype(np.float64), s)  # gaps between vertical columns
    denom = rows + cols
    score = 0.0 if denom < 0.05 else (rows - cols) / denom
    return {"score": float(score), "row_gaps": round(rows, 4), "col_gaps": round(cols, 4)}


def score_boxes(mask: np.ndarray, s: float) -> dict:
    """Positive score: wide line boxes dominate. Negative: tall line boxes dominate."""
    total = float(mask.sum())
    per_scale = []
    for f in (0.2, 0.35, 0.5):
        k = max(1, int(round(f * s)))
        grown = cv2.dilate(mask, cv2.getStructuringElement(cv2.MORPH_RECT, (k, k)))
        n, labels, stats, _ = cv2.connectedComponentsWithStats(grown, connectivity=8)
        if n <= 1:
            continue
        ink = np.bincount(labels[mask > 0].ravel(), minlength=n).astype(np.float64)
        w, h = stats[:, 2].astype(np.float64), stats[:, 3].astype(np.float64)
        wide = (w >= 2.0 * h) & (w >= 1.5 * s)
        tall = (h >= 2.0 * w) & (h >= 1.5 * s)
        wide[0] = tall[0] = False
        per_scale.append(((ink[wide].sum() - ink[tall].sum()) / total,
                          ink[wide].sum() / total, ink[tall].sum() / total))
    if not per_scale:
        return {"score": 0.0, "wide": 0.0, "tall": 0.0}
    best = max(per_scale, key=lambda t: abs(t[0]))
    return {"score": float(best[0]), "wide": round(float(best[1]), 4), "tall": round(float(best[2]), 4)}


_SCORERS = {"projection": score_projection, "boxes": score_boxes}


# ---------------------------------------------------------------- page decision

def _label(score: float) -> str:
    if score >= REGION_THRESHOLD:
        return "horizontal"
    if score <= -REGION_THRESHOLD:
        return "vertical"
    return "unknown"


def detect_direction(gray: np.ndarray, method: str = "projection") -> dict:
    if method not in _SCORERS:
        raise ValueError(f"unknown method {method!r}; choose from {METHODS}")
    t0 = time.perf_counter()
    if gray.ndim == 3:
        gray = cv2.cvtColor(gray, cv2.COLOR_RGB2GRAY)
    scale = 1.0
    if max(gray.shape) > MAX_SIDE:
        scale = MAX_SIDE / max(gray.shape)
        size = (max(1, round(gray.shape[1] * scale)), max(1, round(gray.shape[0] * scale)))
        gray = cv2.resize(gray, size, interpolation=cv2.INTER_AREA)

    mask, s, nglyph = _glyphs(_ink_mask(gray))
    result = {"direction": "unknown", "confidence": 0.0, "method": method,
              "scores": {"glyph_size": round(s, 1), "glyphs": nglyph, "scale": round(scale, 3)},
              "regions": [], "reason": ""}
    if nglyph < MIN_GLYPHS:
        result["reason"] = "too_little_text"  # regions are not built, so no small_region_glyph_share
        result["seconds"] = round(time.perf_counter() - t0, 3)
        return result

    votes = {"horizontal": 0.0, "vertical": 0.0, "unknown": 0.0}
    skipped = 0
    for reg in _regions(mask, s):
        if reg["glyphs"] < MIN_REGION_GLYPHS:
            skipped += reg["glyphs"]
            continue
        sc = _SCORERS[method](reg["mask"], s)
        d = _label(sc["score"])
        votes[d] += reg["glyphs"]
        result["regions"].append({"bbox": [round(v / scale) for v in reg["bbox"]], "direction": d,
                                  "ink": reg["ink"], "glyphs": reg["glyphs"],
                                  **{k: (round(v, 4) if isinstance(v, float) else v) for k, v in sc.items()}})

    total = sum(votes.values())
    decided = votes["horizontal"] + votes["vertical"]
    # shares are of glyphs in judged regions; small regions (< MIN_REGION_GLYPHS) are left out
    result["scores"].update({k + "_share": round(v / total, 4) if total else 0.0 for k, v in votes.items()})
    result["scores"]["small_region_glyph_share"] = round(skipped / (total + skipped), 4) if total + skipped else 0.0
    if total == 0 or decided < DECIDED_SHARE * total:
        result["reason"] = "low_confidence"
    else:
        minority = min(votes["horizontal"], votes["vertical"]) / decided
        if minority >= MIXED_SHARE:
            result["direction"] = "mixed"
            result["reason"] = "both_directions"
        else:
            result["direction"] = max(("horizontal", "vertical"), key=votes.get)
            result["reason"] = "dominant"
        result["confidence"] = round(abs(votes["horizontal"] - votes["vertical"]) / total, 4) \
            if result["direction"] != "mixed" else round(minority, 4)
    result["seconds"] = round(time.perf_counter() - t0, 3)
    return result


def detect_file(path: str | Path, method: str = "projection") -> dict:
    r = detect_direction(load_gray(path), method=method)
    r["image"] = str(path)
    return r
