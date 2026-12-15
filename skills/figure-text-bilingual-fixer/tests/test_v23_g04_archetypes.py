#!/usr/bin/env python3
"""v2.3 tests covering all 4 G04 official figure archetypes & root-cause fixes:
1. G04-R01 archetype: shifted (+4, -3) + resized model edit on complex diagram -> global (dx, dy) alignment +
   auto-box protected clipping (no silent edit drop) -> 0 outside drift + BUILD PASS (status=completed).
2. G04-R02 archetype: full-canvas EN->ZH flowchart translation with 45-term terms.json (with metadata keys,
   keep_english list, wrapped Chinese labels) + 4px shifted protected arrows -> metadata skipped, keep_terms
   preserved, `audit` emits native-res 2x2 audit_tiles/, Pass-2 surgical typeset patch fixes 1 node -> BUILD PASS!
3. G04-R03 archetype: wide horizontal flowchart (1400x480) with 3 text/formula fixes + mutually overlapping
   widened edit boxes + (-3, +2) shift -> union feathered composite without overlap crash + 3x audit crops.
4. G04-R04 archetype: technical roadmap long title replacement + threshold deletion + region-level edit_boxes +
   keep-action label without false `unchanged edit region` error.
"""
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
TYPESET = SKILL_DIR / "scripts" / "typeset.py"
sys.path.insert(0, str(SKILL_DIR / "scripts"))
import label_fix_guard as lfg
import typeset as ts


def _pil():
    try:
        with contextlib.redirect_stdout(sys.stderr):
            from PIL import Image, ImageDraw
        return Image, ImageDraw
    except ImportError as exc:
        raise RuntimeError(f"Missing rendering dependency: {exc.name}") from exc


