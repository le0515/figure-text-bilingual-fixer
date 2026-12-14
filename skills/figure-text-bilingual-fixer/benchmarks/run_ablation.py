#!/usr/bin/env python3
"""Offline adversarial ablation benchmark (10 probes) for figure-text-bilingual-fixer v2.0.0."""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import contextlib
import json
import pathlib
import subprocess
import tempfile

SKILL_DIR = pathlib.Path(__file__).resolve().parent.parent
ENGINE = SKILL_DIR / "scripts" / "label_fix_guard.py"
DEMO_DIR = SKILL_DIR / "examples" / "minimal-demo"
sys.path.insert(0, str(SKILL_DIR / "benchmarks"))
sys.path.insert(0, str(SKILL_DIR / "scripts"))
from bilingual_fixture import make_fixture
import typeset as ts


def _run(inp: pathlib.Path, work: pathlib.Path, out: pathlib.Path, spec: dict, strict: bool = True) -> int:
    sp = work / "spec.json"
    sp.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    cmd = [
        sys.executable, "-B", str(ENGINE), "build",
        "--spec", str(sp), "--case", str(inp / "case.json"),
        "--input", str(inp), "--work", str(work), "--output", str(out),
    ]
    if strict:
        cmd.append("--strict")
    return subprocess.run(cmd, capture_output=True, text=True).returncode


def _probe_feather_composite_zero_drift(root: pathlib.Path) -> tuple[bool, bool]:
    try:
        with contextlib.redirect_stdout(sys.stderr):
            from PIL import Image, ImageDraw
    except ImportError as exc:
        raise RuntimeError(f"Missing rendering dependency: {exc.name}") from exc
    src = root / "orig_c.png"
    raw_ed = root / "raw_ed.png"
    out_c = root / "comp_out.png"
    im = Image.new("RGB", (400, 160), (248, 248, 246))
    d = ImageDraw.Draw(im)
    d.line((170, 80, 230, 80), fill=(20, 90, 120), width=4)
    d.text((30, 70), "MAPs", fill=(10, 10, 10))
    im.save(src)
    # Simulate model output: resized + global +6 RGB drift everywhere
    ed = im.point(lambda v: max(0, v - 6))
    de = ImageDraw.Draw(ed)
    de.rectangle([20, 50, 150, 110], fill=(242, 242, 240))
    de.text((30, 70), "MMPs", fill=(10, 10, 10))
    resamp = getattr(Image, "Resampling", Image).LANCZOS
    ed.resize((320, 128), resample=resamp).save(raw_ed)
    rep = ts.feather_composite(src, raw_ed, out_c, boxes=[[20, 50, 150, 110]], protected_boxes=[[165, 65, 235, 95]])
    ok_zero_drift = rep["registered"] and rep["raw_outside_changed_pixels"] > 20000 and rep["after_outside_changed_pixels"] == 0 and rep["after_protected_mae"] == 0.0
    # Verify protected-region overlap is blocked
    overlap_blocked = False
    try:
        ts.feather_composite(src, raw_ed, root / "bad_c.png", boxes=[[20, 50, 190, 110]], protected_boxes=[[165, 65, 235, 95]])
    except ValueError:
        overlap_blocked = True
    return ok_zero_drift, overlap_blocked


