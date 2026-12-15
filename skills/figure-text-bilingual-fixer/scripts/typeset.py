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
        "/System/Library/Fonts/Helvetica.ttc",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/calibri.ttf",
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
                    if any(k in name_low for k in ("cjk", "han", "wqy", "noto", "dejavu", "liberation", "arial", "sans", "droid")):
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
    latin_found.sort(key=lambda x: (not x["matches_rules"], "mono" in x["family"].lower(), x["family"].lower()))
    return {
        "available": True,
        "cjk": cjk_found[:8],
        "latin": latin_found[:8],
        "recommended_cjk": cjk_found[0] if cjk_found else None,
        "recommended_latin": latin_found[0] if latin_found else (cjk_found[0] if cjk_found else None),
    }


def _resolve_font_file(raw_font: str | None, text: str, rules: dict[str, Any] | None = None) -> tuple[str, int]:
    if raw_font and raw_font not in ("AUTO", "AUTO_CJK", "AUTO_LATIN", "REPLACE_WITH_INSTALLED_FONT"):
        return raw_font, 0
    allowed = (rules or {}).get("font_family") or (rules or {}).get("allowed_fonts")
    allowed_list = [allowed] if isinstance(allowed, str) else (list(allowed) if isinstance(allowed, list) else None)
    disc = discover_fonts(allowed_list)
    needs_cjk = (raw_font == "AUTO_CJK") or any("\u3400" <= ch <= "\u9fff" for ch in text)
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


def layout(draw, font, text: str, width: float) -> str:
    # Preserve numbers, units, Latin words and explicit newlines as atomic strings.
    rows = []
    for para in text.split("\n"):
        # Use nonbreaking spaces during line fitting, restoring original spaces at output.
        para = re.sub(
            r"(?<=\d) (?=(?:[fpnumkMμµ]?g|[fpnumkMμµ]?m|[mkμµ]?L|[pnuμµmkMG]?(?:W|V|A|Hz|Pa|J|Ω|mol|M)|°C|℃|%|s|min|h|ppm|ppb)(?:[/²³]|\b|$))",
            "\u00a0",
            para,
        )
        line = ""
        for token in re.findall(r"[ \t]+|[\u3400-\u9fff]|[^ \t\u3400-\u9fff]+", para):
            test = line + token
            if line and draw.textlength(test, font=font) > width:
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


def check_language(job: dict[str, Any], mode: str | None) -> None:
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
    lo = int(job.get("min_px", spec.get("min_px", 12)))
    hi = int(job.get("max_px", spec.get("max_px", 32)))
    lo = max(lo, math.ceil(rules.get("min_px", 1)))
    hi = min(hi, math.floor(rules.get("max_px", 1024)))
    if "min_pt" in rules or "max_pt" in rules:
        dpi = float(spec.get("dpi") or rules.get("dpi") or 0)
        if dpi <= 0 or not math.isfinite(dpi):
            raise ValueError("pt constraint requires real target dpi")
        if rules.get("dpi") and float(rules["dpi"]) != dpi:
            raise ValueError("conflicting DPI")
        if "min_pt" in rules:
            lo = max(lo, math.ceil(float(rules["min_pt"]) * dpi / 72 - 1e-9))
        if "max_pt" in rules:
            hi = min(hi, math.floor(float(rules["max_pt"]) * dpi / 72 + 1e-9))
    if not 1 <= lo <= hi <= 1024:
        raise ValueError("font constraints have no common size")
    return dict(job, min_px=lo, max_px=hi)


