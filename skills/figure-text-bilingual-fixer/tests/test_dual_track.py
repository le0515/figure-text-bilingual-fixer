#!/usr/bin/env python3
"""Dual-track v2.0 tests: font discovery, coordinate grid, zero-drift feather_composite, auto-boxes,
reference glossary exclusions, model_full_canvas MAE guard, audit sheet, and non-blocking convergence."""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import contextlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

SKILL_DIR = Path(__file__).resolve().parent.parent
ENGINE = SKILL_DIR / "scripts" / "label_fix_guard.py"
sys.path.insert(0, str(SKILL_DIR / "scripts"))
import label_fix_guard as guard
import typeset as ts


def _make_diagram(path: Path, size: tuple[int, int] = (600, 220)):
    try:
        with contextlib.redirect_stdout(sys.stderr):
            from PIL import Image, ImageDraw
    except ImportError as exc:
        raise RuntimeError(f"Missing rendering dependency: {exc.name}") from exc
    im = Image.new("RGB", size, (250, 250, 248))
    d = ImageDraw.Draw(im)
    # Protected arrow in center
    d.line((240, 110, 340, 110), fill=(25, 110, 140), width=5)
    d.polygon([(336, 100), (355, 110), (336, 120)], fill=(25, 110, 140))
    # Two text boxes
    d.rectangle([20, 60, 210, 160], outline=(60, 80, 100), width=2)
    d.text((60, 100), "MAPs (old)", fill=(20, 30, 45))
    d.rectangle([380, 60, 570, 160], outline=(60, 80, 100), width=2)
    d.text((410, 100), "Old Threshold", fill=(20, 30, 45))
    im.save(path, dpi=(150, 150))
    return im


def _make_drifted_model_edit(orig_path: Path, edited_path: Path, resize_to: tuple[int, int] | None = None):
    """Simulate realistic AI image-model edit: real text change + global VAE drift (+5 RGB) + optional resize."""
    try:
        with contextlib.redirect_stdout(sys.stderr):
            from PIL import Image, ImageDraw
    except ImportError as exc:
        raise RuntimeError(f"Missing rendering dependency: {exc.name}") from exc
    with Image.open(orig_path) as raw:
        im = raw.convert("RGB")
    # Global +4 RGB diffusion drift across ENTIRE canvas (including arrow!)
    im = im.point(lambda v: min(255, max(0, v - 4 if v > 10 else v + 4)))
    d = ImageDraw.Draw(im)
    # Update box 1 text cleanly
    d.rectangle([30, 70, 200, 150], fill=(246, 246, 244))
    d.text((65, 100), "MMPs (fixed)", fill=(15, 25, 40))
    # Delete box 2 threshold cleanly
    d.rectangle([390, 70, 560, 150], fill=(246, 246, 244))
    if resize_to:
        resamp = getattr(Image, "Resampling", Image).LANCZOS
        im = im.resize(resize_to, resample=resamp)
    im.save(edited_path)


