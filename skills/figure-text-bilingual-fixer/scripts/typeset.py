#!/usr/bin/env python3
"""Dual-track raster typesetting, font discovery, zero-drift feathered compositing & visual audit for G04."""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import argparse
from collections import deque
import contextlib
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from core_guardrails import read_json_strict, sha256_file, write_json_lf


def _import_pil():
    try:
        with contextlib.redirect_stdout(sys.stderr):
            from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps, ImageStat
        return Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps, ImageStat
    except ImportError as exc:
        raise RuntimeError(f"Missing rendering dependency: {exc.name}") from exc


_SUP_MAP = {
    "⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4",
    "⁵": "5", "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9",
    "⁺": "+", "⁻": "−", "⁼": "=", "⁽": "(", "⁾": ")",
    "ⁿ": "n", "ⁱ": "i",
}
_SUB_MAP = {
    "₀": "0", "₁": "1", "₂": "2", "₃": "3", "₄": "4",
    "₅": "5", "₆": "6", "₇": "7", "₈": "8", "₉": "9",
    "₊": "+", "₋": "−", "₌": "=", "₍": "(", "₎": ")",
    "ₐ": "a", "ₑ": "e", "ₒ": "o", "ₓ": "x", "ₕ": "h",
    "ₖ": "k", "ₗ": "l", "ₘ": "m", "ₙ": "n", "ₚ": "p",
    "ₛ": "s", "ₜ": "t",
}
_CJK_RE = re.compile(r"[\u3400-\u9fff]")
_EN_DISALLOWED_CJK_RE = re.compile(r"[\u3400-\u9fff\u3001-\u303f\uff01-\uff0f\uff1a-\uff20]")
_ZH_ALLOWED_LATIN_LOWER = {
    "mm", "cm", "dm", "km", "nm", "um", "pm", "fm", "mg", "kg", "ug", "ng", "pg",
    "ml", "ul", "nl", "dl", "mol", "mmol", "umol", "nmol", "min", "sec", "hr", "hrs",
    "ppm", "ppb", "ppt", "hz", "khz", "mhz", "ghz", "pa", "kpa", "mpa", "gpa",
    "ev", "kev", "mev", "gev", "kda", "mw", "kw", "mv", "kv", "ma", "ua", "na", "pa",
    "ph", "pka", "pkb", "vs", "max", "avg", "std", "var", "cov", "corr", "log", "ln",
    "exp", "sin", "cos", "tan", "lim", "mod", "det", "dim", "rank", "norm", "argmin", "argmax",
    "deg", "rad", "rpm", "fps", "dpi", "rgb", "cmyk", "hsv", "lab", "pdf", "png", "svg", "eps", "tif", "tiff",
    "conv", "relu", "gelu", "silu", "softmax", "sigmoid", "tanh", "adam", "sgd", "rmse", "mae", "mse", "auc", "roc",
}
_ZH_ENGLISH_WORD_RE = re.compile(r"(?<![A-Za-z])[A-Za-z][a-z]{2,}(?![A-Za-z])")
_NO_LINE_START = set("。，、；：！？）】》〉」』％%),.;:!?")
_FONT_CACHE: dict[tuple[str, ...], dict[str, Any]] = {}
_CMAP_CACHE: dict[tuple[str, int], set[int] | None] = {}


def _hist_median(hist: list[int]) -> float:
    total = sum(hist)
    if total <= 0:
        return 0.0
    half = total / 2.0
    acc = 0
    for val, cnt in enumerate(hist):
        acc += cnt
        if acc >= half:
            return float(val)
    return 0.0


def _rgb_to_lab(rgb: tuple[float, float, float]) -> tuple[float, float, float]:
    def _lin(c: float) -> float:
        s = max(0.0, min(1.0, c / 255.0))
        return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = _lin(rgb[0]), _lin(rgb[1]), _lin(rgb[2])
    x = (r * 0.4124564 + g * 0.3575761 + b * 0.1804375) / 0.95047
    y = (r * 0.2126729 + g * 0.7151522 + b * 0.0721750) / 1.00000
    z = (r * 0.0193339 + g * 0.1191920 + b * 0.9503041) / 1.08883

    def _f(t: float) -> float:
        return t ** (1.0 / 3.0) if t > 0.008856 else (7.787 * t + 16.0 / 116.0)

    fx, fy, fz = _f(x), _f(y), _f(z)
    return (116.0 * fy - 16.0, 500.0 * (fx - fy), 200.0 * (fy - fz))


def _cie76_delta_e(rgb1: tuple[float, float, float], rgb2: tuple[float, float, float]) -> float:
    l1, a1, b1 = _rgb_to_lab(rgb1)
    l2, a2, b2 = _rgb_to_lab(rgb2)
    return round(math.sqrt((l1 - l2) ** 2 + (a1 - a2) ** 2 + (b1 - b2) ** 2), 2)


def _audit_box_seams(orig_rgba, final_rgba, boxes: list[list[int]]) -> tuple[list[float], list[float], list[str]]:
    """Measure robust median 2px outer-vs-inner RGB delta and CIE76 Delta-E around each edited box."""
    Image, _, ImageDraw, _, _, _, _ = _import_pil()
    w, h = orig_rgba.size
    seam_rgb: list[float] = []
    seam_de: list[float] = []
    seam_warnings: list[str] = []
    for idx_b, (x, y, r, t) in enumerate(boxes):
        bw, bh = r - x, t - y
        if bw >= 8 and bh >= 8 and x >= 2 and y >= 2 and r + 2 <= w and t + 2 <= h:
            outer = orig_rgba.crop((x - 2, y - 2, r + 2, t + 2)).convert("RGB")
            om = Image.new("L", outer.size, 255)
            ImageDraw.Draw(om).rectangle([2, 2, outer.width - 3, outer.height - 3], fill=0)
            inner = final_rgba.crop((x, y, r, t)).convert("RGB")
            im_m = Image.new("L", inner.size, 255)
            ImageDraw.Draw(im_m).rectangle([2, 2, bw - 3, bh - 3], fill=0)
            med_out = tuple(_hist_median(ch.histogram(om)) for ch in outer.split())
            med_in = tuple(_hist_median(ch.histogram(im_m)) for ch in inner.split())
            rgb_d = round(max(abs(a - b) for a, b in zip(med_out, med_in)), 2)
            de = _cie76_delta_e(med_out, med_in)
            seam_rgb.append(rgb_d)
            seam_de.append(de)
            if rgb_d > 22.0 and de > 12.0:
                seam_warnings.append(
                    f"box[{idx_b}] {boxes[idx_b]} 2px median seam RGB_delta={rgb_d}, DeltaE={de} (check halo/background tint)"
                )
        else:
            seam_rgb.append(0.0)
            seam_de.append(0.0)
    return seam_rgb, seam_de, seam_warnings


def _sample_box_bg_rgb(canvas_rgba, box: list[int]) -> tuple[tuple[int, int, int], float]:
    """Sample uniform background color via robust median of 2px inner ring of box + p90-p10 spread."""
    Image, _, ImageDraw, _, _, _, _ = _import_pil()
    x, y, r, t = box
    bw, bh = r - x, t - y
    patch_rgb = canvas_rgba.crop((x, y, r, t)).convert("RGB")
    ring = None
    if bw >= 8 and bh >= 8:
        ring = Image.new("L", (bw, bh), 255)
        ImageDraw.Draw(ring).rectangle([2, 2, bw - 3, bh - 3], fill=0)

    def _hist_pct(hist: list[int], q: float) -> float:
        tot = sum(hist)
        if tot <= 0:
            return 0.0
        target = tot * q
        acc = 0
        for val, cnt in enumerate(hist):
            acc += cnt
            if acc >= target:
                return float(val)
        return 255.0

    meds: list[int] = []
    spreads: list[float] = []
    for ch in patch_rgb.split():
        h_ch = ch.histogram(ring) if ring is not None else ch.histogram()
        meds.append(int(round(_hist_median(h_ch))))
        spreads.append(_hist_pct(h_ch, 0.90) - _hist_pct(h_ch, 0.10))
    return (max(0, min(255, meds[0])), max(0, min(255, meds[1])), max(0, min(255, meds[2]))), max(spreads, default=0.0)


def _get_font_cmap(font_path: str, font_index: int, cache: dict[Any, Any] | None = None) -> set[int] | None:
    key = (font_path, font_index)
    if cache is not None and key in cache:
        return cache[key]
    if key in _CMAP_CACHE:
        val = _CMAP_CACHE[key]
        if cache is not None and val is not None:
            cache[key] = val
        return val
    try:
        with contextlib.redirect_stdout(sys.stderr):
            from fontTools.ttLib import TTFont
        with TTFont(font_path, fontNumber=font_index, lazy=True) as tf:
            cm = set(tf.getBestCmap() or {})
        _CMAP_CACHE[key] = cm
        if cache is not None:
            cache[key] = cm
        return cm
    except ImportError:
        return None
    except Exception:
        _CMAP_CACHE[key] = None
        return None


def overlap(a: list[int], b: list[int]) -> bool:
    return max(a[0], b[0]) < min(a[2], b[2]) and max(a[1], b[1]) < min(a[3], b[3])


def _font_has_cjk(font_path: str, font_index: int = 0) -> bool:
    sample = "中文图像标签"
    try:
        with contextlib.redirect_stdout(sys.stderr):
            from fontTools.ttLib import TTFont
        with TTFont(font_path, fontNumber=font_index, lazy=True) as tt:
            cmap = tt.getBestCmap() or {}
        return all(ord(ch) in cmap for ch in sample)
    except Exception:
        pass
    try:
        Image, _, ImageDraw, _, ImageFont, _, _ = _import_pil()
        fnt = ImageFont.truetype(font_path, 20, index=font_index)
        im1 = Image.new("L", (40, 40), 0)
        im2 = Image.new("L", (40, 40), 0)
        ImageDraw.Draw(im1).text((4, 4), "中", font=fnt, fill=255)
        ImageDraw.Draw(im2).text((4, 4), "图", font=fnt, fill=255)
        b1, b2 = im1.tobytes(), im2.tobytes()
        return any(b1) and any(b2) and (b1 != b2)
    except Exception:
        return False


