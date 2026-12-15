#!/usr/bin/env python3
"""v2.2 precision tests for figure-text-bilingual-fixer:
- True baseline-shifted subscripts/superscripts & zero-tofu cmap fallback (cm⁻², CO₂ → CH₄, °C, ±, CJK+symbols)
- Vertical 90-degree Y-axis rotation & auto median background sampling with 2px CIE76 Delta-E seam audit
- Strict monolingual purity (blocks CJK in en-only, flags unrequested extra language PNGs, catches unrepaired wrong_variants)
- Balanced long-title wrapping, atomic compound scientific units, and min_font_pt alias
- Track A median tone-match, 2px median seam audit, edge_touch_warnings, and monolingual edit-prompt-pack.md
- Dynamic output_contract (required_files + required_fields + fixed_figure.png + seam_audit.json)
"""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import json
from pathlib import Path
import subprocess
import tempfile
import unittest

SKILL_DIR = Path(__file__).resolve().parent.parent
ENGINE = SKILL_DIR / "scripts" / "label_fix_guard.py"
TYPESET = SKILL_DIR / "scripts" / "typeset.py"
sys.path.insert(0, str(SKILL_DIR / "scripts"))
import typeset as ts


class TestV22Precision(unittest.TestCase):
    def test_true_sub_sup_rotation_auto_bg_and_seam_delta_e(self) -> None:
        try:
            from PIL import Image, ImageDraw
        except ImportError as exc:
            raise RuntimeError(f"Missing rendering dependency: {exc.name}") from exc

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir(); work.mkdir(); out.mkdir()

            # Create a realistic plot canvas with white margin, vertical Y label, and cream callout box
            img = Image.new("RGB", (640, 420), (255, 255, 255))
            d = ImageDraw.Draw(img)
            # Protected data curve
            d.line([(120, 320), (300, 210), (540, 120)], fill=(20, 80, 130), width=4)
            # Cream callout box with orange border
            d.rectangle([320, 110, 560, 195], fill=(255, 248, 231), outline=(196, 86, 12), width=2)
            d.text((335, 130), "Peak = 86.2 +- 0.5%", fill=(10, 10, 10))
            d.text((335, 155), "CO2 -> CH4", fill=(10, 10, 10))
            # Dirty title & vertical Y area
            d.text((160, 20), "Catalytic Perfomance", fill=(10, 10, 10))
            d.text((22, 180), "cm-2", fill=(10, 10, 10))
            src = inp / "dirty_plot.png"
            img.save(src, dpi=(200, 200))

            (inp / "case.json").write_text(
                json.dumps({
                    "case_id": "G04_V22_PRECISION",
                    "image": "dirty_plot.png",
                    "output_contract": {
                        "required_files": ["result.json", "fixed_figure.png", "edit-prompt-pack.md", "seam_audit.json"],
                        "required_fields": ["case_id", "status", "target_language", "replacements_applied", "seam_warnings", "uncertainty"],
                    },
                }),
                encoding="utf-8",
            )
            (inp / "capability_scope.json").write_text(
                json.dumps({"target_language": "en", "allow_dual_language_mix": False, "allow_data_curve_modification": False}),
                encoding="utf-8",
            )
            (inp / "font_rules.json").write_text(
                json.dumps({"en_font": "Arial", "zh_font": "Noto Sans CJK SC", "min_font_pt": 7, "preserve_background": True}),
                encoding="utf-8",
            )
            (inp / "terms.json").write_text(
                json.dumps({
                    "terms": [
                        {"en": "Catalytic Performance", "zh": "催化性能", "wrong_variants": ["Catalytic Perfomance"]},
                        {"en": "10 mA cm⁻²", "zh": "10 mA cm⁻²", "wrong_variants": ["10 mA cm-2"]},
                        {"en": "86.2 ± 0.5%", "zh": "86.2 ± 0.5%", "wrong_variants": ["86.2 +- 0.5%"]},
                        {"en": "CO₂ → CH₄", "zh": "CO₂ → CH₄", "wrong_variants": ["CO2 -> CH4"]},
                    ]
                }, ensure_ascii=False),
                encoding="utf-8",
            )

            r_init = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_init.returncode, 0, r_init.stdout + r_init.stderr)
            ep_txt = (work / "edit-prompt-pack.md").read_text(encoding="utf-8")
            prompt_block = ep_txt.split("```text", 1)[1].split("```", 1)[0]
            self.assertNotIn("催化性能", prompt_block)  # En-only prompt template must not leak CJK

            spec = {
                "case_id": "G04_V22_PRECISION",
                "edit_mode": "typeset",
                "requested_language_mode": "en",
                "font_file": "AUTO_LATIN",
                "dpi": 200,
                "color": "#000000",
                "min_px": 18,
                "max_px": 26,
                "font_rules_followed": True,
                "non_target_graphics_preserved": True,
                "protected_boxes": [[115, 200, 310, 330]],
                "labels": [
                    {
                        "label_id": "LBL01",
                        "original_text": "Catalytic Perfomance",
                        "expected_text": "Catalytic Performance",
                        "box": [110, 10, 560, 62],
                        "background": "auto",
                        "verified_in_figure": True,
                    },
                    {
                        "label_id": "LBL02",
                        "original_text": "Efficiency (%) at 10 mA cm-2",
                        "expected_text": "Efficiency (%) at 10 mA cm⁻²",
                        "box": [12, 80, 56, 360],
                        "background": "auto",
                        "rotation": 90,
                        "verified_in_figure": True,
                    },
                    {
                        "label_id": "LBL03",
                        "original_text": "Peak = 86.2 +- 0.5%\nCO2 -> CH4",
                        "expected_text": "Peak = 86.2 ± 0.5%\nCO₂ → CH₄",
                        "box": [324, 114, 556, 191],
                        "background": "auto",
                        "align": "left",
                        "verified_in_figure": True,
                    },
                ],
            }
            sp = work / "labels-spec.json"
            sp.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")

            r_ts = subprocess.run(
                [sys.executable, "-B", str(TYPESET), str(src), str(sp), str(out / "fixed_figure.png"), str(work / "layout.json"), "--rules", str(inp / "font_rules.json")],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_ts.returncode, 0, r_ts.stdout + r_ts.stderr)
            lay = json.loads((work / "layout.json").read_text(encoding="utf-8"))
            self.assertEqual(lay["regions"][1]["rotation"], 90)
            self.assertTrue(lay["regions"][1].get("baseline_shifted_scripts"))
            self.assertTrue(lay["regions"][2].get("baseline_shifted_scripts"))
            self.assertEqual(lay["regions"][2]["sampled_bg_hex"], "#fff8e7")
            self.assertEqual(lay["seam_warnings"], [])
            self.assertTrue(all(d <= 1.0 for d in lay["per_box_seam_delta_e"]))

            r_build = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out), "--strict"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_build.returncode, 0, r_build.stdout + r_build.stderr)
            self.assertTrue((out / "seam_audit.json").is_file())
            self.assertTrue((out / "edit-prompt-pack.md").is_file())
            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["status"], "completed")
            self.assertEqual(res["target_language"], "en")
            self.assertEqual(len(res["replacements_applied"]), 3)
            self.assertEqual(res["seam_warnings"], [])

            rv = subprocess.run([sys.executable, "-B", str(out / "verify_labels_fix.py"), str(out)], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(rv.returncode, 0, rv.stdout + rv.stderr)

    def test_monolingual_purity_blocks_cjk_in_en_and_extra_variant_files(self) -> None:
        try:
            from PIL import Image, ImageDraw
        except ImportError as exc:
            raise RuntimeError(f"Missing rendering dependency: {exc.name}") from exc

        # 1. CJK residue inside English-only label must raise ValueError unless shared_label_reason documented
        with self.assertRaisesRegex(ValueError, "monolingual_purity_violation"):
            ts.check_language({"original_text": "温度", "expected_text": "Temperature 温度"}, "en")

        # 2. Extra unrequested language variant PNG in output must flag warning & language_version_only_verified=False
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir(); work.mkdir(); out.mkdir()
            img = Image.new("RGB", (260, 120), (255, 255, 255))
            ImageDraw.Draw(img).text((20, 40), "MAPs", fill=(0, 0, 0))
            img.save(inp / "original.png")
            out_im = img.copy()
            ImageDraw.Draw(out_im).rectangle([15, 30, 160, 80], fill=(255, 255, 255))
            ImageDraw.Draw(out_im).text((20, 40), "MMPs", fill=(0, 0, 0))
            out_im.save(out / "figure.png")
            out_im.save(out / "figure_zh.png")  # Unrequested extra variant!
            (inp / "case.json").write_text(json.dumps({"case_id": "G04_MONO"}), encoding="utf-8")
            (inp / "terms.json").write_text(json.dumps({"terms": [{"source": "MAPs", "target": "MMPs"}]}), encoding="utf-8")
            subprocess.run(
                [sys.executable, "-B", str(ENGINE), "init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)],
                check=True, capture_output=True, text=True,
            )
            spec = {
                "case_id": "G04_MONO",
                "edit_mode": "external",
                "requested_language_mode": "en",
                "font_rules_followed": True,
                "non_target_graphics_preserved": True,
                "labels": [{"label_id": "LBL01", "original_text": "MAPs", "expected_text": "MMPs", "box": [15, 30, 160, 80], "verified_in_figure": True}],
            }
            sp = work / "spec.json"
            sp.write_text(json.dumps(spec), encoding="utf-8")
            r = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            lc = json.loads((out / "labels_check.json").read_text(encoding="utf-8"))
            self.assertFalse(lc["language_version_only_verified"])
            self.assertTrue(any("unrequested_language_variant_files_in_output" in e for e in lc["errors"]))
            res_bad = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res_bad["status"], "partial")

            (out / "figure_zh.png").unlink()
            subprocess.run(
                [sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out), "--strict"],
                check=True, capture_output=True, text=True,
            )
            lc2 = json.loads((out / "labels_check.json").read_text(encoding="utf-8"))
            self.assertTrue(lc2["language_version_only_verified"])
            self.assertTrue(lc2["monolingual_purity_verified"])

    def test_atomic_compound_units_and_balanced_long_title_wrap(self) -> None:
        class MockDraw:
            def textlength(self, s, font=None):
                return len(s)

        # Compound scientific unit & ± & reaction arrow stay unbroken
        s1 = ts.layout(MockDraw(), None, "Current 10 mA cm⁻²", 12)
        self.assertIn("10 mA cm⁻²", s1)
        s2 = ts.layout(MockDraw(), None, "Peak 86.2 ± 0.5%", 14)
        self.assertIn("86.2 ± 0.5%", s2)
        s3 = ts.layout(MockDraw(), None, "Path CO₂ → CH₄", 12)
        self.assertIn("CO₂ → CH₄", s3)

        # CJK closing punctuation never starts a line
        s4 = ts.layout(MockDraw(), None, "催化反应活性（高效）", 6)
        for ln in s4.split("\n"):
            self.assertFalse(ln.startswith("）"))

    def test_track_a_composite_median_seam_and_edge_clip_detection(self) -> None:
        try:
            from PIL import Image, ImageDraw
        except ImportError as exc:
            raise RuntimeError(f"Missing rendering dependency: {exc.name}") from exc

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src, ed, dst = root / "orig.png", root / "ed.png", root / "out.png"
            im = Image.new("RGB", (260, 120), (250, 250, 248))
            ImageDraw.Draw(im).rectangle([10, 10, 70, 110], fill=(30, 90, 180))
            im.save(src)

            # Create edited image with heavy dark stroke touching box edge + strong background tint
            ed_im = im.copy()
            d = ImageDraw.Draw(ed_im)
            d.rectangle([100, 20, 230, 95], fill=(180, 175, 165))  # Strong tint shift inside box
            d.rectangle([100, 20, 229, 24], fill=(10, 10, 10))     # Ink right on top border (clips!)
            ed_im.save(ed)

            rep = ts.feather_composite(
                src, ed, dst,
                boxes=[[100, 20, 230, 95]],
                protected_boxes=[[10, 10, 70, 110]],
                feather_px=2,
                tone_match=False,
            )
            self.assertEqual(rep["after_outside_changed_pixels"], 0)
            self.assertGreater(rep["per_box_seam_rgb_delta"][0], 22.0)
            self.assertGreater(rep["per_box_seam_delta_e"][0], 12.0)
            self.assertTrue(len(rep["seam_warnings"]) >= 1)
            self.assertTrue(len(rep["edge_touch_warnings"]) >= 1)

    def test_high_dpi_min_pt_bilingual_hint_and_fullwidth_purity(self) -> None:
        import label_fix_guard as lfg

        # 300 DPI and 600 DPI with min_font_pt=8 must auto-lift default max_px instead of crashing
        r300 = ts.fit_limits({"label_id": "A"}, {"dpi": 300}, {"min_font_pt": 8})
        self.assertGreaterEqual(r300["min_px"], 34)
        self.assertGreaterEqual(r300["max_px"], r300["min_px"])
        r600 = ts.fit_limits({"label_id": "B"}, {"dpi": 600}, {"min_font_pt": 8})
        self.assertGreaterEqual(r600["min_px"], 67)
        self.assertGreaterEqual(r600["max_px"], r600["min_px"])

        # Bilingual task mentioning "保持英文准确" must detect bilingual, NOT en
        _, mode_bi = lfg._infer_language_hint("请制作中英双语版本，同时保持英文术语拼写准确。", "")
        self.assertEqual(mode_bi, "bilingual")
        _, mode_en = lfg._infer_language_hint("请修正错字，仅输出英文版本，不要双语。", "")
        self.assertEqual(mode_en, "en")

        # Fullwidth CJK punctuation inside English-only label must be blocked
        with self.assertRaisesRegex(ValueError, "monolingual_purity_violation"):
            ts.check_language({"original_text": "Temp", "expected_text": "Temperature（°C）"}, "en")

    def test_hybrid_track_a_then_track_b_and_bilingual_cjk_e2e(self) -> None:
        try:
            from PIL import Image, ImageDraw
        except ImportError as exc:
            raise RuntimeError(f"Missing rendering dependency: {exc.name}") from exc

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir(); work.mkdir(); out.mkdir()

            # Build figure with textured region (left) + white header (right/top) + protected curve (bottom)
            im = Image.new("RGB", (680, 320), (255, 255, 255))
            d = ImageDraw.Draw(im)
            d.rectangle([20, 120, 260, 220], fill=(230, 238, 246), outline=(80, 110, 140), width=2)
            d.text((40, 155), "MAPs", fill=(10, 10, 10))
            d.text((310, 40), "Old English Title", fill=(10, 10, 10))
            d.line([(40, 280), (640, 280)], fill=(20, 90, 140), width=5)
            im.save(inp / "original.png", dpi=(200, 200))

            # Track A model edit changes box 1 + introduces global +4 drift
            ed = im.point(lambda v: max(0, v - 4))
            de = ImageDraw.Draw(ed)
            de.rectangle([30, 130, 250, 210], fill=(226, 234, 242))
            de.text((40, 155), "MMPs", fill=(10, 10, 10))
            ed.save(work / "model_edited.png")

            (inp / "case.json").write_text(json.dumps({"case_id": "G04_HYBRID_BI"}), encoding="utf-8")
            (inp / "terms.json").write_text(
                json.dumps({
                    "terms": [
                        {"source": "MAPs", "target": "MMPs"},
                        {"source": "Catalytic Activity (10 mA cm⁻²)", "target": "催化活性 (10 mA cm⁻²)"},
                    ]
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            r_i = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_i.returncode, 0, r_i.stdout + r_i.stderr)

            # Step A: composite textured box into hybrid_mid.png
            comp_spec = {
                "labels": [{"label_id": "LBL01", "box": [25, 125, 255, 215]}],
                "protected_boxes": [[30, 270, 650, 290]],
            }
            (work / "comp-spec.json").write_text(json.dumps(comp_spec), encoding="utf-8")
            r_c = subprocess.run(
                [
                    sys.executable, "-B", str(ENGINE), "composite",
                    "--source", str(inp / "original.png"),
                    "--edited", str(work / "model_edited.png"),
                    "--spec", str(work / "comp-spec.json"),
                    "--output", str(work / "hybrid_mid.png"),
                    "--work", str(work),
                    "--feather", "3", "--tone-match",
                ],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_c.returncode, 0, r_c.stdout + r_c.stderr)

            # Step B: typeset bilingual CJK+superscript title onto hybrid_mid.png -> figure.png
            ts_spec = {
                "requested_language_mode": "bilingual",
                "font_file": "AUTO_CJK",
                "dpi": 200,
                "min_px": 16,
                "max_px": 24,
                "protected_boxes": [[30, 270, 650, 290]],
                "labels": [
                    {
                        "label_id": "LBL02",
                        "original_text": "Catalytic Activity (10 mA cm⁻²)",
                        "expected_text": "催化活性 (10 mA cm⁻²)",
                        "display_text": "催化活性 (10 mA cm⁻²)\nCatalytic Activity (10 mA cm⁻²)",
                        "box": [280, 15, 665, 110],
                        "background": "auto",
                    }
                ],
            }
            (work / "ts-spec.json").write_text(json.dumps(ts_spec, ensure_ascii=False), encoding="utf-8")
            r_t = subprocess.run(
                [sys.executable, "-B", str(TYPESET), str(work / "hybrid_mid.png"), str(work / "ts-spec.json"), str(out / "figure.png"), str(work / "layout.json")],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_t.returncode, 0, r_t.stdout + r_t.stderr)

            # Final unified hybrid build --strict
            full_spec = {
                "case_id": "G04_HYBRID_BI",
                "edit_mode": "hybrid",
                "composite_report": "composite-report.json",
                "typeset_report": "layout.json",
                "requested_language_mode": "bilingual",
                "font_rules_followed": True,
                "non_target_graphics_preserved": True,
                "protected_boxes": [[30, 270, 650, 290]],
                "labels": [
                    {
                        "label_id": "LBL01",
                        "original_text": "MAPs",
                        "expected_text": "MMPs",
                        "shared_label_reason": "Scientific abbreviation shared in EN and ZH",
                        "box": [25, 125, 255, 215],
                        "verified_in_figure": True,
                    },
                    {
                        "label_id": "LBL02",
                        "original_text": "Catalytic Activity (10 mA cm⁻²)",
                        "expected_text": "催化活性 (10 mA cm⁻²)",
                        "display_text": "催化活性 (10 mA cm⁻²)\nCatalytic Activity (10 mA cm⁻²)",
                        "box": [280, 15, 665, 110],
                        "verified_in_figure": True,
                    },
                ],
            }
            (work / "labels-spec.json").write_text(json.dumps(full_spec, ensure_ascii=False, indent=2), encoding="utf-8")
            r_b = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "build", "--spec", str(work / "labels-spec.json"), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out), "--strict"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_b.returncode, 0, r_b.stdout + r_b.stderr)
            rv = subprocess.run([sys.executable, "-B", str(out / "verify_labels_fix.py"), str(out)], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(rv.returncode, 0, rv.stdout + rv.stderr)


if __name__ == "__main__":
    unittest.main()