class TestDualTrackV2(unittest.TestCase):
    def test_init_generates_grid_and_discovers_fonts(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir()
            _make_diagram(inp / "original.png")
            (inp / "case.json").write_text(
                json.dumps({
                    "case_id": "G04_INIT_TEST",
                    "output_contract": {
                        "figure": {"type": "path", "required": True, "value": "figure.png"},
                        "labels_check": {"type": "path", "required": True, "value": "labels_check.json"},
                    },
                }),
                encoding="utf-8",
            )
            (inp / "task.md").write_text("请将图中 MAPs 修正为 MMPs，输出英文版本。", encoding="utf-8")
            (inp / "font_rules.json").write_text(json.dumps({"min_pt": 8, "max_pt": 18, "dpi": 150}), encoding="utf-8")
            (inp / "terms.json").write_text(json.dumps({"terms": [{"source": "MAPs", "target": "MMPs"}]}), encoding="utf-8")
            r = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertTrue((work / "grid_overlay.png").is_file())
            self.assertTrue((work / "material-index.json").is_file())
            self.assertTrue((out / "result.json").is_file())
            idx = json.loads((work / "material-index.json").read_text(encoding="utf-8"))
            self.assertEqual(idx["source_image"]["width"], 600)
            self.assertEqual(idx["source_image"]["height"], 220)
            self.assertTrue(idx["discovered_fonts"]["available"])
            starter = json.loads((work / "labels-spec.starter.json").read_text(encoding="utf-8"))
            self.assertNotEqual(starter["font_file"], "REPLACE_WITH_INSTALLED_FONT")

    def test_composite_eliminates_drift_and_resizes(self):
        """Track A E2E: resized model image with global canvas drift -> 0 outside drift + audit_sheet + strict BUILD PASS."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir(); work.mkdir(); out.mkdir()
            _make_diagram(inp / "original.png", (600, 220))
            # Model returned a DIFFERENT resolution (480x176) AND drifted every single pixel on canvas!
            _make_drifted_model_edit(inp / "original.png", work / "model_edited.png", resize_to=(480, 176))
            (inp / "case.json").write_text(
                json.dumps({
                    "case_id": "G04_TRACK_A",
                    "output_contract": {
                        "figure": {"type": "path", "required": True, "value": "figure.png"},
                        "labels_check": {"type": "path", "required": True, "value": "labels_check.json"},
                    },
                }),
                encoding="utf-8",
            )
            (inp / "terms.json").write_text(
                json.dumps({"terms": [{"source": "MAPs", "target": "MMPs"}, {"source": "UnusedTerm", "target": "未出现项"}]}),
                encoding="utf-8",
            )
            r_init = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_init.returncode, 0, r_init.stdout + r_init.stderr)

            spec = {
                "case_id": "G04_TRACK_A",
                "edit_mode": "model_composite",
                "composite_report": "composite-report.json",
                "requested_language_mode": "en",
                "font_rules_followed": True,
                "non_target_graphics_preserved": True,
                "protected_boxes": [[235, 95, 360, 125]],
                "not_in_figure_terms": [{"source": "UnusedTerm", "target": "未出现项", "reason": "Not present in original.png"}],
                "labels": [
                    {"label_id": "LBL01", "original_text": "MAPs", "expected_text": "MMPs", "box": [25, 65, 205, 155], "verified_in_figure": True},
                    {"label_id": "LBL02", "original_text": "Old Threshold", "expected_text": "", "action": "delete", "box": [385, 65, 565, 155], "verified_in_figure": True},
                ],
            }
            sp = work / "labels-spec.json"
            sp.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")

            r_comp = subprocess.run(
                [
                    sys.executable, "-B", str(ENGINE), "composite",
                    "--source", str(inp / "original.png"),
                    "--edited", str(work / "model_edited.png"),
                    "--spec", str(sp),
                    "--output", str(out / "figure.png"),
                    "--work", str(work),
                    "--feather", "3",
                    "--tone-match",
                ],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_comp.returncode, 0, r_comp.stdout + r_comp.stderr)
            comp_rep = json.loads((work / "composite-report.json").read_text(encoding="utf-8"))
            self.assertTrue(comp_rep["registered"])
            self.assertGreater(comp_rep["raw_outside_changed_pixels"], 50000)
            self.assertEqual(comp_rep["after_outside_changed_pixels"], 0)
            self.assertEqual(comp_rep["after_protected_mae"], 0.0)
            self.assertTrue((work / "audit_sheet.png").is_file())

            r_build = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out), "--strict"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_build.returncode, 0, r_build.stdout + r_build.stderr)
            rv = subprocess.run([sys.executable, "-B", str(out / "verify_labels_fix.py"), str(out)], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(rv.returncode, 0, rv.stdout + rv.stderr)

    def test_composite_auto_boxes_without_manual_coords(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir(); work.mkdir(); out.mkdir()
            _make_diagram(inp / "original.png", (600, 220))
            _make_drifted_model_edit(inp / "original.png", work / "model_edited.png")
            rep = ts.feather_composite(
                inp / "original.png",
                work / "model_edited.png",
                out / "figure.png",
                boxes=None,
                protected_boxes=[[235, 95, 360, 125]],
                auto_boxes=True,
                diff_threshold=32,
            )
            self.assertTrue(rep["auto_detected_boxes"])
            self.assertGreaterEqual(len(rep["edit_boxes"]), 2)
            self.assertEqual(rep["after_outside_changed_pixels"], 0)
            self.assertEqual(rep["after_protected_mae"], 0.0)

    def test_model_full_canvas_mode_guards_protected_mae(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir(); work.mkdir(); out.mkdir()
            _make_diagram(inp / "original.png", (600, 220))
            _make_drifted_model_edit(inp / "original.png", out / "figure.png")
            (inp / "case.json").write_text(json.dumps({"case_id": "G04_FULL"}), encoding="utf-8")
            spec = {
                "case_id": "G04_FULL",
                "edit_mode": "model_full_canvas",
                "requested_language_mode": "en",
                "font_rules_followed": True,
                "non_target_graphics_preserved": True,
                "protected_boxes": [[235, 95, 360, 125]],
                "max_protected_mae": 10.0,
                "labels": [
                    {"label_id": "LBL01", "original_text": "MAPs", "expected_text": "MMPs", "verified_in_figure": True},
                ],
            }
            sp = work / "labels-spec.json"
            sp.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
            # Mild +4 VAE drift -> passes protected MAE <= 10.0
            r_ok = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out), "--strict"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_ok.returncode, 0, r_ok.stdout + r_ok.stderr)
            # Tight MAE threshold (1.0) -> strict fails cleanly, non-strict converges rc=0 with status=partial
            spec["max_protected_mae"] = 1.0
            sp.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
            r_strict = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out), "--strict"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertNotEqual(r_strict.returncode, 0)
            r_soft = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_soft.returncode, 0)
            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["status"], "partial")


if __name__ == "__main__":
    unittest.main()