def discover_fonts(allowed_families: list[str] | None = None) -> dict[str, Any]:
    """Scan local OS font locations and rank installed CJK and Latin scientific fonts."""
    cache_key = tuple(sorted(a.strip().lower() for a in (allowed_families or []) if isinstance(a, str) and a.strip()))
    if cache_key in _FONT_CACHE:
        return _FONT_CACHE[cache_key]
    try:
        _, _, _, _, ImageFont, _, _ = _import_pil()
    except RuntimeError as exc:
        return {"available": False, "error": str(exc), "cjk": [], "latin": [], "recommended_cjk": None, "recommended_latin": None}

    cjk_hints = (
        os.environ.get("G04_CJK_FONT") or "",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
        "/usr/share/fonts/wqy-zenhei/wqy-zenhei.ttc",
        "/usr/share/fonts/truetype/arphic/uming.ttc",
        "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Light.ttc",
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "C:/Windows/Fonts/simsun.ttc",
        "msyh.ttc",
        "simhei.ttf",
    )
    latin_hints = (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansSymbols2-Regular.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/calibri.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/seguisym.ttf",
        "DejaVuSans.ttf",
        "arial.ttf",
    )

    candidate_paths: list[str] = []
    seen_norm: set[str] = set()

    def _add(p: str) -> None:
        if not p:
            return
        norm = str(p).replace("\\", "/")
        if norm not in seen_norm:
            seen_norm.add(norm)
            candidate_paths.append(p)

    for p in (*cjk_hints, *latin_hints):
        _add(p)

    # Light directory scan on Linux/macOS if none of the direct CJK hints exist on disk
    for root_dir in ("/usr/share/fonts", "/usr/local/share/fonts"):
        rd = Path(root_dir)
        if rd.is_dir():
            for ext in ("*.ttc", "*.ttf", "*.otf"):
                for fp in sorted(rd.rglob(ext))[:60]:
                    name_low = fp.name.lower()
                    if any(k in name_low for k in ("cjk", "han", "wqy", "noto", "dejavu", "liberation", "arial", "sans", "droid", "symbol")):
                        _add(str(fp))

    # Optional matplotlib font fallback
    try:
        with contextlib.redirect_stdout(sys.stderr):
            from matplotlib.font_manager import findfont
        for fam in ("DejaVu Sans", "Liberation Sans", "Arial", "Noto Sans CJK SC", "SimHei"):
            try:
                fp = findfont(fam, fallback_to_default=False)
                if fp:
                    _add(fp)
            except Exception:
                pass
    except Exception:
        pass

    cjk_found: list[dict[str, Any]] = []
    latin_found: list[dict[str, Any]] = []
    seen_real: set[str] = set()
    allowed_low = {a.lower() for a in (allowed_families or []) if isinstance(a, str) and a.strip()}

    for cand in candidate_paths:
        try:
            fnt = ImageFont.truetype(cand, 20, index=0)
            real_path = str(getattr(fnt, "path", cand))
            if real_path in seen_real:
                continue
            seen_real.add(real_path)
            fam = str(fnt.getname()[0] or Path(real_path).stem)
            has_cjk = _font_has_cjk(real_path, 0)
            entry = {
                "path": real_path,
                "family": fam,
                "font_index": 0,
                "has_cjk": has_cjk,
                "matches_rules": (fam.lower() in allowed_low) if allowed_low else False,
            }
            if has_cjk:
                cjk_found.append(entry)
            else:
                latin_found.append(entry)
        except Exception:
            continue

    cjk_found.sort(key=lambda x: (not x["matches_rules"], "mono" in x["family"].lower(), x["family"].lower()))
    latin_found.sort(key=lambda x: (not x["matches_rules"], "symbol" in x["family"].lower(), "mono" in x["family"].lower(), x["family"].lower()))
    res = {
        "available": True,
        "cjk": cjk_found[:10],
        "latin": latin_found[:10],
        "recommended_cjk": cjk_found[0] if cjk_found else None,
        "recommended_latin": latin_found[0] if latin_found else (cjk_found[0] if cjk_found else None),
    }
    _FONT_CACHE[cache_key] = res
    return res


def _rules_allowed_fonts(rules: dict[str, Any] | None) -> list[str] | None:
    if not isinstance(rules, dict):
        return None
    out: list[str] = []
    for key in ("font_family", "allowed_fonts", "en_font", "zh_font"):
        val = rules.get(key)
        if isinstance(val, str) and val.strip():
            out.append(val.strip())
        elif isinstance(val, list):
            out.extend(str(v).strip() for v in val if isinstance(v, str) and v.strip())
    return out or None


def _resolve_font_file(raw_font: str | None, text: str, rules: dict[str, Any] | None = None) -> tuple[str, int]:
    if raw_font and raw_font not in ("AUTO", "AUTO_CJK", "AUTO_LATIN", "REPLACE_WITH_INSTALLED_FONT"):
        return raw_font, 0
    allowed_list = _rules_allowed_fonts(rules)
    disc = discover_fonts(allowed_list)
    needs_cjk = (raw_font == "AUTO_CJK") or bool(_CJK_RE.search(text))
    # Prefer rule-matched font first (sub/superscripts render via baseline offset, symbols via cmap fallback)
    pool = (disc.get("cjk", []) + disc.get("latin", [])) if needs_cjk else (disc.get("latin", []) + disc.get("cjk", []))
    if allowed_list:
        matched = [c for c in pool if c.get("matches_rules")]
        if matched:
            return str(matched[0]["path"]), int(matched[0].get("font_index", 0))
    # Check if any candidate natively covers all non-sub/sup characters
    base_ords = {ord(ch) for ch in text if not ch.isspace() and ch not in _SUP_MAP and ch not in _SUB_MAP}
    if pool and base_ords:
        for cand in pool:
            cm = _get_font_cmap(str(cand["path"]), int(cand.get("font_index", 0)))
            if cm is not None and base_ords <= cm:
                return str(cand["path"]), int(cand.get("font_index", 0))
    pick = disc.get("recommended_cjk") if needs_cjk else (disc.get("recommended_latin") or disc.get("recommended_cjk"))
    if not pick:
        raise ValueError("set font_file to an installed font path (auto-discovery found none)")
    return str(pick["path"]), int(pick.get("font_index", 0))


