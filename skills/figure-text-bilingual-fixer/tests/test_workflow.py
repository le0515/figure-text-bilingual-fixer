#!/usr/bin/env python3
from __future__ import annotations
import sys
sys.dont_write_bytecode = True
import json, pathlib, subprocess, tempfile, unittest

SKILL_DIR = pathlib.Path(__file__).resolve().parent.parent
ENGINE = SKILL_DIR / "scripts" / "label_fix_guard.py"
DEMO_DIR = SKILL_DIR / "examples" / "minimal-demo"
sys.path.insert(0,str(SKILL_DIR/"benchmarks"))
from bilingual_fixture import make_fixture

class TestFigureTextBilingualFixer(unittest.TestCase):
    def test_e2e_labels_and_verify(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            inp, work, out = root / "in", root / "work", root / "out"
            inp.mkdir(); out.mkdir()
            (inp / "case.json").write_text(json.dumps({"case_id": "G04_E2E"}), encoding="utf-8")
            (inp / "font_rules.json").write_bytes((DEMO_DIR / "font_rules.json").read_bytes())
            (inp / "terms.json").write_bytes((DEMO_DIR / "terms.json").read_bytes())
            spec=make_fixture(inp,work,out,"G04_E2E")
            r1 = subprocess.run([sys.executable, str(ENGINE), "init", "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out)], capture_output=True, text=True)
            self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
            sp = work / "spec.json"; sp.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
            r2 = subprocess.run([sys.executable, str(ENGINE), "build", "--spec", str(sp), "--case", str(inp / "case.json"), "--input", str(inp), "--work", str(work), "--output", str(out), "--strict"], capture_output=True, text=True)
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
            rv = subprocess.run([sys.executable, str(out / "verify_labels_fix.py"), str(out)], capture_output=True, text=True)
            self.assertEqual(rv.returncode, 0, rv.stdout + rv.stderr)
            # A checked box cannot substitute for the second language or its pixel evidence.
            report=json.loads((work/"layout.json").read_text(encoding="utf8"))
            report["regions"][1]["visible_pixels_by_line"][1]=0
            (work/"layout.json").write_text(json.dumps(report),encoding="utf8")
            fail=subprocess.run(r2.args,capture_output=True,text=True)
            self.assertNotEqual(fail.returncode,0)
            self.assertIn("missing visible text line",(out/"labels_check.json").read_text(encoding="utf8"))

if __name__ == "__main__":
    unittest.main()
