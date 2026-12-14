import sys, json, unittest, tempfile
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import label_fix_guard as m

class Regression(unittest.TestCase):

    def test_incomplete_language(self):
        import typeset
        job=dict(expected_text="信号",original_text="Signal")
        with self.assertRaises(ValueError):typeset.check_language(job,"bilingual")
        job.update(display_text="信号\nSignal")
        typeset.check_language(job,"bilingual")
        with self.assertRaises(ValueError):typeset.check_language(job,"zh")

    def test_shared_symbol(self):
        import typeset
        job=dict(expected_text="MMPs",original_text="MAPs",shared_label_reason="same compound abbreviation")
        typeset.check_language(job,"bilingual")
        job.update(approved_secondary="Enzyme")
        with self.assertRaises(ValueError):typeset.check_language(job,"bilingual")

    def test_apply_point_limit_before_layout(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            t,src,spec=self.example(p)
            spec.update(dpi=96,max_px=40)
            r=t.compose(src,spec,p/"figure.png",rules=dict(min_pt=9,max_pt=12))
            self.assertEqual(r["regions"][0]["font_px"],16)
            self.assertEqual(r["regions"][0]["font_pt"],12)
            with self.assertRaises(ValueError):t.compose(src,spec,p/"figure.png",rules=dict(min_pt=9,max_pt=12,dpi=300))

    def test_one_invisible_line(self):
        try:
            from PIL import Image
        except ImportError as exc:
            raise RuntimeError("Pillow required") from exc
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            t,src,spec=self.example(p)
            spec.update(requested_language_mode="bilingual",min_px=20,max_px=20)
            job=spec["labels"][0]
            job.update(display_text="Signal (mV)\nOLD",color="#000000")
            img=Image.new("RGBA",(250,70),"white")
            img.paste("black",(0,35,250,70))
            with self.assertRaisesRegex(ValueError,"invisible"):t.draw_patch(img,job,spec,{})

    def test_pixels(self):
        try:
            import contextlib as _ctx, sys as _sys
            with _ctx.redirect_stdout(_sys.stderr):
                from PIL import Image
        except ImportError as exc:
            raise RuntimeError('Missing rendering dependency: '+str(exc.name)) from exc
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            a,b=p/"a.png",p/"b.png"
            im=Image.new("RGB",(12,12),"white")
            im.save(a)
            im.putpixel((2,3),(0,0,0))
            im.save(b)
            self.assertEqual(m.inspect_png(a,b,[[2,3,4,5]])["outside_changed_pixels"],0)
            im.putpixel((8,9),(0,0,0))
            im.save(b)
            self.assertEqual(m.inspect_png(a,b,[[2,3,4,5]])["outside_changed_pixels"],1)
            b.write_bytes(b"bad")
            with self.assertRaises(OSError):m.inspect_png(a,b,[])

    def example(self,p):
        try:
            import contextlib as _ctx, sys as _sys
            with _ctx.redirect_stdout(_sys.stderr):
                from PIL import Image,ImageDraw,ImageFont
        except ImportError as exc:
            raise RuntimeError('Missing rendering dependency: '+str(exc.name)) from exc
        import typeset
        src=p/"original.png"
        im=Image.new("RGB",(400,130),"white")
        ImageDraw.Draw(im).line((0,90,399,90),fill="black",width=3)
        ImageDraw.Draw(im).text((20,20),"OLD",fill="black")
        im.save(src)
        try:font=ImageFont.truetype("DejaVuSans.ttf",20).path
        except OSError:
            try:
                import contextlib as _ctx, sys as _sys
                with _ctx.redirect_stdout(_sys.stderr):
                    from matplotlib.font_manager import findfont
            except ImportError as exc:
                raise RuntimeError('Missing rendering dependency: '+str(exc.name)) from exc
            font=findfont("DejaVu Sans")
        spec=dict(font_file=font,requested_language_mode="en",protected_boxes=[[0,88,400,94]],
                  labels=[dict(label_id="a",original_text="OLD",expected_text="Signal (mV)",box=[10,10,260,80],background="#ffffff")])
        return typeset,src,spec
    def test_fit(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            t,src,spec=self.example(p)
            r=t.compose(src,spec,p/"figure.png")
            self.assertEqual(m.inspect_png(src,p/"figure.png",r["edit_boxes"])["outside_changed_pixels"],0)
            self.assertGreaterEqual(r["regions"][0]["font_px"],12)
            spec["labels"][0]["box"]=[10,10,18,18]
            with self.assertRaises(ValueError):t.compose(src,spec,p/"figure.png")
    def test_protect(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            t,src,spec=self.example(p)
            spec["labels"][0]["box"]=[5,5,300,96]
            with self.assertRaises(ValueError):t.compose(src,spec,p/"figure.png")
    def test_deletion(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            t,src,spec=self.example(p)
            spec["labels"][0].update(expected_text="",action="delete")
            r=t.compose(src,spec,p/"figure.png")
            self.assertEqual(r["regions"][0]["action"],"delete")
            self.assertTrue(m.inspect_png(src,p/"figure.png",r["edit_boxes"])["changed_pixels"]>0)
    def test_blank(self):
        try:
            import contextlib as _ctx, sys as _sys
            with _ctx.redirect_stdout(_sys.stderr):
                from PIL import Image
        except ImportError as exc:
            raise RuntimeError('Missing rendering dependency: '+str(exc.name)) from exc
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            Image.new("RGB",(48,48),"white").save(p/"blank.png")
            with self.assertRaises(ValueError):m.inspect_png(p/"absent",p/"blank.png",[])

    def test_authorized_correction(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            t,src,spec=self.example(p)
            spec['requested_language_mode']='bilingual'
            job=spec["labels"][0]
            job.update(display_text="Signal (mV)\nGauge",approved_secondary="Gauge")
            result=t.compose(src,spec,p/"patched.png")
            self.assertEqual(result["regions"][0]["display_text"],job["display_text"])
            job.update(display_text="Signal (mV)\nGuage")
            with self.assertRaises(ValueError):t.compose(src,spec,p/"bad.png")

    def test_keep_units(self):
        import typeset
        class Draw:
            def textlength(self,s,font=None):return len(s)
        self.assertEqual(typeset.layout(Draw(),None,"Site 25 mm",7),"Site\n25 mm")

    def test_invisible(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            t,src,spec=self.example(p)
            spec["labels"][0]["color"]="white"
            with self.assertRaises(ValueError):t.compose(src,spec,p/"patched.png")

    def test_ink_mask(self):
        try:
            import contextlib as _ctx, sys as _sys
            with _ctx.redirect_stdout(_sys.stderr):
                from PIL import Image
        except ImportError as exc:
            raise RuntimeError('Missing rendering dependency: '+str(exc.name)) from exc
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            t,src,spec=self.example(p)
            clean=p/"clean.png"
            Image.new('RGB',(400,130),'#edeae7').save(clean)
            spec['labels'][0].update(erase_box=[10,10,55,42],dark_ink_threshold=128)
            t.compose(src,spec,p/"out.png",clean)
            self.assertEqual(m.inspect_png(src,p/"out.png",[[10,10,260,80]])["outside_changed_pixels"],0)
            spec['labels'][0].update(erase_box=[30,30,300,50])
            with self.assertRaises(ValueError):t.compose(src,spec,p/"bad.png",clean)

