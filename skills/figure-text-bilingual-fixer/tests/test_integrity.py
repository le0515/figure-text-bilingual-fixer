import sys, unittest, tempfile, sqlite3, math
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import typeset as e

class Integrity(unittest.TestCase):
    def test_weak_on_white(self):
        import contextlib
        try:
            with contextlib.redirect_stdout(sys.stderr):
                from PIL import Image, ImageFont
        except ImportError as exc:raise RuntimeError(str(exc)) from exc
        font=ImageFont.truetype("DejaVuSans.ttf",20).path if sys.platform!="win32" else ImageFont.truetype("arial.ttf",20).path
        job=dict(expected_text="Signal 8 mW",color="#cccccc",font_file=font)
        with self.assertRaisesRegex(ValueError,"contrast"):
            e.draw_patch(Image.new("RGBA",(380,100),"white"),job,{},{})

    def test_two_line_measurements(self):
        import contextlib
        try:
            with contextlib.redirect_stdout(sys.stderr):
                from PIL import Image,ImageFont
        except ImportError as exc:raise RuntimeError(str(exc)) from exc
        font=ImageFont.truetype("DejaVuSans.ttf",20).path if sys.platform!="win32" else ImageFont.truetype("arial.ttf",20).path
        job=dict(expected_text="Power\n8 mW",color="white",font_file=font)
        r=e.draw_patch(Image.new("RGBA",(340,120),"black"),job,{}, {})
        self.assertEqual(len(r["contrast_p10_by_line"]),2)
        self.assertGreater(min(r["contrast_p10_by_line"]),10)

    def test_keep_atomic_measurement(self):
        class Measure:
            def textlength(self,text,font):return len(text)
        for unit in ["mW","MW","MHz","μA","μmol/L"]:
            s=e.layout(Measure(),None,"Power 12 "+unit,8)
            self.assertIn("12 "+unit,s)