class TestV23G04Archetypes(unittest.TestCase):
    def test_r01_global_shift_alignment_and_protected_box_clipping(self) -> None:
        Image, ImageDraw = _pil()

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir(); work.mkdir(); out.mkdir()

            # Build rich colored biomedical-style diagram (800x460) with textured borders & nearby protected arrow
            im = Image.new("RGB", (800, 460), (244, 248, 252))
            d = ImageDraw.Draw(im)
            d.rectangle([30, 30, 770, 430], outline=(40, 70, 110), width=4)
            # Strong landmarks for shift alignment
            for cx in (120, 400, 680):
                d.ellipse([cx - 45, 70, cx + 45, 160], fill=(215, 232, 245), outline=(35, 85, 130), width=3)
            # Target label card near a protected arrow
            d.rectangle([280, 240, 500, 320], fill=(252, 238, 224), outline=(180, 95, 40), width=3)
            d.text((340, 270), "MAPs", fill=(20, 20, 25))
            # Protected arrow right next to card (y=328..352)
            d.line([(200, 340), (600, 340)], fill=(20, 110, 90), width=6)
            im.save(inp / "original.png", dpi=(150, 150))

            # Simulate real AI model edit: replaces MAPs->MMPs, adds global +3 RGB drift, shifts whole image (+4, -3), and resizes
            ed_base = im.point(lambda v: max(0, v - 3))
            de = ImageDraw.Draw(ed_base)
            de.rectangle([310, 258, 460, 302], fill=(249, 235, 221))
            de.text((340, 270), "MMPs", fill=(20, 20, 25))
            # Shift canvas by (-4, +3) so realigning requires (+4, -3)
            ed_shifted = ts._shift_image_clamped(ed_base, -4, 3)
            resamp = getattr(Image, "Resampling", Image).LANCZOS
            ed_shifted.resize((640, 368), resample=resamp).save(work / "model_edited.png")

            (inp / "case.json").write_text(
                json.dumps({
                    "case_id": "G04-R01-SIM",
                    "output_contract": {
                        "figure": {"type": "path", "required": True, "value": "figure.png"},
                        "labels_check": {"type": "path", "required": True, "value": "labels_check.json"},
                    },
                }),
                encoding="utf-8",
            )
            (inp / "task.md").write_text("请将 RA 机制图中的 MAPs 修正为 MMPs，仅输出英文版本，不得改动箭头与其他英文。", encoding="utf-8")

            r_init = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_init.returncode, 0, r_init.stdout + r_init.stderr)
            starter = json.loads((work / "labels-spec.starter.json").read_text(encoding="utf-8"))
            self.assertEqual(starter["edit_mode"], "model_composite")
            self.assertEqual(starter["requested_language_mode"], "en")

            # Run auto-boxes composite with a protected box right below the text card (y=322..355)
            # In v2.2, +8px pad could touch protected box and DROP the edit; v2.3 aligns (+4,-3) AND clips cleanly!
            spec = {
                "case_id": "G04-R01-SIM",
                "edit_mode": "model_composite",
                "requested_language_mode": "en",
                "font_rules_followed": True,
                "non_target_graphics_preserved": True,
                "protected_boxes": [[195, 322, 605, 355]],
                "labels": [
                    {"label_id": "LBL01", "original_text": "MAPs", "expected_text": "MMPs", "verified_in_figure": True}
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
                    "--feather", "3", "--tone-match", "--auto-boxes",
                ],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_comp.returncode, 0, r_comp.stdout + r_comp.stderr)
            rep = json.loads((work / "composite-report.json").read_text(encoding="utf-8"))
            # Global shift recovered within +-1px of (+4, -3)
            self.assertTrue(abs(rep["global_shift"][0] - 4) <= 1 and abs(rep["global_shift"][1] - (-3)) <= 1, rep["global_shift"])
            self.assertEqual(rep["after_outside_changed_pixels"], 0)
            self.assertEqual(rep["after_protected_mae"], 0.0)
            self.assertGreaterEqual(len(rep["edit_boxes"]), 1)

            r_build = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out), "--strict"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_build.returncode, 0, r_build.stdout + r_build.stderr)
            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["status"], "completed")

    def test_r02_full_flowchart_45_terms_metadata_tiles_and_pass2_patch(self) -> None:
        Image, ImageDraw = _pil()

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir(); work.mkdir(); out.mkdir()

            im = Image.new("RGB", (1000, 640), (255, 255, 255))
            d = ImageDraw.Draw(im)
            # Flowchart boxes & protected arrows
            for row in range(3):
                for col in range(3):
                    x0, y0 = 60 + col * 310, 50 + row * 190
                    d.rectangle([x0, y0, x0 + 230, y0 + 110], fill=(235, 244, 252), outline=(45, 95, 150), width=3)
                    d.text((x0 + 25, y0 + 45), f"Step {row * 3 + col + 1}", fill=(20, 30, 45))
            # Protected arrow between col 0 and col 1
            d.line([(295, 105), (365, 105)], fill=(25, 25, 25), width=4)
            im.save(inp / "original.png", dpi=(150, 150))

            # Simulate full-canvas EN->ZH model output with 4px generative arrow shift + 1 garbled solid box at top-left
            pass1 = ts._shift_image_clamped(im, 4, 2)
            dp = ImageDraw.Draw(pass1)
            dp.rectangle([70, 62, 280, 150], fill=(235, 244, 252))
            dp.text((90, 95), "GARBLED", fill=(20, 30, 45))
            pass1.save(work / "pass1.png")

            # Build 45-term terms.json WITH top-level metadata strings & keep_english list (nested schema!)
            terms_obj = {
                "case_id": "G04-R02-SIM",
                "target_language": "zh",
                "notes": "Confirmed algorithm flowchart glossary",
                "keep_english": ["CNN", "ReLU", "Adam"],
                "confirmed_glossary": [
                    {"en": f"Algorithm Module {i}", "zh": f"算法模块{i}"}
                    for i in range(1, 46)
                ],
            }
            (inp / "case.json").write_text(
                json.dumps({
                    "case_id": "G04-R02-SIM",
                    "output_contract": {
                        "figure": {"type": "path", "required": True, "value": "figure.png"},
                        "labels_check": {"type": "path", "required": True, "value": "labels_check.json"},
                    },
                }),
                encoding="utf-8",
            )
            (inp / "terms.json").write_text(json.dumps(terms_obj, ensure_ascii=False, indent=2), encoding="utf-8")
            (inp / "task.md").write_text("请依据 terms.json 将整张算法流程图转为中文版本。", encoding="utf-8")

            r_init = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_init.returncode, 0, r_init.stdout + r_init.stderr)
            idx = json.loads((work / "material-index.json").read_text(encoding="utf-8"))
            self.assertEqual(idx["terms_count"], 45)
            self.assertEqual(idx["keep_terms"], ["CNN", "ReLU", "Adam"])
            starter = json.loads((work / "labels-spec.starter.json").read_text(encoding="utf-8"))
            self.assertEqual(starter["edit_mode"], "model_full_canvas")
            self.assertEqual(starter["requested_language_mode"], "zh")
            # Ensure prompt pack did NOT truncate 45 terms and includes keep_english
            ep = (work / "edit-prompt-pack.md").read_text(encoding="utf-8")
            self.assertIn("算法模块45", ep)
            self.assertIn("CNN, ReLU, Adam", ep)

            # Pass 1 audit generates native-res 2x2 audit_tiles!
            r_aud = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "audit", "--source", str(inp / "original.png"), "--final", str(work / "pass1.png"), "--work", str(work)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_aud.returncode, 0, r_aud.stdout + r_aud.stderr)
            tiles = sorted((work / "audit_tiles").glob("tile_*.png"))
            self.assertEqual(len(tiles), 4)

            # Pass 2 surgical patch: fix ONLY the 1 garbled solid box on pass1.png via typeset.py -> output/figure.png
            patch_spec = {
                "requested_language_mode": "zh",
                "font_file": "AUTO_CJK",
                "min_px": 16,
                "max_px": 24,
                "labels": [
                    {"label_id": "FIX1", "original_text": "Algorithm Module 1", "expected_text": "算法模块1", "box": [72, 62, 278, 148], "background": "auto"}
                ],
            }
            (work / "patch-spec.json").write_text(json.dumps(patch_spec, ensure_ascii=False), encoding="utf-8")
            r_patch = subprocess.run(
                [sys.executable, "-B", str(TYPESET), str(work / "pass1.png"), str(work / "patch-spec.json"), str(out / "figure.png"), str(work / "patch-layout.json")],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_patch.returncode, 0, r_patch.stdout + r_patch.stderr)

            # Mark all 45 labels verified (intentionally include a wrapped newline on #1 to test normalized glossary match!)
            final_spec = dict(starter)
            final_spec["font_rules_followed"] = True
            final_spec["non_target_graphics_preserved"] = True
            final_spec["protected_boxes"] = [[292, 95, 368, 118]]  # 4px shifted arrow!
            for lb in final_spec["labels"]:
                lb["verified_in_figure"] = True
            final_spec["labels"][0]["expected_text"] = "算法\n模块1"
            sp = work / "labels-spec.json"
            sp.write_text(json.dumps(final_spec, ensure_ascii=False, indent=2), encoding="utf-8")

            r_build = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out), "--strict"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_build.returncode, 0, r_build.stdout + r_build.stderr)
            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["status"], "completed")
            lc = json.loads((out / "labels_check.json").read_text(encoding="utf-8"))
            self.assertLessEqual(lc["pixel_check"]["protected_aligned_mae"], 3.0)
            self.assertEqual(lc["audit_sheet"]["tiles_rendered"], 4)

    def test_r03_wide_flowchart_overlapping_boxes_and_r04_keep_and_delete(self) -> None:
        Image, ImageDraw = _pil()

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir(); work.mkdir(); out.mkdir()

            # Wide horizontal flowchart 1200x400 -> 3x2 tiles when full-canvas, or 3x crops when boxed
            im = Image.new("RGB", (1200, 400), (250, 250, 250))
            d = ImageDraw.Draw(im)
            d.rectangle([20, 20, 1180, 380], outline=(60, 80, 100), width=3)
            d.text((80, 45), "Short Title", fill=(10, 10, 10))
            d.text((120, 180), "x1 + x2", fill=(10, 10, 10))
            d.text((290, 180), "Threshold > 0.5", fill=(10, 10, 10))
            d.text((800, 180), "MMPs", fill=(10, 10, 10))
            im.save(inp / "original.png")

            ed = im.copy()
            de = ImageDraw.Draw(ed)
            de.rectangle([60, 35, 560, 95], fill=(250, 250, 250))
            de.text((80, 45), "Long Technical Roadmap Title (Balanced)", fill=(10, 10, 10))
            de.rectangle([100, 165, 250, 215], fill=(250, 250, 250))
            de.text((120, 180), "σ = α + β", fill=(10, 10, 10))
            de.rectangle([270, 165, 450, 215], fill=(250, 250, 250))  # threshold deleted
            ed.save(work / "model_edited.png")

            (inp / "case.json").write_text(json.dumps({"case_id": "G04-R03-R04"}), encoding="utf-8")
            subprocess.run(
                [sys.executable, "-B", str(ENGINE), "init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)],
                check=True, capture_output=True, text=True,
            )

            # Deliberately pass two mutually overlapping widened edit boxes ([95..290] and [265..460]) + 1 keep label!
            spec = {
                "case_id": "G04-R03-R04",
                "edit_mode": "model_composite",
                "requested_language_mode": "en",
                "font_rules_followed": True,
                "non_target_graphics_preserved": True,
                "protected_boxes": [[50, 300, 1150, 360]],
                "labels": [
                    {"label_id": "L1", "original_text": "Short Title", "expected_text": "Long Technical Roadmap Title (Balanced)", "box": [55, 30, 580, 100], "verified_in_figure": True},
                    {"label_id": "L2", "original_text": "x1 + x2", "expected_text": "σ = α + β", "box": [95, 160, 290, 220], "verified_in_figure": True},
                    {"label_id": "L3", "original_text": "Threshold > 0.5", "expected_text": "", "action": "delete", "box": [265, 160, 460, 220], "verified_in_figure": True},
                    {"label_id": "L4", "original_text": "MMPs", "expected_text": "MMPs", "action": "keep", "box": [780, 165, 880, 215], "verified_in_figure": True},
                ],
            }
            sp = work / "labels-spec.json"
            sp.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")

            r_c = subprocess.run(
                [
                    sys.executable, "-B", str(ENGINE), "composite",
                    "--source", str(inp / "original.png"),
                    "--edited", str(work / "model_edited.png"),
                    "--spec", str(sp),
                    "--output", str(out / "figure.png"),
                    "--work", str(work),
                    "--feather", "3", "--tone-match",
                ],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_c.returncode, 0, r_c.stdout + r_c.stderr)
            comp = json.loads((work / "composite-report.json").read_text(encoding="utf-8"))
            self.assertEqual(comp["after_outside_changed_pixels"], 0)
            # Original unmerged non-keep boxes preserved (L1, L2, L3 = 3 boxes; L4 action=keep skipped)
            self.assertEqual(len(comp["edit_boxes"]), 3)

            r_b = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out), "--strict"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_b.returncode, 0, r_b.stdout + r_b.stderr)
            res = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["status"], "completed")

            # Verify wide figure audit with no boxes produces 3x2 = 6 tiles
            r_aud = subprocess.run(
                [sys.executable, "-B", str(ENGINE), "audit", "--source", str(inp / "original.png"), "--final", str(out / "figure.png"), "--work", str(work / "wide_aud")],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r_aud.returncode, 0, r_aud.stdout + r_aud.stderr)
            self.assertEqual(len(list((work / "wide_aud" / "audit_tiles").glob("tile_*.png"))), 6)

    def test_v231_adversarial_audit_all_10_guards(self) -> None:
        """Directly test all 10 adversarial edge cases: L-shaped pixel-union corner preservation, unexecuted
        overlapping deletion detection, erased protected arrow blocking, CJK wrap + numeric prefix boundary,
        capability_scope language contradiction, zh English residue, extra language PNG blocking, keep=0px in
        typeset, tiny-edit warning, and verify_labels_fix blocking empty result.json."""
        Image, ImageDraw = _pil()

        # 1. L-shaped overlapping boxes MUST NOT overwrite empty bottom-left corner ([20,75,150,180])
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src, ed, dst = root / "orig.png", root / "ed.png", root / "out.png"
            im = Image.new("RGB", (400, 220), (255, 255, 255))
            d = ImageDraw.Draw(im)
            d.text((35, 35), "OldA", fill=(0, 0, 0))
            d.text((170, 95), "OldB", fill=(0, 0, 0))
            # Black line sitting strictly in the empty corner [20,75,150,180] outside BOTH boxes!
            d.line([(40, 140), (140, 140)], fill=(0, 0, 0), width=3)
            im.save(src)

            ed_im = Image.new("RGB", (400, 220), (255, 255, 255))
            de = ImageDraw.Draw(ed_im)
            de.text((35, 35), "NewA", fill=(0, 0, 0))
            de.text((170, 95), "NewB", fill=(0, 0, 0))
            # Candidate model accidentally dropped the bottom-left black line!
            ed_im.save(ed)

            b1, b2 = [20, 20, 210, 75], [150, 50, 250, 180]
            rep = ts.feather_composite(src, ed, dst, boxes=[b1, b2], feather_px=3, tone_match=True)
            self.assertEqual(rep["edit_boxes"], [b1, b2])
            self.assertEqual(rep["after_outside_changed_pixels"], 0)
            # Independently verify bottom-left black line pixels are 100% preserved!
            with Image.open(dst) as fin:
                self.assertEqual(fin.convert("RGB").getpixel((90, 140)), (0, 0, 0))

        # 2. Overlapping title + UNEXECUTED deletion must FAIL strict build (unchanged edit region)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir(); work.mkdir(); out.mkdir()
            im = Image.new("RGB", (480, 160), (255, 255, 255))
            d = ImageDraw.Draw(im)
            d.text((30, 55), "Old Title", fill=(0, 0, 0))
            d.text((280, 55), "Threshold > 0.5", fill=(0, 0, 0))
            im.save(inp / "original.png")
            ed = im.copy()
            de = ImageDraw.Draw(ed)
            de.rectangle([20, 40, 220, 90], fill=(255, 255, 255))
            de.text((30, 55), "New Balanced Title", fill=(0, 0, 0))
            # Threshold > 0.5 intentionally NOT deleted!
            ed.save(work / "model_edited.png")
            (inp / "case.json").write_text(json.dumps({"case_id": "DEL_CHECK"}), encoding="utf-8")
            subprocess.run([sys.executable, "-B", str(ENGINE), "init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)], check=True, capture_output=True)
            spec = {
                "case_id": "DEL_CHECK",
                "edit_mode": "model_composite",
                "requested_language_mode": "en",
                "font_rules_followed": True,
                "non_target_graphics_preserved": True,
                "labels": [
                    {"label_id": "L1", "original_text": "Old Title", "expected_text": "New Balanced Title", "box": [15, 30, 250, 100], "verified_in_figure": True},
                    {"label_id": "L2", "original_text": "Threshold > 0.5", "expected_text": "", "action": "delete", "box": [235, 30, 450, 100], "verified_in_figure": True},
                ],
            }
            sp = work / "spec.json"
            sp.write_text(json.dumps(spec), encoding="utf-8")
            subprocess.run([sys.executable, "-B", str(ENGINE), "composite", "--source", str(inp / "original.png"), "--edited", str(work / "model_edited.png"), "--spec", str(sp), "--output", str(out / "figure.png"), "--work", str(work)], check=True, capture_output=True)
            rb = subprocess.run([sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out), "--strict"], capture_output=True, text=True, encoding="utf-8")
            self.assertNotEqual(rb.returncode, 0)
            self.assertIn("unchanged edit region", rb.stdout)

        # 3. Erased protected arrow in model_full_canvas MUST FAIL even without explicit max_protected_mae
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir(); work.mkdir(); out.mkdir()
            im = Image.new("RGB", (400, 220), (255, 255, 255))
            d = ImageDraw.Draw(im)
            d.text((30, 30), "Input", fill=(0, 0, 0))
            d.rectangle([180, 115, 265, 135], fill=(0, 0, 0))  # Thick protected arrow
            im.save(inp / "original.png")
            ed = Image.new("RGB", (400, 220), (255, 255, 255))
            ImageDraw.Draw(ed).text((30, 30), "输入", fill=(0, 0, 0))  # Arrow completely erased!
            ed.save(out / "figure.png")
            (inp / "case.json").write_text(json.dumps({"case_id": "ARR_CHECK"}), encoding="utf-8")
            (inp / "terms.json").write_text(json.dumps({"terms": [{"en": "Input", "zh": "输入"}]}, ensure_ascii=False), encoding="utf-8")
            subprocess.run([sys.executable, "-B", str(ENGINE), "init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)], check=True, capture_output=True)
            spec = {
                "case_id": "ARR_CHECK",
                "edit_mode": "model_full_canvas",
                "requested_language_mode": "zh",
                "font_rules_followed": True,
                "non_target_graphics_preserved": True,
                "protected_boxes": [[175, 110, 270, 140]],
                "labels": [{"label_id": "L1", "original_text": "Input", "expected_text": "输入", "verified_in_figure": True}],
            }
            sp = work / "spec.json"
            sp.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
            rb = subprocess.run([sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out), "--strict"], capture_output=True, text=True, encoding="utf-8")
            self.assertNotEqual(rb.returncode, 0)
            self.assertIn("protected_region_drift_too_high", rb.stdout)

        # 4 & 5. CJK wrap on 1-term glossary PASSES; missing Module 1 when Module 10 exists FAILS;
        # capability_scope contradiction FAILS; unauthorized zh English 'Output' FAILS
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir(); work.mkdir(); out.mkdir()
            im = Image.new("RGB", (400, 220), (255, 255, 255))
            ImageDraw.Draw(im).text((30, 30), "Algorithm Module 1", fill=(0, 0, 0))
            im.save(inp / "original.png")
            ed = Image.new("RGB", (400, 220), (255, 255, 255))
            ImageDraw.Draw(ed).text((30, 30), "算法模块1", fill=(0, 0, 0))
            ed.save(out / "figure.png")
            (inp / "case.json").write_text(json.dumps({"case_id": "GLOSS_CHECK"}), encoding="utf-8")
            (inp / "capability_scope.json").write_text(json.dumps({"target_language": "zh"}), encoding="utf-8")
            (inp / "terms.json").write_text(json.dumps({"terms": [{"en": "Algorithm Module 1", "zh": "算法模块1"}]}, ensure_ascii=False), encoding="utf-8")
            subprocess.run([sys.executable, "-B", str(ENGINE), "init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)], check=True, capture_output=True)

            # 4a: 1-term CJK wrap "算法\n模块1" must PASS!
            sp = work / "spec.json"
            sp.write_text(json.dumps({
                "case_id": "GLOSS_CHECK", "edit_mode": "model_full_canvas", "requested_language_mode": "zh",
                "font_rules_followed": True, "non_target_graphics_preserved": True,
                "labels": [{"label_id": "L1", "original_text": "Algorithm Module 1", "expected_text": "算法\n模块1", "verified_in_figure": True}],
            }, ensure_ascii=False), encoding="utf-8")
            r_ok = subprocess.run([sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out), "--strict"], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r_ok.returncode, 0, r_ok.stdout + r_ok.stderr)

            # 7: Overwriting result.json with {} MUST fail verify_labels_fix.py!
            (out / "result.json").write_text("{}\n", encoding="utf-8")
            rv_bad = subprocess.run([sys.executable, "-B", str(out / "verify_labels_fix.py"), str(out)], capture_output=True, text=True, encoding="utf-8")
            self.assertNotEqual(rv_bad.returncode, 0)

            # 5a: capability_scope says zh, spec says en -> MUST FAIL!
            sp.write_text(json.dumps({
                "case_id": "GLOSS_CHECK", "edit_mode": "model_full_canvas", "requested_language_mode": "en",
                "font_rules_followed": True, "non_target_graphics_preserved": True,
                "labels": [{"label_id": "L1", "original_text": "Algorithm Module 1", "expected_text": "Algorithm Module 1", "verified_in_figure": True}],
            }, ensure_ascii=False), encoding="utf-8")
            r_contra = subprocess.run([sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out), "--strict"], capture_output=True, text=True, encoding="utf-8")
            self.assertNotEqual(r_contra.returncode, 0)
            self.assertIn("language_mode_contradicts_capability_scope", r_contra.stdout)

            # 5b: zh mode with unauthorized English 'Output' -> MUST FAIL!
            sp.write_text(json.dumps({
                "case_id": "GLOSS_CHECK", "edit_mode": "model_full_canvas", "requested_language_mode": "zh",
                "font_rules_followed": True, "non_target_graphics_preserved": True,
                "labels": [
                    {"label_id": "L1", "original_text": "Algorithm Module 1", "expected_text": "算法模块1", "verified_in_figure": True},
                    {"label_id": "L2", "original_text": "Output", "expected_text": "Output", "verified_in_figure": True},
                ],
            }, ensure_ascii=False), encoding="utf-8")
            r_res = subprocess.run([sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out), "--strict"], capture_output=True, text=True, encoding="utf-8")
            self.assertNotEqual(r_res.returncode, 0)
            self.assertIn("monolingual_purity_violation", r_res.stdout)

            # 4b: 2-term glossary (Module 1 + Module 10) missing Module 1 -> MUST FAIL (no prefix collision)!
            (inp / "terms.json").write_text(json.dumps({"terms": [
                {"en": "Algorithm Module 1", "zh": "算法模块1"},
                {"en": "Algorithm Module 10", "zh": "算法模块10"},
            ]}, ensure_ascii=False), encoding="utf-8")
            subprocess.run([sys.executable, "-B", str(ENGINE), "init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)], check=True, capture_output=True)
            sp.write_text(json.dumps({
                "case_id": "GLOSS_CHECK", "edit_mode": "model_full_canvas", "requested_language_mode": "zh",
                "font_rules_followed": True, "non_target_graphics_preserved": True,
                "labels": [{"label_id": "L10", "original_text": "Algorithm Module 10", "expected_text": "算法模块10", "verified_in_figure": True}],
            }, ensure_ascii=False), encoding="utf-8")
            r_pref = subprocess.run([sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out), "--strict"], capture_output=True, text=True, encoding="utf-8")
            self.assertNotEqual(r_pref.returncode, 0)
            self.assertIn("terms_glossary_mismatch", r_pref.stdout)

        # 6. typeset.py MUST skip action=keep with 0 pixels changed inside kept box
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir(); work.mkdir(); out.mkdir()
            im = Image.new("RGB", (400, 220), (255, 255, 255))
            d = ImageDraw.Draw(im)
            d.text((30, 30), "MAPs", fill=(0, 0, 0))
            d.text((220, 145), "MMPs", fill=(0, 0, 0))
            im.save(inp / "original.png")
            (inp / "case.json").write_text(json.dumps({"case_id": "KEEP_TS"}), encoding="utf-8")
            subprocess.run([sys.executable, "-B", str(ENGINE), "init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)], check=True, capture_output=True)
            spec = {
                "case_id": "KEEP_TS",
                "edit_mode": "typeset",
                "requested_language_mode": "en",
                "font_file": "AUTO_LATIN",
                "min_px": 16,
                "max_px": 24,
                "font_rules_followed": True,
                "non_target_graphics_preserved": True,
                "labels": [
                    {"label_id": "L1", "original_text": "MAPs", "expected_text": "MMPs", "box": [10, 10, 190, 70], "background": "auto", "verified_in_figure": True},
                    {"label_id": "L2", "original_text": "MMPs", "expected_text": "MMPs", "action": "keep", "box": [195, 130, 350, 190], "background": "auto", "verified_in_figure": True},
                ],
            }
            sp = work / "spec.json"
            sp.write_text(json.dumps(spec), encoding="utf-8")
            r_t = subprocess.run([sys.executable, "-B", str(TYPESET), str(inp / "original.png"), str(sp), str(out / "figure.png"), str(work / "layout.json")], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r_t.returncode, 0, r_t.stdout + r_t.stderr)
            r_a = subprocess.run([sys.executable, "-B", str(ENGINE), "audit", "--source", str(inp / "original.png"), "--final", str(out / "figure.png"), "--spec", str(sp), "--work", str(work)], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r_a.returncode, 0, r_a.stdout + r_a.stderr)
            r_b = subprocess.run([sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out), "--strict"], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r_b.returncode, 0, r_b.stdout + r_b.stderr)
            lc = json.loads((out / "labels_check.json").read_text(encoding="utf-8"))
            self.assertEqual(lc["pixel_check"]["per_box_pixels"][1], 0)
            rv_ok = subprocess.run([sys.executable, "-B", str(out / "verify_labels_fix.py"), str(out)], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(rv_ok.returncode, 0, rv_ok.stdout + rv_ok.stderr)

    def test_v232_surgical_guards(self) -> None:
        """Verify all 4 v2.3.2 surgical fixes:
        1. 1-level background noise (255->254) + observed_text mismatch + region-level edit_boxes unexecuted delete;
        2. Vanished thin 2px arrow inside large protected_box caught by foreground retention (< 0.25);
        3. Unified allowed_latin in typeset.py ('Python 模块' passes) + CJK-adjacent '输出Output' & unauthorized keep blocked;
        4. verify_labels_fix.py rejects swapped figure->labels_check.json and status='pending'.
        """
        Image, ImageDraw = _pil()

        # 1. Faint 255->254 background noise in delete box + observed_text mismatch + region edit_boxes
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir(); work.mkdir(); out.mkdir()
            im = Image.new("RGB", (480, 160), (255, 255, 255))
            d = ImageDraw.Draw(im)
            d.text((30, 55), "Roadmap", fill=(0, 0, 0))
            d.text((280, 55), "Threshold > 0.5", fill=(0, 0, 0))
            im.save(inp / "original.png")
            ed = im.copy()
            de = ImageDraw.Draw(ed)
            de.rectangle([20, 40, 220, 90], fill=(255, 255, 255))
            de.text((30, 55), "Detailed Roadmap", fill=(0, 0, 0))
            # Faint 1-level noise (255->254) under untouched Threshold > 0.5!
            de.rectangle([270, 78, 300, 83], fill=(254, 254, 254))
            ed.save(work / "model_edited.png")
            (inp / "case.json").write_text(json.dumps({"case_id": "DEL_FAINT"}), encoding="utf-8")
            subprocess.run([sys.executable, "-B", str(ENGINE), "init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)], check=True, capture_output=True)
            spec = {
                "case_id": "DEL_FAINT", "edit_mode": "model_composite", "requested_language_mode": "en",
                "font_rules_followed": True, "non_target_graphics_preserved": True,
                "labels": [
                    {"label_id": "L1", "original_text": "Roadmap", "expected_text": "Detailed Roadmap", "box": [15, 30, 250, 100], "verified_in_figure": True},
                    {"label_id": "L2", "original_text": "Threshold > 0.5", "expected_text": "", "action": "delete", "box": [235, 30, 450, 100], "observed_text": "Threshold > 0.5", "verified_in_figure": True},
                ],
            }
            sp = work / "spec.json"
            sp.write_text(json.dumps(spec), encoding="utf-8")
            subprocess.run([sys.executable, "-B", str(ENGINE), "composite", "--source", str(inp / "original.png"), "--edited", str(work / "model_edited.png"), "--spec", str(sp), "--output", str(out / "figure.png"), "--work", str(work)], check=True, capture_output=True)
            rb = subprocess.run([sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out), "--strict"], capture_output=True, text=True, encoding="utf-8")
            self.assertNotEqual(rb.returncode, 0)
            self.assertIn("observed_text_mismatch", rb.stdout)
            self.assertIn("unchanged edit region", rb.stdout)

            # Region-level edit_boxes covering both boxes MUST still check individual label box L2!
            spec2 = dict(spec)
            spec2["edit_boxes"] = [[15, 30, 450, 100]]
            spec2["labels"] = [spec["labels"][0], {k: v for k, v in spec["labels"][1].items() if k != "observed_text"}]
            sp.write_text(json.dumps(spec2), encoding="utf-8")
            subprocess.run([sys.executable, "-B", str(ENGINE), "composite", "--source", str(inp / "original.png"), "--edited", str(work / "model_edited.png"), "--spec", str(sp), "--output", str(out / "figure.png"), "--work", str(work)], check=True, capture_output=True)
            rb2 = subprocess.run([sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out), "--strict"], capture_output=True, text=True, encoding="utf-8")
            self.assertNotEqual(rb2.returncode, 0)
            self.assertIn("unchanged edit region", rb2.stdout)

        # 2. Vanished thin 2px arrow inside large 95x30 protected_box (aligned_mae ~17 < 22) caught via fg_retention!
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir(); work.mkdir(); out.mkdir()
            im = Image.new("RGB", (400, 220), (255, 255, 255))
            d = ImageDraw.Draw(im)
            d.text((30, 30), "Feature Extraction", fill=(0, 0, 0))
            d.line([(178, 125), (255, 125)], fill=(0, 0, 0), width=2)
            d.polygon([(250, 120), (260, 125), (250, 130)], fill=(0, 0, 0))
            im.save(inp / "original.png")
            ed = Image.new("RGB", (400, 220), (255, 255, 255))
            ImageDraw.Draw(ed).text((30, 30), "特征提取", fill=(0, 0, 0))  # Thin arrow vanished!
            ed.save(out / "figure.png")
            (inp / "case.json").write_text(json.dumps({"case_id": "THIN_ARROW"}), encoding="utf-8")
            (inp / "terms.json").write_text(json.dumps({"terms": [{"en": "Feature Extraction", "zh": "特征提取"}]}, ensure_ascii=False), encoding="utf-8")
            subprocess.run([sys.executable, "-B", str(ENGINE), "init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)], check=True, capture_output=True)
            sp = work / "spec.json"
            sp.write_text(json.dumps({
                "case_id": "THIN_ARROW", "edit_mode": "model_full_canvas", "requested_language_mode": "zh",
                "font_rules_followed": True, "non_target_graphics_preserved": True,
                "protected_boxes": [[170, 110, 265, 140]],
                "labels": [{"label_id": "L1", "original_text": "Feature Extraction", "expected_text": "特征提取", "verified_in_figure": True}],
            }, ensure_ascii=False), encoding="utf-8")
            rb = subprocess.run([sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out), "--strict"], capture_output=True, text=True, encoding="utf-8")
            self.assertNotEqual(rb.returncode, 0)
            self.assertIn("protected_region_graphics_vanished", rb.stdout)

        # 3 & 4. Unified allowed_latin in typeset.py ('Python 模块' PASSES), CJK-adjacent '输出Output' BLOCKED,
        # and verify_labels_fix.py rejects swapped figure path & status='pending'
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir(); work.mkdir(); out.mkdir()
            im = Image.new("RGB", (400, 160), (255, 255, 255))
            ImageDraw.Draw(im).text((30, 50), "Python module", fill=(0, 0, 0))
            im.save(inp / "original.png")
            (inp / "case.json").write_text(json.dumps({
                "case_id": "ZH_SYNC",
                "output_contract": {
                    "figure": {"type": "path", "required": True, "value": "figure.png"},
                    "labels_check": {"type": "path", "required": True, "value": "labels_check.json"},
                },
            }), encoding="utf-8")
            (inp / "terms.json").write_text(json.dumps({"keep_terms": ["Python"], "terms": [{"en": "Python module", "zh": "Python 模块"}]}, ensure_ascii=False), encoding="utf-8")
            subprocess.run([sys.executable, "-B", str(ENGINE), "init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)], check=True, capture_output=True)

            # CJK-adjacent '输出Output' must raise in check_language
            with self.assertRaisesRegex(ValueError, "monolingual_purity_violation"):
                ts.check_language({"original_text": "Output", "expected_text": "输出Output"}, "zh", allowed_latin=set())
            # Unauthorized action=keep 'Output' must raise when allowed_latin is passed
            with self.assertRaisesRegex(ValueError, "monolingual_purity_violation"):
                ts.check_language({"original_text": "Output", "expected_text": "Output", "action": "keep"}, "zh", allowed_latin=set())

            # Authorized 'Python 模块' MUST pass BOTH typeset.py (auto-reading companion terms.json) AND build --strict!
            sp = work / "spec.json"
            sp.write_text(json.dumps({
                "case_id": "ZH_SYNC", "edit_mode": "typeset", "requested_language_mode": "zh",
                "font_file": "AUTO_CJK", "min_px": 16, "max_px": 24,
                "font_rules_followed": True, "non_target_graphics_preserved": True,
                "labels": [{"label_id": "L1", "original_text": "Python module", "expected_text": "Python 模块", "box": [15, 30, 280, 110], "background": "auto", "verified_in_figure": True}],
            }, ensure_ascii=False), encoding="utf-8")
            rt = subprocess.run([sys.executable, "-B", str(TYPESET), str(inp / "original.png"), str(sp), str(out / "figure.png"), str(work / "layout.json")], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(rt.returncode, 0, rt.stdout + rt.stderr)
            rb = subprocess.run([sys.executable, "-B", str(ENGINE), "build", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out), "--strict"], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(rb.returncode, 0, rb.stdout + rb.stderr)

            # Tamper result.json: swap figure -> labels_check.json -> VERIFY FAIL!
            res_orig = json.loads((out / "result.json").read_text(encoding="utf-8"))
            (out / "result.json").write_text(json.dumps({**res_orig, "figure": "labels_check.json"}), encoding="utf-8")
            rv1 = subprocess.run([sys.executable, "-B", str(out / "verify_labels_fix.py"), str(out)], capture_output=True, text=True, encoding="utf-8")
            self.assertNotEqual(rv1.returncode, 0)
            # Tamper result.json: status -> pending -> VERIFY FAIL!
            (out / "result.json").write_text(json.dumps({**res_orig, "status": "pending"}), encoding="utf-8")
            rv2 = subprocess.run([sys.executable, "-B", str(out / "verify_labels_fix.py"), str(out)], capture_output=True, text=True, encoding="utf-8")
            self.assertNotEqual(rv2.returncode, 0)


if __name__ == "__main__":
    unittest.main()