def _sample_border_hex(im) -> str:
    rgb = im.convert("RGB")
    w, h = rgb.size
    pts = [
        rgb.getpixel((0, 0)),
        rgb.getpixel((max(0, w - 1), 0)),
        rgb.getpixel((0, max(0, h - 1))),
        rgb.getpixel((max(0, w - 1), max(0, h - 1))),
        rgb.getpixel((w // 2, 0)),
        rgb.getpixel((w // 2, max(0, h - 1))),
    ]
    r = sorted(p[0] for p in pts)[len(pts) // 2]
    g = sorted(p[1] for p in pts)[len(pts) // 2]
    b = sorted(p[2] for p in pts)[len(pts) // 2]
    return f"#{r:02x}{g:02x}{b:02x}"


def render_grid_overlay(source: Path, dest: Path, step: int = 0) -> dict[str, Any]:
    """Generate a coordinate-ruler overlay PNG in /app/work so the agent can read exact pixel boxes."""
    Image, _, ImageDraw, _, ImageFont, _, _ = _import_pil()
    with Image.open(source) as raw:
        raw.load()
        dpi_info = raw.info.get("dpi")
        mode = raw.mode
        base = raw.convert("RGBA")
    w, h = base.size
    if step <= 0:
        span = max(w, h)
        step = 100 if span <= 1600 else (200 if span <= 3200 else 400)

    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    font = ImageFont.load_default()
    line_col = (0, 140, 210, 115)
    tag_bg = (15, 23, 42, 190)
    tag_fg = (255, 255, 255, 245)

    for x in range(0, w, step):
        draw.line([(x, 0), (x, h)], fill=line_col, width=1)
        label = str(x)
        draw.rectangle([x + 1, 1, x + 36, 15], fill=tag_bg)
        draw.text((x + 3, 2), label, fill=tag_fg, font=font)
    for y in range(0, h, step):
        draw.line([(0, y), (w, y)], fill=line_col, width=1)
        label = str(y)
        draw.rectangle([1, y + 1, 36, y + 15], fill=tag_bg)
        draw.text((3, y + 2), label, fill=tag_fg, font=font)

    out_im = Image.alpha_composite(base, overlay).convert("RGB")
    dest.parent.mkdir(parents=True, exist_ok=True)
    out_im.save(dest)
    dpi_val = None
    if isinstance(dpi_info, tuple) and len(dpi_info) >= 2:
        dpi_val = [round(float(dpi_info[0]), 2), round(float(dpi_info[1]), 2)]
    return {
        "width": w,
        "height": h,
        "mode": mode,
        "dpi": dpi_val,
        "border_bg_hex": _sample_border_hex(base),
        "grid_step_px": step,
        "grid_overlay": str(dest.name),
    }


def extract_ocr_candidates(source: Path, timeout: int = 25) -> dict[str, Any]:
    """Optional zero-crash Tesseract TSV word/line box detector to accelerate coordinate localization."""
    tess = shutil.which("tesseract")
    if not tess:
        return {"available": False, "reason": "tesseract_not_installed", "boxes": []}
    lang = "eng"
    try:
        r_lang = subprocess.run(
            [tess, "--list-langs"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=10,
            encoding="utf-8",
            errors="replace",
        )
        langs = {ln.strip() for ln in (r_lang.stdout + "\n" + r_lang.stderr).splitlines() if ln.strip()}
        if "chi_sim" in langs and "eng" in langs:
            lang = "chi_sim+eng"
        elif "chi_sim" in langs:
            lang = "chi_sim"
    except Exception:
        pass

    try:
        proc = subprocess.run(
            [tess, str(source), "stdout", "-l", lang, "--psm", "11", "tsv"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode != 0:
            return {"available": False, "reason": f"tesseract_rc_{proc.returncode}", "boxes": []}
    except Exception as exc:
        return {"available": False, "reason": f"tesseract_error:{exc}", "boxes": []}

    lines_map: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    rows = proc.stdout.splitlines()
    if len(rows) < 2:
        return {"available": True, "lang": lang, "boxes": []}
    for row in rows[1:]:
        parts = row.split("\t")
        if len(parts) < 12:
            continue
        text = parts[11].strip()
        if not text:
            continue
        try:
            left, top, width, height = int(parts[6]), int(parts[7]), int(parts[8]), int(parts[9])
            conf = float(parts[10])
        except ValueError:
            continue
        if width <= 0 or height <= 0 or conf < 20:
            continue
        key = (parts[1], parts[2], parts[3], parts[4])
        item = lines_map.get(key)
        if not item:
            lines_map[key] = {
                "text_parts": [text],
                "box": [left, top, left + width, top + height],
                "confs": [conf],
            }
        else:
            item["text_parts"].append(text)
            b = item["box"]
            b[0] = min(b[0], left)
            b[1] = min(b[1], top)
            b[2] = max(b[2], left + width)
            b[3] = max(b[3], top + height)
            item["confs"].append(conf)

    boxes = []
    for item in lines_map.values():
        txt = " ".join(item["text_parts"]).strip()
        if txt:
            boxes.append({
                "text": txt,
                "box": item["box"],
                "conf": round(sum(item["confs"]) / len(item["confs"]), 1),
            })
    boxes.sort(key=lambda b: (b["box"][1], b["box"][0]))
    return {"available": True, "lang": lang, "count": len(boxes), "boxes": boxes[:80]}


def layout(draw, font, text: str, width: float, measure_fn=None) -> str:
    # Preserve numbers, compound units, ± values, chemical arrows, Latin words and explicit newlines as atomic strings.
    def _width(s: str) -> float:
        if measure_fn is not None:
            return float(measure_fn(s))
        return float(draw.textlength(s, font=font))

    rows = []
    for para in text.split("\n"):
        # Use nonbreaking spaces during line fitting, restoring original spaces at output.
        para = re.sub(
            r"(?<=\d) (?=(?:[fpnumkMμµ]?g|[fpnumkMμµ]?m|[mkμµ]?L|[pnuμµmkMG]?(?:W|V|A|Hz|Pa|J|Ω|mol|M)|°C|℃|%|s|min|h|ppm|ppb)(?:[/²³⁰¹⁴⁵⁶⁷⁸⁹⁻-]|\b|$))",
            "\u00a0",
            para,
        )
        # Keep compound secondary units (e.g. "mA cm⁻²", "mg L⁻¹") unbroken
        para = re.sub(
            r"(?<=[A-Za-z%°]) (?=(?:cm|mm|m|L|g|kg|mol|s|min|h|K)[⁻-][¹²³0-9])",
            "\u00a0",
            para,
        )
        # Keep "±" values and short reaction arrows ("CO₂ → CH₄") unbroken
        para = re.sub(r"(?<=\d) ([±]|(?:\+-)) (?=\d)", lambda m: f"\u00a0{m.group(1)}\u00a0", para)
        para = re.sub(r"(?<=[A-Za-z0-9₀-₉⁰-⁹]) ([→←↔]|->) (?=[A-Za-z0-9₀-₉⁰-⁹])", lambda m: f"\u00a0{m.group(1)}\u00a0", para)

        line = ""
        tokens = re.findall(r"[ \t]+|[\u3400-\u9fff]|[^ \t\u3400-\u9fff]+", para)
        for token in tokens:
            test = line + token
            if line and token.strip() and token[0] in _NO_LINE_START:
                line = test
                continue
            if line and _width(test) > width:
                rows.append(line.rstrip())
                line = token.lstrip()
            else:
                line = test
        if line or not para:
            rows.append(line.rstrip())
    rendered = "\n".join(rows).replace("\u00a0", " ")
    if re.sub(r"\s+", "", rendered) != re.sub(r"\s+", "", text):
        raise ValueError("lost text")
    return rendered


def check_language(job: dict[str, Any], mode: str | None, allowed_latin: set[str] | None = None) -> None:
    target = job.get("expected_text", "")
    actual = job.get("display_text", target)
    if not isinstance(target, str) or not isinstance(actual, str):
        raise ValueError("expected_text and display_text must be strings")
    if job.get("action") == "delete":
        if target or actual:
            raise ValueError("delete requires empty text")
        return
    if not target.strip():
        raise ValueError("empty target")
    if mode not in {"zh", "en", "bilingual"}:
        raise ValueError("unknown language mode")
    if mode != "bilingual":
        if actual != target:
            raise ValueError("unexpected second text in monolingual output")
        if mode == "en" and _EN_DISALLOWED_CJK_RE.search(actual):
            reason = job.get("shared_label_reason")
            if not isinstance(reason, str) or not reason.strip():
                raise ValueError("monolingual_purity_violation: unexpected CJK character or fullwidth punctuation in English-only label")
        if mode == "zh":
            reason = job.get("shared_label_reason")
            is_keep = job.get("action") == "keep"
            if (not is_keep or allowed_latin is not None) and (not isinstance(reason, str) or not reason.strip()):
                allow_low = {w.lower() for w in (allowed_latin or set())} | _ZH_ALLOWED_LATIN_LOWER
                bad_words = [
                    w for w in _ZH_ENGLISH_WORD_RE.findall(actual)
                    if w.lower() not in allow_low
                ]
                if bad_words:
                    raise ValueError(
                        f"monolingual_purity_violation: unexpected English word(s) {bad_words[:5]} in Chinese-only label "
                        "(authorize via terms.json keep_terms or shared_label_reason if intentional)"
                    )
        return
    if actual == target:
        reason = job.get("shared_label_reason")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("bilingual label needs both lines or a documented shared symbol")
        if job.get("approved_secondary") and job["approved_secondary"] != target:
            raise ValueError("missing approved second line")
        return
    second = job.get("approved_secondary", job.get("original_text", ""))
    if not isinstance(second, str) or not second.strip() or second.strip() == target.strip() or "\n" in second:
        raise ValueError("invalid bilingual pair")
    if actual not in (target + "\n" + second, second + "\n" + target):
        raise ValueError("display_text differs from authorized label pair")


def fit_limits(job: dict[str, Any], spec: dict[str, Any], rules: dict[str, Any]) -> dict[str, Any]:
    explicit_hi = ("max_px" in job) or ("max_px" in spec)
    lo = int(job.get("min_px", spec.get("min_px", 12)))
    hi = int(job.get("max_px", spec.get("max_px", 32)))
    r_min_px = rules.get("min_px", rules.get("min_font_px"))
    r_max_px = rules.get("max_px", rules.get("max_font_px"))
    if r_min_px is not None:
        lo = max(lo, math.ceil(float(r_min_px)))
    if r_max_px is not None:
        hi = min(hi, math.floor(float(r_max_px)))
        explicit_hi = True
    r_min_pt = rules.get("min_pt", rules.get("min_font_pt"))
    r_max_pt = rules.get("max_pt", rules.get("max_font_pt"))
    if r_min_pt is not None or r_max_pt is not None:
        dpi = float(spec.get("dpi") or rules.get("dpi") or 0)
        if dpi <= 0 or not math.isfinite(dpi):
            raise ValueError("pt constraint requires real target dpi")
        if rules.get("dpi") and float(rules["dpi"]) != dpi:
            raise ValueError("conflicting DPI")
        if r_min_pt is not None:
            lo = max(lo, math.ceil(float(r_min_pt) * dpi / 72 - 1e-9))
        if r_max_pt is not None:
            pt_hi = math.floor(float(r_max_pt) * dpi / 72 + 1e-9)
            hi = min(hi, pt_hi) if explicit_hi else pt_hi
            explicit_hi = True
        elif not explicit_hi and hi < lo:
            # High-DPI figures (300/600 DPI) with only min_pt/min_font_pt should not collide with default 32px cap
            hi = min(1024, max(32, math.ceil(lo * 2.5)))
    if not 1 <= lo <= hi <= 1024:
        raise ValueError("font constraints have no common size")
    return dict(job, min_px=lo, max_px=hi)


def _build_rich_char_plan(
    text: str,
    primary_file: str,
    primary_index: int,
    fonts_cache: dict[Any, Any],
    rules: dict[str, Any] | None = None,
) -> tuple[dict[str, tuple[str, str, int, str]], bool, bool, str, list[str]]:
    """Map every non-whitespace char to (glyph_str, font_path, font_index, role) with zero-tofu fallback."""
    primary_cm = _get_font_cmap(primary_file, primary_index, fonts_cache)
    glyphs_mode = "cmap" if primary_cm is not None else "not_checked"
    has_sub_sup = any(ch in _SUP_MAP or ch in _SUB_MAP for ch in text)

    pool: list[tuple[str, int, bool]] | None = None

    def _ensure_pool() -> list[tuple[str, int, bool]]:
        nonlocal pool
        if pool is None:
            disc = discover_fonts(_rules_allowed_fonts(rules))
            items: list[tuple[str, int, bool]] = []
            seen_p: set[tuple[str, int]] = {(primary_file, primary_index)}
            for entry in disc.get("latin", []) + disc.get("cjk", []):
                pair = (str(entry["path"]), int(entry.get("font_index", 0)))
                if pair not in seen_p:
                    seen_p.add(pair)
                    items.append((pair[0], pair[1], bool(entry.get("has_cjk"))))
            pool = items
        return pool

    plan: dict[str, tuple[str, str, int, str]] = {}
    used_fallback = False
    fallback_paths: list[str] = []
    missing: set[str] = set()

    for ch in text:
        if ch.isspace() or ch in plan:
            continue
        if ch in _SUP_MAP:
            role = "sup"
            base = _SUP_MAP[ch]
        elif ch in _SUB_MAP:
            role = "sub"
            base = _SUB_MAP[ch]
        else:
            role = "base"
            base = ch

        if primary_cm is None:
            # fontTools not installed: still render crisp ASCII sub/superscripts
            if role in ("sup", "sub") and base == "−":
                base = "-"
            plan[ch] = (base, primary_file, primary_index, role)
            continue

        if role in ("sup", "sub") and base == "−" and ord("−") not in primary_cm and ord("-") in primary_cm:
            base = "-"

        if ord(base) in primary_cm:
            plan[ch] = (base, primary_file, primary_index, role)
            continue

        # Search fallback font chain (prioritize CJK fonts for CJK chars, Latin/symbol fonts for symbols)
        is_cjk_ch = bool(_CJK_RE.match(base))
        cands = sorted(_ensure_pool(), key=lambda x: (x[2] != is_cjk_ch))
        found_pair: tuple[str, int] | None = None
        for fp, fi, _ in cands:
            cm = _get_font_cmap(fp, fi, fonts_cache)
            if cm is not None and ord(base) in cm:
                found_pair = (fp, fi)
                break
        if found_pair is None and role in ("sup", "sub") and base == "−":
            for fp, fi, _ in cands:
                cm = _get_font_cmap(fp, fi, fonts_cache)
                if cm is not None and ord("-") in cm:
                    base = "-"
                    found_pair = (fp, fi)
                    break
        if found_pair is not None:
            plan[ch] = (base, found_pair[0], found_pair[1], role)
            used_fallback = True
            if found_pair[0] not in fallback_paths:
                fallback_paths.append(found_pair[0])
        else:
            missing.add(ch)

    if missing:
        raise ValueError("missing glyphs: " + "".join(sorted(missing)))
    return plan, has_sub_sup, used_fallback, glyphs_mode, fallback_paths


def _segment_rich_row(row: str, plan: dict[str, tuple[str, str, int, str]], primary_file: str, primary_index: int) -> list[tuple[str, str, int, str]]:
    """Collapse consecutive characters with identical (font_path, font_index, role) into runs."""
    runs: list[tuple[str, str, int, str]] = []
    cur_txt: list[str] = []
    cur_meta: tuple[str, int, str] | None = None
    for ch in row:
        if ch in plan:
            g, fp, fi, role = plan[ch]
            meta = (fp, fi, role)
        else:
            g = ch
            meta = (primary_file, primary_index, "base")
        if cur_meta is None:
            cur_meta = meta
            cur_txt = [g]
        elif meta == cur_meta:
            cur_txt.append(g)
        else:
            runs.append(("".join(cur_txt), cur_meta[0], cur_meta[1], cur_meta[2]))
            cur_meta = meta
            cur_txt = [g]
    if cur_meta is not None and cur_txt:
        runs.append(("".join(cur_txt), cur_meta[0], cur_meta[1], cur_meta[2]))
    return runs


def draw_patch(patch, job: dict[str, Any], spec: dict[str, Any], fonts: dict[Any, Any], rules: dict[str, Any] | None = None) -> dict[str, Any]:
    Image, ImageChops, ImageDraw, _, ImageFont, _, _ = _import_pil()
    target = job["expected_text"]
    text = job.get("display_text", target)
    if not target.strip():
        if job.get("action") != "delete" or text:
            raise ValueError("empty target requires action=delete")
        return {"action": "delete"}
    raw_file = job.get("font_file", spec.get("font_file"))
    if not raw_file:
        raise ValueError("set font_file to an installed font path")
    if raw_file in ("AUTO", "AUTO_CJK", "AUTO_LATIN"):
        file, auto_idx = _resolve_font_file(raw_file, text, rules=rules)
        index = int(job.get("font_index", spec.get("font_index", auto_idx)))
    else:
        file = raw_file
        index = int(job.get("font_index", spec.get("font_index", 0)))
    draw = ImageDraw.Draw(patch)
    maximum = int(job.get("max_px", spec.get("max_px", 32)))
    minimum = int(job.get("min_px", spec.get("min_px", 12)))
    pad = int(spec.get("padding", 2))
    align = str(job.get("align", spec.get("align", "center"))).lower()
    if align not in ("left", "center", "right"):
        align = "center"
    if not 1 <= minimum <= maximum <= 1024 or pad < 0:
        raise ValueError("invalid pixel size range")
    w, h = patch.width - 2 * pad, patch.height - 2 * pad
    plan, has_sub_sup, used_fallback, glyphs, fallback_paths = _build_rich_char_plan(text, file, index, fonts, rules=rules)
    use_rich = has_sub_sup or used_fallback

    font_obj_cache: dict[tuple[str, int, int], Any] = {}

    def _load_fnt(fp: str, fi: int, sz: int):
        k = (fp, fi, sz)
        if k not in font_obj_cache:
            font_obj_cache[k] = ImageFont.truetype(fp, sz, index=fi)
        return font_obj_cache[k]

    def _run_params(size: int, role: str) -> tuple[int, int]:
        if role == "sup":
            return max(7, round(size * 0.66)), -round(size * 0.36)
        if role == "sub":
            return max(7, round(size * 0.66)), round(size * 0.22)
        return size, 0

    def _measure_rich_str(s: str, size: int) -> float:
        total = 0.0
        for r_txt, fp, fi, role in _segment_rich_row(s, plan, file, index):
            rsz, _ = _run_params(size, role)
            total += float(draw.textlength(r_txt, font=_load_fnt(fp, fi, rsz)))
        return total

    def _balanced_layout(size: int, font) -> str:
        mfn = (lambda s: _measure_rich_str(s, size)) if use_rich else None
        raw_lines = layout(draw, font, text, w, measure_fn=mfn)
        # For single-paragraph long titles that wrapped onto 2 lines, gently balance line lengths
        if "\n" not in text and "\n" in raw_lines:
            orig_rows = raw_lines.split("\n")
            if len(orig_rows) == 2:
                w1 = (mfn(orig_rows[0]) if mfn else draw.textlength(orig_rows[0], font=font))
                w2 = (mfn(orig_rows[1]) if mfn else draw.textlength(orig_rows[1], font=font))
                if w1 > 0 and w2 < w1 * 0.45:
                    for frac in (0.78, 0.70, 0.62, 0.56):
                        cand = layout(draw, font, text, max(w * frac, (w1 + w2) * 0.52), measure_fn=mfn)
                        if len(cand.split("\n")) == 2:
                            cw1 = (mfn(cand.split("\n")[0]) if mfn else draw.textlength(cand.split("\n")[0], font=font))
                            cw2 = (mfn(cand.split("\n")[1]) if mfn else draw.textlength(cand.split("\n")[1], font=font))
                            if max(cw1, cw2) <= w:
                                return cand
        return raw_lines

    def _check_contrast_and_visibility(prior, mask, spans, rows, font, size, ink_box, lines):
        def visible(img):
            return Image.alpha_composite(Image.new("RGBA", img.size, "white"), img).convert("RGB")

        diff = ImageChops.difference(visible(prior), visible(patch))
        if not diff.getbbox() or max(v for _, v in diff.getextrema()) < 24:
            raise ValueError("invisible or faint lettering")

        before, after = visible(prior), visible(patch)
        floor = float(job.get("min_contrast", spec.get("min_contrast", 3.0)))
        if not 1 <= floor <= 21:
            raise ValueError("min_contrast must be 1..21")

        def linear(s: float) -> float:
            return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4

        lut = [linear(c / 255) for c in range(256)]

        def lum(rgb: tuple[int, int, int]) -> float:
            return 0.2126 * lut[rgb[0]] + 0.7152 * lut[rgb[1]] + 0.0722 * lut[rgb[2]]

        counts = []
        contrasts = []
        for i, (left, top, right, bottom) in enumerate(spans):
            start = max(0, top, spans[i - 1][3] if i else 0)
            stop = min(patch.height, bottom, spans[i + 1][1] if i + 1 < len(spans) else patch.height)
            if stop <= start:
                raise ValueError("empty or overlapping line band")
            pixels = diff.crop((0, start, patch.width, stop))
            red, green, blue = pixels.split()
            count = sum(ImageChops.lighter(ImageChops.lighter(red, green), blue).histogram()[24:])
            if count == 0:
                raise ValueError("one or more lines are invisible")
            counts.append(count)
            band = (0, start, patch.width, stop)
            core = mask.crop(band)
            bound = core.getbbox()
            if not bound:
                raise ValueError("invisible line")
            threshold = min(220, core.getextrema()[1])

            def pixels_of(im):
                return im.get_flattened_data() if hasattr(im, "get_flattened_data") else im.getdata()

            scores = []
            for alpha_val, bg, fg in zip(
                pixels_of(core.crop(bound)),
                pixels_of(before.crop(band).crop(bound)),
                pixels_of(after.crop(band).crop(bound)),
            ):
                if alpha_val >= threshold:
                    lo_l, hi_l = sorted((lum(bg), lum(fg)))
                    scores.append((hi_l + 0.05) / (lo_l + 0.05))
            scores.sort()
            ratio = scores[int((len(scores) - 1) * 0.10)]
            if ratio < floor:
                raise ValueError(f"line {i + 1} low contrast {ratio:.2f} < {floor}; review approved ink or background")
            contrasts.append(round(ratio, 3))
        out_rec: dict[str, Any] = dict(
            text=lines,
            contrast_p10_by_line=contrasts,
            min_contrast=floor,
            visible_pixels_by_line=counts,
            font_family=font.getname()[0],
            font_px=size,
            glyph_check=glyphs,
            local_ink_box=ink_box,
        )
        if has_sub_sup:
            out_rec["baseline_shifted_scripts"] = True
        if fallback_paths:
            out_rec["fallback_fonts_used"] = [Path(p).name for p in fallback_paths]
        return out_rec

    for size in range(maximum, minimum - 1, -1):
        font = _load_fnt(file, index, size)
        lines = _balanced_layout(size, font)
        spacing = max(2, round(size * 0.18))
        fill = job.get("color", spec.get("color", "#162B41"))

        if not use_rich:
            opts = dict(font=font, spacing=spacing, align=align)
            l, t, r, b = draw.multiline_textbbox((0, 0), lines, **opts)
            if r - l > w or b - t > h:
                continue
            if align == "left":
                x = pad - l
            elif align == "right":
                x = patch.width - pad - r
            else:
                x = (patch.width - r + l) // 2 - l
            y = (patch.height - b + t) // 2 - t
            prior = patch.copy()
            draw.multiline_text((x, y), lines, fill=fill, **opts)
            a = draw.multiline_textbbox((0, 0), "A", **opts)
            two = draw.multiline_textbbox((0, 0), "A\nA", **opts)
            step = two[3] - a[3]
            rows = lines.split("\n")
            spans = [draw.textbbox((0, y + i * step), row, font=font) for i, row in enumerate(rows)]
            mask = Image.new("L", patch.size, 0)
            ImageDraw.Draw(mask).multiline_text((x, y), lines, fill=255, **opts)
            return _check_contrast_and_visibility(prior, mask, spans, rows, font, size, [x + l, y + t, x + r, y + b], lines)

        # Rich-text baseline-shifted sub/superscript + per-glyph fallback layout
        rows = lines.split("\n")
        row_layouts: list[dict[str, Any]] = []
        for row in rows:
            runs = _segment_rich_row(row, plan, file, index)
            cx = 0.0
            r_top, r_bot = 0, 0
            has_ink = False
            run_draw_ops: list[tuple[float, int, str, Any]] = []
            for r_txt, fp, fi, role in runs:
                rsz, dy = _run_params(size, role)
                rfnt = _load_fnt(fp, fi, rsz)
                if r_txt.strip():
                    bb = draw.textbbox((cx, dy), r_txt, font=rfnt, anchor="ls")
                    if not has_ink:
                        r_top, r_bot = bb[1], bb[3]
                        has_ink = True
                    else:
                        r_top = min(r_top, bb[1])
                        r_bot = max(r_bot, bb[3])
                run_draw_ops.append((cx, dy, r_txt, rfnt))
                cx += float(draw.textlength(r_txt, font=rfnt))
            if not has_ink:
                r_top, r_bot = -size, 0
            row_layouts.append({"width": cx, "top": r_top, "bot": r_bot, "ops": run_draw_ops})

        max_row_w = max((rl["width"] for rl in row_layouts), default=0.0)
        if max_row_w > w:
            continue

        # Compute vertical baseline positions avoiding any sub/sup overlap between rows
        baselines: list[int] = [0]
        for i in range(1, len(row_layouts)):
            prev_b = row_layouts[i - 1]["bot"]
            cur_t = row_layouts[i]["top"]
            gap = max(spacing, round(size * 0.22))
            step = max(round(size * 1.18), int(math.ceil(prev_b - cur_t + gap)))
            baselines.append(baselines[-1] + step)

        block_top = min(baselines[i] + rl["top"] for i, rl in enumerate(row_layouts))
        block_bot = max(baselines[i] + rl["bot"] for i, rl in enumerate(row_layouts))
        block_h = block_bot - block_top
        if block_h > h:
            continue

        y_shift = (patch.height - block_h) // 2 - block_top
        prior = patch.copy()
        mask = Image.new("L", patch.size, 0)
        mdraw = ImageDraw.Draw(mask)
        spans: list[tuple[int, int, int, int]] = []
        ink_l, ink_t, ink_r, ink_b = patch.width, patch.height, 0, 0
        for i, rl in enumerate(row_layouts):
            rw = rl["width"]
            if align == "left":
                rx0 = float(pad)
            elif align == "right":
                rx0 = float(patch.width - pad) - rw
            else:
                rx0 = (float(patch.width) - rw) / 2.0
            by = baselines[i] + y_shift
            row_t = by + rl["top"]
            row_b = by + rl["bot"]
            spans.append((int(math.floor(rx0)), int(math.floor(row_t)), int(math.ceil(rx0 + rw)), int(math.ceil(row_b))))
            ink_l = min(ink_l, int(math.floor(rx0)))
            ink_t = min(ink_t, int(math.floor(row_t)))
            ink_r = max(ink_r, int(math.ceil(rx0 + rw)))
            ink_b = max(ink_b, int(math.ceil(row_b)))
            for cx, dy, r_txt, rfnt in rl["ops"]:
                draw.text((rx0 + cx, by + dy), r_txt, fill=fill, font=rfnt, anchor="ls")
                mdraw.text((rx0 + cx, by + dy), r_txt, fill=255, font=rfnt, anchor="ls")
        return _check_contrast_and_visibility(prior, mask, spans, rows, font, size, [ink_l, ink_t, ink_r, ink_b], lines)

    raise ValueError("text does not fit minimum size; adjust region or explicitly approved breaks")


def _collect_allowed_latin_from_terms_file(terms_path: Path | None) -> set[str]:
    """Collect authorized Latin tokens from keep_terms + target/zh glossary entries so typeset & build share one list."""
    out: set[str] = set()
    if not terms_path or not terms_path.is_file():
        return out
    try:
        obj = read_json_strict(terms_path)
    except Exception:
        return out
    keep_keys = (
        "keep_english", "keep_terms", "preserve_terms", "do_not_translate",
        "unchanged_terms", "keep_as_is", "preserved_abbreviations", "shared_symbols", "keep",
    )
    target_keys = ("target", "target_text", "target_label", "expected_text", "replacement", "translated", "new", "to", "to_text", "after", "correct", "corrected", "dst", "zh", "chinese", "zh_text", "chinese_text")

    def _harvest_str(s: Any) -> None:
        if isinstance(s, str) and s.strip():
            out.update(re.findall(r"[A-Za-z][A-Za-z0-9_-]*", s))

    def _walk(node: Any) -> None:
        if isinstance(node, list):
            for it in node:
                if isinstance(it, dict):
                    for tk in target_keys:
                        _harvest_str(it.get(tk))
                    if it.get("keep") or it.get("preserve"):
                        _harvest_str(it.get("source") or it.get("en"))
                elif isinstance(it, str):
                    _harvest_str(it)
        elif isinstance(node, dict):
            for kk in keep_keys:
                kv = node.get(kk)
                if isinstance(kv, list):
                    for it in kv:
                        if isinstance(it, str):
                            _harvest_str(it)
                        elif isinstance(it, dict):
                            _harvest_str(it.get("term") or it.get("text") or it.get("symbol") or it.get("en") or it.get("source"))
            for k, v in node.items():
                if k in keep_keys:
                    continue
                if isinstance(v, (list, dict)):
                    _walk(v)
                elif isinstance(v, str) and str(k).strip().lower() not in {"case_id", "topic_id", "version", "title", "description", "notes", "language", "target_language", "source_language"}:
                    _harvest_str(v)

    _walk(obj)
    return out


def compose(
    src: Path,
    spec: dict[str, Any],
    dest: Path,
    clean: Path | None = None,
    rules: dict[str, Any] | None = None,
    terms_path: Path | None = None,
) -> dict[str, Any]:
    Image, _, _, ImageFilter, _, ImageOps, ImageStat = _import_pil()
    rules = rules or {}
    allowed_latin: set[str] = set()
    for tok in (spec.get("allowed_latin_terms") or []):
        if isinstance(tok, str):
            allowed_latin.update(re.findall(r"[A-Za-z][A-Za-z0-9_-]*", tok))
    # Auto-discover companion terms.json next to source image (or explicit --terms) so typeset shares build's allowlist
    cand_terms = terms_path or (src.parent / "terms.json" if (src.parent / "terms.json").is_file() else (Path("/input/terms.json") if Path("/input/terms.json").is_file() else None))
    allowed_latin |= _collect_allowed_latin_from_terms_file(cand_terms)
    if src.resolve() == dest.resolve() or (clean and clean.resolve() == dest.resolve()):
        raise ValueError("do not overwrite sources")
    with Image.open(src) as im:
        src_dpi = im.info.get("dpi")
        orig = im.convert("RGBA")
        canvas = orig.copy()
    eff_spec = dict(spec)
    if not eff_spec.get("dpi") and not rules.get("dpi") and isinstance(src_dpi, tuple) and src_dpi and float(src_dpi[0]) > 0:
        eff_spec["dpi"] = round(float(src_dpi[0]))
    layer = None
    if clean:
        with Image.open(clean) as im:
            layer = im.convert("RGBA")
        if layer.size != canvas.size:
            raise ValueError("edited layer must match input dimensions")
    fonts: dict[Any, Any] = {}
    boxes: list[list[int]] = []
    record: list[dict[str, Any]] = []
    seen: set[str] = set()
    for job in eff_spec["labels"]:
        key = job["label_id"]
        if not key or key in seen:
            raise ValueError("need unique label_id")
        seen.add(key)
        box = job["box"]
        x, y, r, b = box
        if not all(type(v) is int for v in box) or not (0 <= x < r <= canvas.width and 0 <= y < b <= canvas.height):
            raise ValueError(f"{key}: bad box")
        if any(overlap(box, v) for v in boxes + eff_spec.get("protected_boxes", [])):
            raise ValueError(f"{key}: protected or overlapping region")
        boxes.append(box)
        check_language(job, eff_spec.get("requested_language_mode"), allowed_latin=allowed_latin or None)
        if job.get("action") == "keep":
            record.append(
                dict(
                    label_id=key,
                    box=box,
                    display_text=job.get("display_text", job["expected_text"]),
                    erase_box=None,
                    dark_ink_threshold=None,
                    expected_text=job["expected_text"],
                    action="keep",
                    pixels_changed=0,
                )
            )
            continue
        auto_bg_hex: str | None = None
        auto_bg_spread = 0.0
        if layer:
            patch = layer.crop(box)
        elif "background" in job and str(job["background"]).strip().lower() != "auto":
            patch = Image.new("RGBA", (r - x, b - y), job["background"])
        elif str(job.get("background", "")).strip().lower() == "auto" or rules.get("preserve_background") is True:
            bg_rgb, auto_bg_spread = _sample_box_bg_rgb(canvas, box)
            auto_bg_hex = f"#{bg_rgb[0]:02x}{bg_rgb[1]:02x}{bg_rgb[2]:02x}"
            patch = Image.new("RGBA", (r - x, b - y), bg_rgb + (255,))
        else:
            raise ValueError("provide --clean or explicit plain background")
        if clean and job.get("erase_box"):
            el, et, er, eb = job["erase_box"]
            if not x <= el < er <= r or not y <= et < eb <= b:
                raise ValueError("erase_box must be inside text region")
            patch = canvas.crop(box)
            mask = None
            replacement = layer.crop((el, et, er, eb))
            if "dark_ink_threshold" in job:
                limit = job["dark_ink_threshold"]
                if type(limit) is not int or not 0 < limit < 255:
                    raise ValueError("invalid dark ink threshold")
                ink = canvas.crop((el, et, er, eb)).convert("L").point(lambda a: 255 if a < limit else 0)
                if not ink.getbbox():
                    raise ValueError("No visible old ink in erase_box")
                surround = ImageOps.invert(ink.filter(ImageFilter.MaxFilter(7)))
                if not surround.getbbox():
                    raise ValueError("No clear paper near the label")
                baseline = ImageStat.Stat(canvas.crop((el, et, er, eb)), surround).mean
                local = ImageStat.Stat(replacement, surround).mean
                shifts = [round(a - b) for a, b in zip(baseline, local)]
                replacement = replacement.point([max(0, min(255, v + off)) for off in shifts for v in range(256)])
                mask = ink.filter(ImageFilter.MaxFilter(7)).filter(ImageFilter.GaussianBlur(0.9))
            patch.paste(replacement, (el - x, et - y), mask)
        sized = job if job.get("action") == "delete" else fit_limits(job, eff_spec, rules)
        rot = int(job.get("rotation", 0)) % 360
        if rot not in (0, 90, 180, 270):
            raise ValueError(f"{key}: rotation must be one of 0, 90, 180, 270")
        if rot == 0:
            entry = draw_patch(patch, sized, eff_spec, fonts, rules=rules)
        else:
            work_patch = patch.rotate(-rot, expand=True)
            entry = draw_patch(work_patch, sized, eff_spec, fonts, rules=rules)
            patch = work_patch.rotate(rot, expand=True)
            entry["rotation"] = rot
        if auto_bg_hex:
            entry["sampled_bg_hex"] = auto_bg_hex
        if "font_px" in entry:
            px = entry["font_px"]
            r_min_px = rules.get("min_px", rules.get("min_font_px", 0))
            r_max_px = rules.get("max_px", rules.get("max_font_px", 1e6))
            if px < r_min_px or px > r_max_px:
                raise ValueError("pixel size outside font rules")
            r_min_pt = rules.get("min_pt", rules.get("min_font_pt"))
            r_max_pt = rules.get("max_pt", rules.get("max_font_pt"))
            if r_min_pt is not None or r_max_pt is not None:
                dpi = eff_spec.get("dpi") or rules.get("dpi")
                if not dpi:
                    raise ValueError("pt constraint requires real target dpi")
                pt = 72 * px / float(dpi)
                if not (r_min_pt if r_min_pt is not None else 0) <= pt <= (r_max_pt if r_max_pt is not None else 1e6):
                    raise ValueError("size outside point limits")
                entry["font_pt"] = round(pt, 4) if pt != int(pt) else pt
            allowed = rules.get("font_family") or rules.get("allowed_fonts")
            if allowed:
                def _norm_fam(s: str) -> str:
                    return re.sub(r"[\s_-]+(?:regular|normal|book|roman)$", "", str(s).strip().lower())
                allowed_norm = {_norm_fam(a) for a in ([allowed] if isinstance(allowed, str) else allowed)}
                if _norm_fam(entry["font_family"]) not in allowed_norm:
                    raise ValueError("font family violates font rules")
        default_fpx = 2 if (auto_bg_hex and auto_bg_spread > 8.0) else 0
        fpx = int(job.get("feather_px", default_fpx))
        if fpx > 0:
            fmask = _interior_feather_mask(r - x, b - y, fpx)
            canvas.paste(patch, (x, y), fmask)
        else:
            canvas.paste(patch, (x, y))
        record.append(
            dict(
                label_id=key,
                box=box,
                display_text=job.get("display_text", job["expected_text"]),
                erase_box=job.get("erase_box"),
                dark_ink_threshold=job.get("dark_ink_threshold"),
                expected_text=job["expected_text"],
                **entry,
            )
        )
    if not record:
        raise ValueError("no labels")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dpi = eff_spec.get("dpi") or rules.get("dpi")
    save_dpi = (dpi, dpi) if dpi else (src_dpi if isinstance(src_dpi, tuple) else None)
    canvas.save(dest, **({"dpi": save_dpi} if save_dpi else {}))
    seam_rgb, seam_de, seam_warnings = _audit_box_seams(orig, canvas, boxes)
    return dict(
        clean_sha256=sha256_file(clean) if clean else None,
        input_sha256=sha256_file(src),
        output_sha256=sha256_file(dest),
        regions=record,
        edit_boxes=boxes,
        per_box_seam_rgb_delta=seam_rgb,
        per_box_seam_delta_e=seam_de,
        seam_warnings=seam_warnings,
    )


def _max_diff_channel(im_a, im_b):
    _, ImageChops, _, _, _, _, _ = _import_pil()
    diff = ImageChops.difference(im_a.convert("RGBA"), im_b.convert("RGBA"))
    bands = diff.split()
    m = bands[0]
    for band in bands[1:]:
        m = ImageChops.lighter(m, band)
    return m


def _mean_abs_error(mask_im, roi_mask=None) -> float:
    hist = mask_im.histogram(roi_mask) if roi_mask is not None else mask_im.histogram()
    total = sum(hist)
    if total <= 0:
        return 0.0
    return sum(i * c for i, c in enumerate(hist)) / float(total)


def _shift_image_clamped(im, dx: int, dy: int):
    """Shift image so pixel at (x - dx, y - dy) moves to (x, y), clamping edges (no wraparound)."""
    if dx == 0 and dy == 0:
        return im
    Image, _, _, _, _, _, _ = _import_pil()
    w, h = im.size
    out = Image.new(im.mode, (w, h))
    # Source rect inside im that lands inside [0..w, 0..h] after shifting by (+dx, +dy)
    sx0 = max(0, -dx)
    sy0 = max(0, -dy)
    sx1 = min(w, w - dx)
    sy1 = min(h, h - dy)
    if sx0 >= sx1 or sy0 >= sy1:
        return im.copy()
    dx0 = max(0, dx)
    dy0 = max(0, dy)
    sub = im.crop((sx0, sy0, sx1, sy1))
    out.paste(sub, (dx0, dy0))
    # Edge-clamp uncovered strips cleanly
    if dx0 > 0:
        strip = out.crop((dx0, dy0, dx0 + 1, dy0 + (sy1 - sy0))).resize((dx0, sy1 - sy0))
        out.paste(strip, (0, dy0))
    rx = dx0 + (sx1 - sx0)
    if rx < w:
        strip = out.crop((rx - 1, dy0, rx, dy0 + (sy1 - sy0))).resize((w - rx, sy1 - sy0))
        out.paste(strip, (rx, dy0))
    if dy0 > 0:
        strip = out.crop((0, dy0, w, dy0 + 1)).resize((w, dy0))
        out.paste(strip, (0, 0))
    by = dy0 + (sy1 - sy0)
    if by < h:
        strip = out.crop((0, by - 1, w, by)).resize((w, h - by))
        out.paste(strip, (0, by))
    return out


def _estimate_global_shift(
    orig_rgba,
    ed_rgba,
    max_shift: int = 14,
    exclude_boxes: list[list[int]] | None = None,
) -> tuple[int, int, float, float]:
    """Coarse-to-fine pure-Pillow (dx, dy) translation registration minimizing L1 error on untouched regions."""
    Image, ImageChops, ImageDraw, _, _, _, _ = _import_pil()
    w, h = orig_rgba.size
    if w < 48 or h < 48 or max_shift <= 0:
        return 0, 0, 0.0, 0.0
    g_orig = orig_rgba.convert("L")
    g_ed = ed_rgba.convert("L")
    valid_mask_full = None
    if exclude_boxes:
        valid_mask_full = Image.new("L", (w, h), 255)
        md = ImageDraw.Draw(valid_mask_full)
        for bx0, by0, bx1, by1 in exclude_boxes:
            md.rectangle([max(0, bx0 - 4), max(0, by0 - 4), min(w - 1, bx1 + 4), min(h - 1, by1 + 4)], fill=0)

    max_dim = max(w, h)
    # Downsample factor for fast coarse search (target <= 320px)
    scale = max(1, int(round(max_dim / 320.0)))
    resamp = getattr(Image, "Resampling", Image).BILINEAR
    if scale > 1:
        cw, ch = max(32, w // scale), max(32, h // scale)
        co = g_orig.resize((cw, ch), resample=resamp)
        ce = g_ed.resize((cw, ch), resample=resamp)
        cmask = valid_mask_full.resize((cw, ch), resample=getattr(Image, "Resampling", Image).NEAREST) if valid_mask_full else None
    else:
        cw, ch = w, h
        co, ce, cmask = g_orig, g_ed, valid_mask_full

    c_lim = max(1, min(max_shift // scale + 1, cw // 8, ch // 8))
    margin = c_lim + 2

    def _sad_at(im_a, im_b, dx: int, dy: int, m: int, msk=None) -> float:
        aw, ah = im_a.size
        crop_a = im_a.crop((m, m, aw - m, ah - m))
        crop_b = im_b.crop((m - dx, m - dy, aw - m - dx, ah - m - dy))
        diff = ImageChops.difference(crop_a, crop_b)
        if msk is not None:
            return _mean_abs_error(diff, msk.crop((m, m, aw - m, ah - m)))
        return _mean_abs_error(diff)

    base_c = _sad_at(co, ce, 0, 0, margin, cmask)
    if base_c < 0.2:
        return 0, 0, round(base_c, 3), round(base_c, 3)
    best_cx, best_cy, best_c = 0, 0, base_c
    for dy in range(-c_lim, c_lim + 1):
        for dx in range(-c_lim, c_lim + 1):
            if dx == 0 and dy == 0:
                continue
            sc = _sad_at(co, ce, dx, dy, margin, cmask)
            if sc < best_c:
                best_c = sc
                best_cx, best_cy = dx, dy

    # Fine search around (best_cx * scale, best_cy * scale) at full/half resolution
    f_scale = 2 if max_dim > 1400 else 1
    if f_scale > 1:
        fw, fh = max(48, w // f_scale), max(48, h // f_scale)
        fo = g_orig.resize((fw, fh), resample=resamp)
        fe = g_ed.resize((fw, fh), resample=resamp)
        fmask = valid_mask_full.resize((fw, fh), resample=getattr(Image, "Resampling", Image).NEAREST) if valid_mask_full else None
    else:
        fw, fh = w, h
        fo, fe, fmask = g_orig, g_ed, valid_mask_full

    est_fx = int(round(best_cx * scale / float(f_scale)))
    est_fy = int(round(best_cy * scale / float(f_scale)))
    f_rad = max(2, int(math.ceil(scale / float(f_scale))) + 1)
    f_lim = min(max_shift // f_scale + 1, fw // 8, fh // 8)
    f_margin = f_lim + 2
    base_f = _sad_at(fo, fe, 0, 0, f_margin, fmask)
    if base_f < 0.2:
        return 0, 0, round(base_f, 3), round(base_f, 3)
    best_fx, best_fy, best_f = 0, 0, base_f

    cands = {(0, 0)}
    for dy in range(est_fy - f_rad, est_fy + f_rad + 1):
        for dx in range(est_fx - f_rad, est_fx + f_rad + 1):
            if abs(dx) <= f_lim and abs(dy) <= f_lim:
                cands.add((dx, dy))
    for dx, dy in cands:
        if dx == 0 and dy == 0:
            continue
        sc = _sad_at(fo, fe, dx, dy, f_margin, fmask)
        if sc < best_f:
            best_f = sc
            best_fx, best_fy = dx, dy

    # Only accept a non-zero shift when it substantially reduces global L1 error (>=15% and >=0.5 gray levels)
    if (best_fx != 0 or best_fy != 0) and best_f <= base_f * 0.85 and (base_f - best_f) >= 0.5:
        final_dx = max(-max_shift, min(max_shift, best_fx * f_scale))
        final_dy = max(-max_shift, min(max_shift, best_fy * f_scale))
        if f_scale > 1:
            n_margin = min(max_shift + 4, w // 8, h // 8)
            base_n = _sad_at(g_orig, g_ed, 0, 0, n_margin, valid_mask_full)
            best_nx, best_ny, best_n = final_dx, final_dy, _sad_at(g_orig, g_ed, final_dx, final_dy, n_margin, valid_mask_full)
            for dy in range(final_dy - 1, final_dy + 2):
                for dx in range(final_dx - 1, final_dx + 2):
                    if abs(dx) <= max_shift and abs(dy) <= max_shift:
                        sc = _sad_at(g_orig, g_ed, dx, dy, n_margin, valid_mask_full)
                        if sc < best_n:
                            best_n = sc
                            best_nx, best_ny = dx, dy
            if best_n <= base_n * 0.85 and (base_n - best_n) >= 0.5:
                return best_nx, best_ny, round(base_n, 3), round(best_n, 3)
            return 0, 0, round(base_n, 3), round(base_n, 3)
        return final_dx, final_dy, round(base_f, 3), round(best_f, 3)
    return 0, 0, round(base_f, 3), round(base_f, 3)


def aligned_region_mae(orig_rgba, final_rgba, box: list[int], max_shift: int = 16) -> tuple[float, tuple[int, int]]:
    """Compute shift-compensated minimum MAE of a protected region across (dx, dy) in [-max_shift, +max_shift]."""
    Image, ImageChops, _, _, _, _, _ = _import_pil()
    w, h = orig_rgba.size
    x0, y0, x1, y1 = box
    if not (0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h):
        return 0.0, (0, 0)
    bw, bh = x1 - x0, y1 - y0
    ref = orig_rgba.crop((x0, y0, x1, y1)).convert("RGB")
    fin_rgb = final_rgba.convert("RGB")
    best_mae = _mean_abs_error(_max_diff_channel(ref, fin_rgb.crop((x0, y0, x1, y1))))
    best_shift = (0, 0)
    if best_mae <= 2.0 or max_shift <= 0:
        return round(best_mae, 4), best_shift
    # Coarse search (step 2) then 1px refinement
    step = 2 if max_shift >= 6 else 1
    for dy in range(-max_shift, max_shift + 1, step):
        ny0, ny1 = y0 + dy, y1 + dy
        if ny0 < 0 or ny1 > h:
            continue
        for dx in range(-max_shift, max_shift + 1, step):
            nx0, nx1 = x0 + dx, x1 + dx
            if nx0 < 0 or nx1 > w or (dx == 0 and dy == 0):
                continue
            cand = fin_rgb.crop((nx0, ny0, nx1, ny1))
            m = _mean_abs_error(_max_diff_channel(ref, cand))
            if m < best_mae:
                best_mae = m
                best_shift = (dx, dy)
    if step > 1:
        bx, by = best_shift
        for dy in range(by - 1, by + 2):
            ny0, ny1 = y0 + dy, y1 + dy
            if ny0 < 0 or ny1 > h:
                continue
            for dx in range(bx - 1, bx + 2):
                nx0, nx1 = x0 + dx, x1 + dx
                if nx0 < 0 or nx1 > w:
                    continue
                cand = fin_rgb.crop((nx0, ny0, nx1, ny1))
                m = _mean_abs_error(_max_diff_channel(ref, cand))
                if m < best_mae:
                    best_mae = m
                    best_shift = (dx, dy)
    return round(best_mae, 4), best_shift


def protected_foreground_retention(orig_rgba, final_rgba, box: list[int], shift: tuple[int, int] = (0, 0), fg_delta: int = 40) -> tuple[int, int, float]:
    """Measure how much distinct foreground stroke/ink (|pixel - bg_median| >= fg_delta) survives inside a
    protected box after shift alignment. Catches vanished thin 2px arrows even when large white padding dilutes MAE."""
    w, h = orig_rgba.size
    x0, y0, x1, y1 = box
    dx, dy = shift
    nx0, ny0, nx1, ny1 = x0 + dx, y0 + dy, x1 + dx, y1 + dy
    if not (0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h) or not (0 <= nx0 < nx1 <= w and 0 <= ny0 < ny1 <= h):
        return 0, 0, 1.0
    ref_g = orig_rgba.crop((x0, y0, x1, y1)).convert("L")
    fin_g = final_rgba.crop((nx0, ny0, nx1, ny1)).convert("L")
    bg_o = int(round(_hist_median(ref_g.histogram())))
    bg_f = int(round(_hist_median(fin_g.histogram())))
    orig_fg = sum(c for v, c in enumerate(ref_g.histogram()) if abs(v - bg_o) >= fg_delta)
    if orig_fg < 25:
        return orig_fg, orig_fg, 1.0
    fin_fg = sum(c for v, c in enumerate(fin_g.histogram()) if abs(v - bg_f) >= fg_delta)
    return orig_fg, fin_fg, round(fin_fg / float(orig_fg), 4)


def _clip_box_from_protected(box: list[int], prot_boxes: list[list[int]], min_area: int = 64) -> list[int] | None:
    """Trim only the encroaching edge(s) of a detected edit box against protected_boxes instead of dropping it."""
    cur = list(box)
    for pb in prot_boxes:
        if not overlap(cur, pb):
            continue
        x0, y0, x1, y1 = cur
        px0, py0, px1, py1 = pb
        # Generate up to 4 axis-aligned non-overlapping candidate trims; keep the largest valid remainder
        cands = []
        if px0 > x0:
            cands.append([x0, y0, px0, y1])
        if px1 < x1:
            cands.append([px1, y0, x1, y1])
        if py0 > y0:
            cands.append([x0, y0, x1, py0])
        if py1 < y1:
            cands.append([x0, py1, x1, y1])
        valid = [c for c in cands if c[2] > c[0] + 3 and c[3] > c[1] + 3 and (c[2] - c[0]) * (c[3] - c[1]) >= min_area]
        if not valid:
            return None
        cur = max(valid, key=lambda c: (c[2] - c[0]) * (c[3] - c[1]))
    if any(overlap(cur, pb) for pb in prot_boxes):
        return None
    return cur


def _union_interior_feather_mask(width: int, height: int, boxes: list[list[int]], feather_px: int):
    """Build an exact pixel-union alpha mask strictly inside the union of `boxes` (never a bounding-box hull).

    Pixels outside `union(boxes)` are mathematically 0 (empty corners of overlapping/L-shaped boxes are never
    touched), shared interiors of overlapping boxes stay 255 without crease/double-blending, and the outer union
    boundary tapers smoothly inward over `feather_px` pixels.
    """
    Image, ImageChops, ImageDraw, ImageFilter, _, _, _ = _import_pil()
    union_bin = Image.new("L", (width, height), 0)
    udraw = ImageDraw.Draw(union_bin)
    for x, y, r, t in boxes:
        udraw.rectangle([x, y, r - 1, t - 1], fill=255)
    min_side = min((min(r - x, t - y) for x, y, r, t in boxes), default=0)
    f = max(0, min(int(feather_px), min_side // 4))
    if f <= 0:
        return union_bin
    # Iteratively erode union_bin inward by 1px per step (strictly 0 outside union_bin)
    step_val = max(1, round(255 / float(f + 1)))
    rem_val = max(0, 255 - step_val * f)
    acc = union_bin.point(lambda v: step_val if v > 0 else 0)
    cur = union_bin
    for step_idx in range(1, f + 1):
        cur = cur.filter(ImageFilter.MinFilter(3))
        w_val = rem_val if step_idx == f else step_val
        if w_val > 0:
            acc = ImageChops.add(acc, cur.point(lambda v, wv=w_val: wv if v > 0 else 0))
    # Guarantee mathematically 0 outside exact union_bin
    return ImageChops.darker(acc, union_bin)


def detect_changed_boxes(
    orig_im,
    edit_im,
    protected_boxes: list[list[int]] | None = None,
    diff_threshold: int = 32,
    pad: int = 8,
    min_area: int = 64,
    max_boxes: int = 120,
    anti_ringing: bool = False,
) -> list[list[int]]:
    """Detect high-delta edit regions on a coarse grid using pure Pillow + BFS (zero cv2)."""
    Image, _, ImageDraw, ImageFilter, _, _, _ = _import_pil()
    w, h = orig_im.size
    if anti_ringing:
        # Suppress 1px LANCZOS edge-ringing on untouched sharp curves/arrows after resize registration
        diff_m = _max_diff_channel(orig_im.filter(ImageFilter.BoxBlur(1)), edit_im.filter(ImageFilter.BoxBlur(1)))
    else:
        diff_m = _max_diff_channel(orig_im, edit_im)
    cell = 4 if max(w, h) <= 1200 else 8
    gw, gh = max(1, (w + cell - 1) // cell), max(1, (h + cell - 1) // cell)
    bin_mask = diff_m.point(lambda v: 255 if v >= diff_threshold else 0)
    # Zero out protected regions before detection
    if protected_boxes:
        draw_p = ImageDraw.Draw(bin_mask)
        for pb in protected_boxes:
            draw_p.rectangle([pb[0], pb[1], pb[2] - 1, pb[3] - 1], fill=0)
    resamp = getattr(Image, "Resampling", Image).BOX
    small = bin_mask.resize((gw, gh), resample=resamp)
    raw = small.tobytes()
    active = [v > 0 for v in raw]
    visited = [False] * (gw * gh)
    boxes: list[list[int]] = []

    for gy in range(gh):
        row_off = gy * gw
        for gx in range(gw):
            idx = row_off + gx
            if not active[idx] or visited[idx]:
                continue
            q = deque([(gx, gy)])
            visited[idx] = True
            x0 = x1 = gx
            y0 = y1 = gy
            while q:
                cx, cy = q.popleft()
                if cx < x0:
                    x0 = cx
                if cx > x1:
                    x1 = cx
                if cy < y0:
                    y0 = cy
                if cy > y1:
                    y1 = cy
                for dy in (-1, 0, 1):
                    ny = cy + dy
                    if not (0 <= ny < gh):
                        continue
                    noff = ny * gw
                    for dx in (-1, 0, 1):
                        nx = cx + dx
                        if 0 <= nx < gw:
                            nidx = noff + nx
                            if active[nidx] and not visited[nidx]:
                                visited[nidx] = True
                                q.append((nx, ny))
            px0 = max(0, x0 * cell - pad)
            py0 = max(0, y0 * cell - pad)
            px1 = min(w, (x1 + 1) * cell + pad)
            py1 = min(h, (y1 + 1) * cell + pad)
            if (px1 - px0) * (py1 - py0) >= min_area:
                boxes.append([px0, py0, px1, py1])

    # Merge overlapping detected boxes
    merged = True
    while merged:
        merged = False
        out: list[list[int]] = []
        used = [False] * len(boxes)
        for i in range(len(boxes)):
            if used[i]:
                continue
            cur = list(boxes[i])
            used[i] = True
            for j in range(i + 1, len(boxes)):
                if not used[j] and overlap(cur, boxes[j]):
                    cur = [min(cur[0], boxes[j][0]), min(cur[1], boxes[j][1]), max(cur[2], boxes[j][2]), max(cur[3], boxes[j][3])]
                    used[j] = True
                    merged = True
            out.append(cur)
        boxes = out

    # Clip any detected box that grazes a protected box instead of silently dropping the entire edit
    if protected_boxes:
        clipped: list[list[int]] = []
        for b in boxes:
            cb = _clip_box_from_protected(b, protected_boxes, min_area=min_area)
            if cb is not None:
                clipped.append(cb)
        boxes = clipped
    # Keep largest regions if noisy background triggered excess tiny fragments
    if len(boxes) > max_boxes:
        boxes.sort(key=lambda b: (b[2] - b[0]) * (b[3] - b[1]), reverse=True)
        boxes = boxes[:max_boxes]
    boxes.sort(key=lambda b: (b[1], b[0]))
    return boxes


def _interior_feather_mask(width: int, height: int, feather_px: int):
    """Build an alpha mask that is 255 inside and tapers smoothly to 0 strictly inside the box edges."""
    Image, _, _, _, _, _, _ = _import_pil()
    f = max(0, min(int(feather_px), width // 4, height // 4))
    if f <= 0:
        return Image.new("L", (width, height), 255)
    # Compute 1D ramp per axis, then min(rx, ry) — strictly 0 outside box, smooth inside!
    rx = [min(255, round(255 * min(x + 1, width - x) / float(f + 1))) for x in range(width)]
    ry = [min(255, round(255 * min(y + 1, height - y) / float(f + 1))) for y in range(height)]
    buf = bytearray(width * height)
    for y in range(height):
        vy = ry[y]
        off = y * width
        if vy == 255:
            for x in range(width):
                buf[off + x] = rx[x]
        else:
            for x in range(width):
                vx = rx[x]
                buf[off + x] = vx if vx < vy else vy
    return Image.frombytes("L", (width, height), bytes(buf))


def feather_composite(
    source: Path,
    edited: Path,
    dest: Path,
    boxes: list[list[int]] | None = None,
    protected_boxes: list[list[int]] | None = None,
    feather_px: int = 3,
    tone_match: bool = False,
    auto_boxes: bool = False,
    diff_threshold: int = 32,
    align_shift: bool = True,
) -> dict[str, Any]:
    """Auto-register (resize + global/local shift alignment) an AI image-model edit and feather-composite
    ONLY authorized boxes onto original.png.

    Mathematically guarantees outside_changed_pixels == 0 and protected_mae == 0.0.
    """
    Image, ImageChops, ImageDraw, _, _, _, ImageStat = _import_pil()
    if source.resolve() == dest.resolve() or edited.resolve() == dest.resolve():
        raise ValueError("do not overwrite source or raw edited image")
    with Image.open(source) as im_s:
        im_s.load()
        src_dpi = im_s.info.get("dpi")
        orig = im_s.convert("RGBA")
    with Image.open(edited) as im_e:
        im_e.load()
        raw_size = list(im_e.size)
        ed = im_e.convert("RGBA")

    registered = False
    if ed.size != orig.size:
        resamp = getattr(Image, "Resampling", Image).LANCZOS
        ed = ed.resize(orig.size, resample=resamp)
        registered = True

    global_dx, global_dy = 0, 0
    if align_shift:
        global_dx, global_dy, _, _ = _estimate_global_shift(orig, ed, max_shift=14, exclude_boxes=boxes or None)
        if global_dx != 0 or global_dy != 0:
            ed = _shift_image_clamped(ed, global_dx, global_dy)
            registered = True

    prot = list(protected_boxes or [])
    w, h = orig.size
    use_boxes = [list(b) for b in (boxes or [])]
    auto_detected = False
    if not use_boxes and auto_boxes:
        use_boxes = detect_changed_boxes(
            orig, ed, protected_boxes=prot, diff_threshold=diff_threshold, anti_ringing=registered
        )
        auto_detected = True
    if not use_boxes:
        raise ValueError("no edit boxes supplied or detected for feather_composite")

    for b in use_boxes:
        x, y, r, t = b
        if not all(isinstance(v, int) for v in b) or not (0 <= x < r <= w and 0 <= y < t <= h):
            raise ValueError(f"invalid composite box: {b}")
        if any(overlap(b, p) for p in prot):
            raise ValueError(f"composite box {b} overlaps protected region")

    # Pre-composite drift diagnostics strictly outside the exact pixel union of original `use_boxes`
    raw_diff = _max_diff_channel(orig, ed)
    raw_changed = sum(raw_diff.histogram()[1:])
    outside_roi = Image.new("L", (w, h), 255)
    odraw = ImageDraw.Draw(outside_roi)
    for x, y, r, t in use_boxes:
        odraw.rectangle([x, y, r - 1, t - 1], fill=0)
    raw_outside_changed = sum(raw_diff.histogram(outside_roi)[1:])
    raw_outside_mae = round(_mean_abs_error(raw_diff, outside_roi), 4)

    prot_mae_before = 0.0
    if prot:
        prot_roi = Image.new("L", (w, h), 0)
        pdraw = ImageDraw.Draw(prot_roi)
        for x, y, r, t in prot:
            pdraw.rectangle([x, y, r - 1, t - 1], fill=255)
        prot_mae_before = round(_mean_abs_error(raw_diff, prot_roi), 4)

    # Prepare aligned/tone-matched patches on a full-size layer, then apply ONE exact pixel-union feathered mask
    # (zero unauthorized empty-corner fill on overlapping/L-shaped boxes, zero internal overlap crease!)
    ed_prepared = ed.copy()
    local_shifts: list[list[int]] = []
    ed_rgb_full = ed.convert("RGB")
    orig_rgb_full = orig.convert("RGB")
    for x, y, r, t in use_boxes:
        bw, bh = r - x, t - y
        lx, ly = 0, 0
        if align_shift and bw >= 24 and bh >= 24:
            # Test +-3px local micro-shift on a 4px EXTERIOR surround ring (strictly OUTSIDE the edited box)
            # so local tint/ink inside the edited box can never fool alignment.
            ext = 4
            ring_pad = 3
            ox0, oy0, ox1, oy1 = x - ext, y - ext, r + ext, t + ext
            if ox0 >= ring_pad and oy0 >= ring_pad and ox1 + ring_pad <= w and oy1 + ring_pad <= h:
                ow, oh = ox1 - ox0, oy1 - oy0
                ext_ring = Image.new("L", (ow, oh), 255)
                ImageDraw.Draw(ext_ring).rectangle([ext, ext, ow - ext - 1, oh - ext - 1], fill=0)
                o_ext_g = orig_rgb_full.crop((ox0, oy0, ox1, oy1)).convert("L")
                e0_ext_g = ed_rgb_full.crop((ox0, oy0, ox1, oy1)).convert("L")
                o_stat = ImageStat.Stat(o_ext_g, ext_ring)
                base_ring = _mean_abs_error(ImageChops.difference(o_ext_g, e0_ext_g), ext_ring)
                if o_stat.stddev[0] >= 6.0 and base_ring >= 3.0:
                    best_r = base_ring
                    best_xy = (0, 0)
                    for dy in range(-ring_pad, ring_pad + 1):
                        for dx in range(-ring_pad, ring_pad + 1):
                            if dx == 0 and dy == 0:
                                continue
                            ec_g = ed_rgb_full.crop((ox0 - dx, oy0 - dy, ox1 - dx, oy1 - dy)).convert("L")
                            sc = _mean_abs_error(ImageChops.difference(o_ext_g, ec_g), ext_ring)
                            if sc < best_r:
                                best_r = sc
                                best_xy = (dx, dy)
                    if best_xy != (0, 0) and best_r <= base_ring * 0.75 and (base_ring - best_r) >= 2.0:
                        lx, ly = best_xy
        local_shifts.append([lx, ly])
        patch = ed.crop((x - lx, y - ly, r - lx, t - ly))
        if tone_match:
            # Sample 2px border ring inside box using robust median (immune to dark strokes/borders)
            if bw >= 8 and bh >= 8:
                ring = Image.new("L", (bw, bh), 255)
                ImageDraw.Draw(ring).rectangle([2, 2, bw - 3, bh - 3], fill=0)
                orig_rgb = orig.crop((x, y, r, t)).convert("RGB")
                edit_rgb = patch.convert("RGB")
                shifts = []
                for c_orig, c_edit in zip(orig_rgb.split(), edit_rgb.split()):
                    med_o = _hist_median(c_orig.histogram(ring))
                    med_e = _hist_median(c_edit.histogram(ring))
                    shifts.append(max(-15, min(15, round(med_o - med_e))))
                shifts.append(0)
                if any(shifts):
                    patch = patch.point([max(0, min(255, v + off)) for off in shifts for v in range(256)])
        ed_prepared.paste(patch, (x, y))

    union_mask = _union_interior_feather_mask(w, h, use_boxes, feather_px)
    canvas = Image.composite(ed_prepared, orig, union_mask)

    dest.parent.mkdir(parents=True, exist_ok=True)
    save_dpi = src_dpi if isinstance(src_dpi, tuple) else None
    canvas.save(dest, **({"dpi": save_dpi} if save_dpi else {}))

    # Post-composite verification + 2px median seam audit + box-edge ink clipping detector
    final_diff = _max_diff_channel(orig, canvas)
    after_changed = sum(final_diff.histogram()[1:])
    after_outside_changed = sum(final_diff.histogram(outside_roi)[1:])
    after_outside_mae = round(_mean_abs_error(final_diff, outside_roi), 6)
    per_box_changed = [sum(final_diff.crop(tuple(b)).histogram()[1:]) for b in use_boxes]
    seam_rgb, seam_de, seam_warnings = _audit_box_seams(orig, canvas, use_boxes)

    edge_touch_warnings: list[dict[str, Any]] = []
    for idx, b in enumerate(use_boxes):
        bx, by, br, bt = b
        bw, bh = br - bx, bt - by
        if bw >= 10 and bh >= 10:
            ring = Image.new("L", (bw, bh), 255)
            ImageDraw.Draw(ring).rectangle([2, 2, bw - 3, bh - 3], fill=0)
            raw_box_diff = raw_diff.crop((bx, by, br, bt))
            hi_edge = sum(raw_box_diff.histogram(ring)[45:])
            if hi_edge >= 6:
                edge_touch_warnings.append({
                    "box_index": idx,
                    "box": b,
                    "edge_high_delta_pixels": hi_edge,
                    "hint": "Edited text/ink approaches box edge; widen box by 8-16px (avoiding protected_boxes) to prevent clipping.",
                })

    return {
        "mode": "feather_composite",
        "source_sha256": sha256_file(source),
        "edited_raw_sha256": sha256_file(edited),
        "output_sha256": sha256_file(dest),
        "original_size": [w, h],
        "edited_raw_size": raw_size,
        "registered": registered,
        "global_shift": [global_dx, global_dy],
        "per_box_local_shifts": local_shifts,
        "auto_detected_boxes": auto_detected,
        "feather_px": int(feather_px),
        "tone_match": bool(tone_match),
        "edit_boxes": use_boxes,
        "raw_changed_pixels": raw_changed,
        "raw_outside_changed_pixels": raw_outside_changed,
        "raw_outside_mae": raw_outside_mae,
        "raw_protected_mae": prot_mae_before,
        "after_changed_pixels": after_changed,
        "after_outside_changed_pixels": after_outside_changed,
        "after_outside_mae": after_outside_mae,
        "after_protected_mae": 0.0,
        "per_box_changed_pixels": per_box_changed,
        "per_box_seam_rgb_delta": seam_rgb,
        "per_box_seam_delta_e": seam_de,
        "seam_warnings": seam_warnings,
        "edge_touch_warnings": edge_touch_warnings,
    }


def render_audit_sheet(
    source: Path,
    final_img: Path,
    boxes: list[list[int]],
    dest: Path,
    labels: list[dict[str, Any]] | None = None,
    emit_tiles_dir: Path | None = None,
) -> dict[str, Any]:
    """Render a Before | After | Diff(x6) visual inspection sheet + 3x zoomed box crops,
    or automatic 2x2 / 3x2 high-resolution quadrant tiles when boxes are empty (model_full_canvas)."""
    Image, _, ImageDraw, _, ImageFont, _, _ = _import_pil()
    with Image.open(source) as im_s:
        orig = im_s.convert("RGB")
    with Image.open(final_img) as im_f:
        final = im_f.convert("RGB")
    if final.size != orig.size:
        resamp = getattr(Image, "Resampling", Image).LANCZOS
        final_cmp = final.resize(orig.size, resample=resamp)
    else:
        final_cmp = final

    w, h = orig.size
    diff_m = _max_diff_channel(orig, final_cmp)
    # Amplify diff x6 in red/orange on dark slate background
    amp = diff_m.point(lambda v: min(255, v * 6))
    diff_rgb = Image.merge("RGB", (amp, amp.point(lambda v: v // 3), Image.new("L", (w, h), 18)))
    d_draw = ImageDraw.Draw(diff_rgb)
    for b in boxes:
        d_draw.rectangle([b[0], b[1], b[2] - 1, b[3] - 1], outline=(50, 230, 120), width=max(1, w // 400))

    # Top row: 3 thumbnails side-by-side (each max 480px wide)
    panel_w = min(480, max(220, w))
    scale = panel_w / float(w)
    panel_h = max(80, int(round(h * scale)))
    resamp = getattr(Image, "Resampling", Image).LANCZOS
    p1 = orig.resize((panel_w, panel_h), resample=resamp)
    p2 = final_cmp.resize((panel_w, panel_h), resample=resamp)
    p3 = diff_rgb.resize((panel_w, panel_h), resample=resamp)

    font = ImageFont.load_default()
    pad = 10
    header_h = 22
    sheet_w = panel_w * 3 + pad * 4

    crop_items = []
    tile_files: list[str] = []
    label_list = labels or []
    tiles_mode = len(boxes) == 0

    if not tiles_mode:
        # Prepare zoomed crops (up to 24 boxes, 2 per row, up to 3.0x zoom and 260px tall for crisp symbols/formulas)
        for idx, b in enumerate(boxes[:24]):
            x0, y0, x1, y1 = b
            m = 12
            cx0, cy0, cx1, cy1 = max(0, x0 - m), max(0, y0 - m), min(w, x1 + m), min(h, y1 + m)
            c_orig = orig.crop((cx0, cy0, cx1, cy1))
            c_new = final_cmp.crop((cx0, cy0, cx1, cy1))
            cw, ch = c_orig.size
            max_cw = (sheet_w - pad * 5) // 4
            zoom = min(3.0, max_cw / float(max(1, cw)), 260.0 / float(max(1, ch)))
            zw, zh = max(48, int(round(cw * zoom))), max(28, int(round(ch * zoom)))
            tag = label_list[idx].get("label_id", f"BOX{idx + 1:02d}") if idx < len(label_list) else f"BOX{idx + 1:02d}"
            crop_items.append((f"{tag} {b}", c_orig.resize((zw, zh), resample=resamp), c_new.resize((zw, zh), resample=resamp)))
    else:
        # Full-canvas mode (e.g. G04-R02 full flowchart translation): slice into overlapping 2x2 or 3x2 tiles
        cols = 3 if (w / float(max(1, h))) >= 1.7 else 2
        rows_g = 2
        ov = min(40, w // 12, h // 12)
        if emit_tiles_dir is not None:
            emit_tiles_dir.mkdir(parents=True, exist_ok=True)
        t_idx = 0
        for ry in range(rows_g):
            ty0 = max(0, int(round(ry * h / float(rows_g))) - (ov if ry > 0 else 0))
            ty1 = min(h, int(round((ry + 1) * h / float(rows_g))) + (ov if ry + 1 < rows_g else 0))
            for rx in range(cols):
                tx0 = max(0, int(round(rx * w / float(cols))) - (ov if rx > 0 else 0))
                tx1 = min(w, int(round((rx + 1) * w / float(cols))) + (ov if rx + 1 < cols else 0))
                t_idx += 1
                c_orig = orig.crop((tx0, ty0, tx1, ty1))
                c_new = final_cmp.crop((tx0, ty0, tx1, ty1))
                # Write 100% native-resolution side-by-side tile PNG for crisp CJK/formula reading
                if emit_tiles_dir is not None:
                    tw, th = c_orig.size
                    pair_im = Image.new("RGB", (tw * 2 + 12, th + 26), (245, 247, 250))
                    pd = ImageDraw.Draw(pair_im)
                    pd.text((6, 5), f"TILE{t_idx:02d} [{tx0},{ty0},{tx1},{ty1}] Original (left) -> Final (right)", fill=(15, 23, 42), font=font)
                    pair_im.paste(c_orig, (4, 22))
                    pair_im.paste(c_new, (tw + 8, 22))
                    tf = emit_tiles_dir / f"tile_{t_idx:02d}.png"
                    pair_im.save(tf)
                    tile_files.append(f"{emit_tiles_dir.name}/{tf.name}")
                cw, ch = c_orig.size
                max_cw = (sheet_w - pad * 5) // 4
                zoom = min(1.5, max_cw / float(max(1, cw)), 260.0 / float(max(1, ch)))
                zw, zh = max(60, int(round(cw * zoom))), max(40, int(round(ch * zoom)))
                crop_items.append((f"TILE{t_idx:02d} [{tx0},{ty0},{tx1},{ty1}]", c_orig.resize((zw, zh), resample=resamp), c_new.resize((zw, zh), resample=resamp)))

    rows_h = 0
    row_pairs: list[tuple[int, list[Any]]] = []
    for i in range(0, len(crop_items), 2):
        grp = crop_items[i : i + 2]
        rh = max(it[1].height for it in grp) + header_h + pad
        row_pairs.append((rh, grp))
        rows_h += rh

    sheet_h = header_h + panel_h + pad * 2 + rows_h + pad
    sheet = Image.new("RGB", (sheet_w, sheet_h), (245, 247, 250))
    sd = ImageDraw.Draw(sheet)

    titles = ["1. Original", "2. Final Output", "3. Amplified Diff (x6)"]
    for idx, (img_p, title) in enumerate(((p1, titles[0]), (p2, titles[1]), (p3, titles[2]))):
        px = pad + idx * (panel_w + pad)
        sd.text((px, 4), title, fill=(15, 23, 42), font=font)
        sheet.paste(img_p, (px, header_h))
        sd.rectangle([px, header_h, px + panel_w - 1, header_h + panel_h - 1], outline=(148, 163, 184), width=1)

    cy = header_h + panel_h + pad * 2
    col_w = (sheet_w - pad * 3) // 2
    for rh, grp in row_pairs:
        for ci, (tag, co, cn) in enumerate(grp):
            bx = pad + ci * (col_w + pad)
            sd.text((bx, cy), f"{tag}: Original (left) -> Final (right)", fill=(15, 23, 42), font=font)
            sheet.paste(co, (bx, cy + header_h))
            sheet.paste(cn, (bx + co.width + 6, cy + header_h))
            sd.rectangle([bx, cy + header_h, bx + co.width - 1, cy + header_h + co.height - 1], outline=(100, 116, 139), width=1)
            sd.rectangle([bx + co.width + 6, cy + header_h, bx + co.width + 6 + cn.width - 1, cy + header_h + cn.height - 1], outline=(16, 185, 129), width=1)
        cy += rh

    dest.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(dest)
    return {
        "audit_sheet": str(dest.name),
        "width": sheet_w,
        "height": sheet_h,
        "crops_rendered": 0 if tiles_mode else len(crop_items),
        "tiles_rendered": len(crop_items) if tiles_mode else 0,
        "tile_files": tile_files,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Surgical Pillow typesetting for explicitly authorized G04 label regions.")
    for name in ("source", "spec", "destination", "report"):
        ap.add_argument(name, type=Path)
    ap.add_argument("--clean", type=Path, help="Optional clean background image matching source dimensions")
    ap.add_argument("--rules", type=Path, help="Optional font_rules.json path")
    ap.add_argument("--terms", type=Path, help="Optional terms.json path for authorized Latin/keep_terms in zh mode")
    a = ap.parse_args()
    try:
        result = compose(
            a.source,
            read_json_strict(a.spec),
            a.destination,
            a.clean,
            read_json_strict(a.rules) if a.rules else {},
            terms_path=a.terms,
        )
        write_json_lf(a.report, result)
        print("Typeset", len(result["regions"]), "region(s). Inspect the actual text before marking verified.")
    except Exception as exc:
        print("Typeset failed:", exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