def draw_patch(patch, job: dict[str, Any], spec: dict[str, Any], fonts: dict[Any, Any]) -> dict[str, Any]:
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
        file, auto_idx = _resolve_font_file(raw_file, text)
        index = int(job.get("font_index", spec.get("font_index", auto_idx)))
    else:
        file = raw_file
        index = int(job.get("font_index", spec.get("font_index", 0)))
    draw = ImageDraw.Draw(patch)
    maximum = int(job.get("max_px", spec.get("max_px", 32)))
    minimum = int(job.get("min_px", spec.get("min_px", 12)))
    pad = int(spec.get("padding", 2))
    if not 1 <= minimum <= maximum <= 1024 or pad < 0:
        raise ValueError("invalid pixel size range")
    w, h = patch.width - 2 * pad, patch.height - 2 * pad
    glyphs = "not_checked"
    try:
        with contextlib.redirect_stdout(sys.stderr):
            from fontTools.ttLib import TTFont
        if (file, index) not in fonts:
            with TTFont(file, fontNumber=index, lazy=True) as f:
                fonts[file, index] = set(f.getBestCmap() or {})
        missing = sorted({ch for ch in text if not ch.isspace() and ord(ch) not in fonts[file, index]})
        if missing:
            raise ValueError("missing glyphs: " + "".join(missing))
        glyphs = "cmap"
    except ImportError:
        pass

    for size in range(maximum, minimum - 1, -1):
        font = ImageFont.truetype(file, size, index=index)
        lines = layout(draw, font, text, w)
        spacing = max(2, round(size * 0.18))
        opts = dict(font=font, spacing=spacing, align="center")
        l, t, r, b = draw.multiline_textbbox((0, 0), lines, **opts)
        if r - l > w or b - t > h:
            continue
        x, y = (patch.width - r + l) // 2 - l, (patch.height - b + t) // 2 - t
        prior = patch.copy()
        fill = job.get("color", spec.get("color", "#162B41"))
        draw.multiline_text((x, y), lines, fill=fill, **opts)

        def visible(img):
            return Image.alpha_composite(Image.new("RGBA", img.size, "white"), img).convert("RGB")

        diff = ImageChops.difference(visible(prior), visible(patch))
        if not diff.getbbox() or max(v for _, v in diff.getextrema()) < 24:
            raise ValueError("invisible or faint lettering")

        a = draw.multiline_textbbox((0, 0), "A", **opts)
        two = draw.multiline_textbbox((0, 0), "A\nA", **opts)
        step = two[3] - a[3]
        rows = lines.split("\n")
        spans = [draw.textbbox((0, y + i * step), row, font=font) for i, row in enumerate(rows)]
        mask = Image.new("L", patch.size, 0)
        ImageDraw.Draw(mask).multiline_text((x, y), lines, fill=255, **opts)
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
            start = max(top, spans[i - 1][3] if i else 0)
            stop = min(bottom, spans[i + 1][1] if i + 1 < len(spans) else patch.height)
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
        return dict(
            text=lines,
            contrast_p10_by_line=contrasts,
            min_contrast=floor,
            visible_pixels_by_line=counts,
            font_family=font.getname()[0],
            font_px=size,
            glyph_check=glyphs,
            local_ink_box=[x + l, y + t, x + r, y + b],
        )
    raise ValueError("text does not fit minimum size; adjust region or explicitly approved breaks")


