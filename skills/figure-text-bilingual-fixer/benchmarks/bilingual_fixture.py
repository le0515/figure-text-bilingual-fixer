"""Draw the entire example, including the second language. Plain-background test only."""
import json, os, sys
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))

def make_fixture(inp,work,out,cid):
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError as exc:
        raise RuntimeError("The rendering test requires Pillow") from exc
    from typeset import compose
    candidates = [os.environ.get("G04_CJK_FONT"),"msyh.ttc","simhei.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/System/Library/Fonts/PingFang.ttc","/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"]
    for file in candidates:
        if not file: continue
        try:
            font=ImageFont.truetype(file,24)
            break
        except OSError:
            pass
    else:
        raise RuntimeError("Set G04_CJK_FONT to a CJK font path for this bilingual test")
    work.mkdir(exist_ok=True,parents=True)
    original=Image.new("RGB",(520,156),"white")
    draw=ImageDraw.Draw(original)
    draw.text((28,57),"MAPs",font=font,fill="#162b41")
    draw.line((159,75,210,75),fill="#337483",width=4)
    draw.polygon([(207,68),(219,75),(207,82)],fill="#337483")
    draw.text((242,52),"Feature Extraction",font=font,fill="#162b41")
    original.save(inp/"original.png")
    # The fixture declares its own locally available font instead of assuming Noto is installed.
    rules={"font_family":font.getname()[0],"min_pt":9,"max_pt":18,"dpi":96}
    (inp/"font_rules.json").write_text(json.dumps(rules),encoding="utf8")
    spec=dict(case_id=cid,requested_language_mode="bilingual",font_file=str(font.path),
              typeset_report="layout.json",dpi=96,min_px=12,max_px=36,protected_boxes=[[155,60,222,90]],
              font_rules_followed=True,non_target_graphics_preserved=True,
              labels=[
                dict(label_id="LBL01",original_text="MAPs",expected_text="MMPs",box=[12,28,146,122],
                     background="white",shared_label_reason="MMPs is the same scientific abbreviation in both languages"),
                dict(label_id="LBL02",original_text="Feature Extraction",expected_text="特征提取",
                     display_text="特征提取\nFeature Extraction",box=[230,16,510,140],background="white")])
    result=compose(inp/"original.png",spec,out/"figure.png",rules=rules)
    if result["regions"][1]["text"]!="特征提取\nFeature Extraction":
        raise AssertionError("Expected both complete lines")
    for row in result["regions"]:
        if not all(v>0 for v in row["visible_pixels_by_line"]):
            raise AssertionError("Line missing from image")
    (work/"layout.json").write_text(json.dumps(result,ensure_ascii=False),encoding="utf8")
    for job in spec["labels"]: job["verified_in_figure"]=True
    return spec