def main() -> int:
    with tempfile.TemporaryDirectory() as td:
        root = pathlib.Path(td)
        inp, work, out = root / "in", root / "work", root / "out"
        inp.mkdir(); out.mkdir()
        (inp / "case.json").write_text(json.dumps({"case_id": "G04_T"}), encoding="utf-8")
        (inp / "font_rules.json").write_bytes((DEMO_DIR / "font_rules.json").read_bytes())
        (inp / "terms.json").write_bytes((DEMO_DIR / "terms.json").read_bytes())
        c_out = out / "clean"; c_out.mkdir()
        base = make_fixture(inp, work, c_out, "G04_T")
        assert subprocess.run(
            [sys.executable, "-B", str(ENGINE), "init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)],
            capture_output=True,
        ).returncode == 0
        assert _run(inp, work, c_out, base) == 0

        incomplete = json.loads(json.dumps(base))
        del incomplete["labels"][1]["display_text"]

        p8_drift, p9_prot = _probe_feather_composite_zero_drift(root)
        # P10: non-blocking default build exits 0 while recording honest partial status on error
        p10_soft = _run(inp, work, c_out, {**base, "requested_language_mode": "french"}, strict=False) == 0 and json.loads((c_out / "result.json").read_text(encoding="utf-8")).get("status") == "partial"
        # P11: monolingual en mode blocks unexempted CJK residue
        p11_mono_cjk = False
        try:
            ts.check_language({"original_text": "温度", "expected_text": "Temperature 温度"}, "en")
        except ValueError as exc:
            p11_mono_cjk = "monolingual_purity_violation" in str(exc)
        # P12: true baseline-shifted sub/superscripts + 90-deg vertical rotation + auto median bg (Delta-E <= 1.0)
        p12_sub_sup = False
        try:
            from PIL import Image, ImageDraw
            p_src = root / "p12_src.png"
            p_dst = root / "p12_dst.png"
            im12 = Image.new("RGB", (320, 240), (255, 248, 231))
            ImageDraw.Draw(im12).text((40, 100), "CO2 -> CH4", fill=(0, 0, 0))
            im12.save(p_src, dpi=(200, 200))
            sp12 = {
                "requested_language_mode": "en",
                "font_file": "AUTO_LATIN",
                "min_px": 16,
                "max_px": 24,
                "labels": [
                    {"label_id": "P12A", "original_text": "CO2 -> CH4", "expected_text": "CO₂ → CH₄ (10 mA cm⁻²)", "box": [20, 70, 290, 150], "background": "auto"},
                    {"label_id": "P12B", "original_text": "K-1", "expected_text": "K⁻¹", "box": [292, 60, 318, 180], "background": "auto", "rotation": 90},
                ],
            }
            r12 = ts.compose(p_src, sp12, p_dst)
            p12_sub_sup = (
                bool(r12["regions"][0].get("baseline_shifted_scripts"))
                and r12["regions"][1].get("rotation") == 90
                and r12["seam_warnings"] == []
                and all(d <= 1.0 for d in r12["per_box_seam_delta_e"])
            )
        except Exception:
            p12_sub_sup = False
        # Restore clean build state
        assert _run(inp, work, c_out, base) == 0

        probes = [
            ("P1_glossary_mismatch_blocked", _run(inp, work, c_out, {**base, "labels": [base["labels"][0]]}) != 0),
            ("P2_missing_figure_blocked", _run(inp, work, out / "nofig", base) != 0),
            ("P3_invalid_lang_mode_blocked", _run(inp, work, c_out, {**base, "requested_language_mode": "french"}) != 0),
            ("P4_graphics_altered_blocked", _run(inp, work, c_out, {**base, "non_target_graphics_preserved": False}) != 0),
            ("P5_unverified_label_blocked", _run(inp, work, c_out, {**base, "labels": [{**base["labels"][0], "verified_in_figure": False}, base["labels"][1]]}) != 0),
            ("P6_verifier_blocks_empty_labels", subprocess.run([sys.executable, "-B", str(c_out / "verify_labels_fix.py"), str(out / "nofig")], capture_output=True).returncode != 0),
            ("P7_missing_bilingual_line_blocked", _run(inp, work, c_out, incomplete) != 0),
            ("P8_model_resize_and_drift_eliminated", p8_drift),
            ("P9_composite_protected_overlap_blocked", p9_prot),
            ("P10_non_blocking_honest_partial_convergence", p10_soft),
            ("P11_monolingual_en_blocks_cjk_residue", p11_mono_cjk),
            ("P12_baseline_sub_sup_rotation_zero_seam_delta_e", p12_sub_sup),
        ]
        passed = sum(1 for _, ok in probes if ok)
        for name, ok in probes:
            print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
        print(f"ABLATION SUMMARY: {passed}/{len(probes)}")
        return 0 if passed == len(probes) else 1


if __name__ == "__main__":
    sys.exit(main())