def compose(src: Path, spec: dict[str, Any], dest: Path, clean: Path | None = None, rules: dict[str, Any] | None = None) -> dict[str, Any]:
    Image, _, _, ImageFilter, _, ImageOps, ImageStat = _import_pil()
    rules = rules or {}
    if src.resolve() == dest.resolve() or (clean and clean.resolve() == dest.resolve()):
        raise ValueError("do not overwrite sources")
    with Image.open(src) as im:
        src_dpi = im.info.get("dpi")
        canvas = im.convert("RGBA")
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
    for job in spec["labels"]:
        key = job["label_id"]
        if not key or key in seen:
            raise ValueError("need unique label_id")
        seen.add(key)
        box = job["box"]
        x, y, r, b = box
        if not all(type(v) is int for v in box) or not (0 <= x < r <= canvas.width and 0 <= y < b <= canvas.height):
            raise ValueError(f"{key}: bad box")
        if any(overlap(box, v) for v in boxes + spec.get("protected_boxes", [])):
            raise ValueError(f"{key}: protected or overlapping region")
        boxes.append(box)
        if layer:
            patch = layer.crop(box)
        elif "background" in job:
            patch = Image.new("RGBA", (r - x, b - y), job["background"])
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
        check_language(job, spec.get("requested_language_mode"))
        sized = job if job.get("action") == "delete" else fit_limits(job, spec, rules)
        entry = draw_patch(patch, sized, spec, fonts)
        if "font_px" in entry:
            px = entry["font_px"]
            if px < rules.get("min_px", 0) or px > rules.get("max_px", 1e6):
                raise ValueError("pixel size outside font rules")
            if "min_pt" in rules or "max_pt" in rules:
                dpi = spec.get("dpi") or rules.get("dpi")
                if not dpi:
                    raise ValueError("pt constraint requires real target dpi")
                pt = 72 * px / float(dpi)
                if not rules.get("min_pt", 0) <= pt <= rules.get("max_pt", 1e6):
                    raise ValueError("size outside point limits")
                entry["font_pt"] = pt
            allowed = rules.get("font_family") or rules.get("allowed_fonts")
            if allowed and entry["font_family"] not in ([allowed] if isinstance(allowed, str) else allowed):
                raise ValueError("font family violates font rules")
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
    dpi = spec.get("dpi") or rules.get("dpi")
    save_dpi = (dpi, dpi) if dpi else (src_dpi if isinstance(src_dpi, tuple) else None)
    canvas.save(dest, **({"dpi": save_dpi} if save_dpi else {}))
    return dict(
        clean_sha256=sha256_file(clean) if clean else None,
        input_sha256=sha256_file(src),
        output_sha256=sha256_file(dest),
        regions=record,
        edit_boxes=boxes,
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


def detect_changed_boxes(
    orig_im,
    edit_im,
    protected_boxes: list[list[int]] | None = None,
    diff_threshold: int = 32,
    pad: int = 8,
    min_area: int = 64,
    max_boxes: int = 40,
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

    # Drop any merged box that accidentally hits a protected box
    if protected_boxes:
        boxes = [b for b in boxes if not any(overlap(b, pb) for pb in protected_boxes)]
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
) -> dict[str, Any]:
    """Auto-register an AI image-model edit and feather-composite ONLY authorized boxes onto original.png.

    Mathematically guarantees outside_changed_pixels == 0 and protected_mae == 0.0.
    """
    Image, _, ImageDraw, _, _, _, ImageStat = _import_pil()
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

    for i, b in enumerate(use_boxes):
        x, y, r, t = b
        if not all(isinstance(v, int) for v in b) or not (0 <= x < r <= w and 0 <= y < t <= h):
            raise ValueError(f"invalid composite box: {b}")
        if any(overlap(b, p) for p in prot):
            raise ValueError(f"composite box {b} overlaps protected region")

    # Pre-composite drift diagnostics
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

    # Zero-drift back-composite strictly inside authorized boxes
    canvas = orig.copy()
    for x, y, r, t in use_boxes:
        patch = ed.crop((x, y, r, t))
        if tone_match:
            # Sample 2px border ring inside box using robust histogram median (immune to dark strokes/borders)
            bw, bh = r - x, t - y
            if bw >= 8 and bh >= 8:
                ring = Image.new("L", (bw, bh), 255)
                ImageDraw.Draw(ring).rectangle([2, 2, bw - 3, bh - 3], fill=0)
                orig_rgb = orig.crop((x, y, r, t)).convert("RGB")
                edit_rgb = patch.convert("RGB")

                def _med(hist: list[int]) -> int:
                    tot = sum(hist)
                    if not tot:
                        return 0
                    half = tot / 2.0
                    acc = 0
                    for idx_h, cnt in enumerate(hist):
                        acc += cnt
                        if acc >= half:
                            return idx_h
                    return 255

                shifts = [max(-15, min(15, _med(co.histogram(ring)) - _med(ce.histogram(ring)))) for co, ce in zip(orig_rgb.split(), edit_rgb.split())] + [0]
                if any(shifts):
                    patch = patch.point([max(0, min(255, v + off)) for off in shifts for v in range(256)])
        fmask = _interior_feather_mask(r - x, t - y, feather_px)
        canvas.paste(patch, (x, y), fmask)

    dest.parent.mkdir(parents=True, exist_ok=True)
    save_dpi = src_dpi if isinstance(src_dpi, tuple) else None
    canvas.save(dest, **({"dpi": save_dpi} if save_dpi else {}))

    # Post-composite verification
    final_diff = _max_diff_channel(orig, canvas)
    after_changed = sum(final_diff.histogram()[1:])
    after_outside_changed = sum(final_diff.histogram(outside_roi)[1:])
    after_outside_mae = round(_mean_abs_error(final_diff, outside_roi), 6)
    per_box_changed = [sum(final_diff.crop(tuple(b)).histogram()[1:]) for b in use_boxes]

    return {
        "mode": "feather_composite",
        "source_sha256": sha256_file(source),
        "edited_raw_sha256": sha256_file(edited),
        "output_sha256": sha256_file(dest),
        "original_size": [w, h],
        "edited_raw_size": raw_size,
        "registered": registered,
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
    }


def render_audit_sheet(
    source: Path,
    final_img: Path,
    boxes: list[list[int]],
    dest: Path,
    labels: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Render a Before | After | Diff(x6) visual inspection sheet + 2x zoomed crops of each edited box."""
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

    # Top row: 3 thumbnails side-by-side (each max 440px wide)
    panel_w = min(440, max(200, w))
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

    # Prepare zoomed crops (up to 20 boxes, 2 per row, up to 3.0x zoom and 240px height for crisp formulas/subscripts)
    crop_items = []
    label_list = labels or []
    for idx, b in enumerate(boxes[:20]):
        x0, y0, x1, y1 = b
        m = 10
        cx0, cy0, cx1, cy1 = max(0, x0 - m), max(0, y0 - m), min(w, x1 + m), min(h, y1 + m)
        c_orig = orig.crop((cx0, cy0, cx1, cy1))
        c_new = final_cmp.crop((cx0, cy0, cx1, cy1))
        cw, ch = c_orig.size
        max_cw = (sheet_w - pad * 5) // 4
        zoom = min(3.0, max_cw / float(max(1, cw)), 240.0 / float(max(1, ch)))
        zw, zh = max(40, int(round(cw * zoom))), max(24, int(round(ch * zoom)))
        tag = label_list[idx].get("label_id", f"BOX{idx + 1:02d}") if idx < len(label_list) else f"BOX{idx + 1:02d}"
        crop_items.append((tag, c_orig.resize((zw, zh), resample=resamp), c_new.resize((zw, zh), resample=resamp)))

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
    return {"audit_sheet": str(dest.name), "width": sheet_w, "height": sheet_h, "crops_rendered": len(crop_items)}


def main() -> int:
    ap = argparse.ArgumentParser(description="Surgical Pillow typesetting for explicitly authorized G04 label regions.")
    for name in ("source", "spec", "destination", "report"):
        ap.add_argument(name, type=Path)
    ap.add_argument("--clean", type=Path, help="Optional clean background image matching source dimensions")
    ap.add_argument("--rules", type=Path, help="Optional font_rules.json path")
    a = ap.parse_args()
    try:
        result = compose(
            a.source,
            read_json_strict(a.spec),
            a.destination,
            a.clean,
            read_json_strict(a.rules) if a.rules else {},
        )
        write_json_lf(a.report, result)
        print("Typeset", len(result["regions"]), "region(s). Inspect the actual text before marking verified.")
    except Exception as exc:
        print("Typeset failed:", exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
