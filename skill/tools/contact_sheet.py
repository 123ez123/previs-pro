"""previs-pro contact sheet: rows = shots, columns = first/mid/last frames + data panel (size, lens, move, QA issues).
usage: python contact_sheet.py PROJECT_DIR RUN_DIR OUT.png [--cols-per-row 2]"""
import json, os, sys
from PIL import Image, ImageDraw, ImageFont
P, R, OUTP = sys.argv[1:4]
# macOS 使用自带的黑体显示中文，避免 Linux 字体路径缺失后回退成方框字。
FONT = "/System/Library/Fonts/STHeiti Light.ttc" if sys.platform == "darwin" else "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
if sys.platform == "win32":
    FONT = os.environ.get("PREVIS_FONT", "C:/Windows/Fonts/msyh.ttc")
f = lambda n: ImageFont.truetype(FONT, n) if os.path.exists(FONT) else ImageFont.load_default()
D = {s["id"]: s for s in json.load(open(os.path.join(P, "director.json")))["shots"]}
DP = {s["id"]: s for s in json.load(open(os.path.join(P, "dp.json")))["shots"]}
TM = json.load(open(os.path.join(P, "timing.json")))["shots"]
QA = {s["id"]: s for s in json.load(open(os.path.join(R, "qa_report.json")))["shots"]}
TW, TH, PW = 320, 180, 360; PAIR = 2          # two shots per sheet row
rows = (len(TM)+PAIR-1)//PAIR; CW = TW*3+PW+12
im = Image.new("RGB", (CW*PAIR, rows*(TH+8)+40), (24, 24, 28)); dr = ImageDraw.Draw(im)
dr.text((10, 8), os.path.basename(os.path.normpath(R)) + "  首/中/末帧  （红字=QA问题，黄字=自动修正）", fill="white", font=f(18))
for i, s in enumerate(TM):
    sid = s["id"]; x0 = (i % PAIR)*CW; y0 = 40 + (i//PAIR)*(TH+8)
    for j, tag in enumerate("abc"):
        p = os.path.join(R, "stills", f"{sid}_{tag}.png")
        if os.path.exists(p): im.paste(Image.open(p).convert("RGB").resize((TW, TH)), (x0+j*TW, y0))
    d, dp, qa = D[sid], DP[sid], QA.get(sid, {})
    tx = x0+3*TW+6; dr.text((tx, y0), f'{sid} {d["shot_size"]}/{d["angle"]} {dp.get("lens_mm")}mm {s["dur"]:.1f}s', fill="white", font=f(15))
    mv = ",".join(m["type"] for m in dp.get("moves", [])) or "static"
    dr.text((tx, y0+20), f'{dp.get("placement","front")} az{dp.get("azimuth",0)} h:{dp.get("height","eye")} | {mv}', fill=(180, 200, 255), font=f(12))
    dr.text((tx, y0+38), d.get("dramatic_intent", "")[:26], fill=(220, 220, 220), font=f(12))
    dr.text((tx, y0+54), d.get("dramatic_intent", "")[26:52], fill=(220, 220, 220), font=f(12))
    yy = y0+74
    for fx in qa.get("autofix", [])[:2]:
        dr.text((tx, yy), ("修正:" + "; ".join(fx["fix"]))[:40], fill=(255, 210, 80), font=f(11)); yy += 15
    for iss in qa.get("issues", [])[:4]:
        dr.text((tx, yy), iss[:44], fill=(255, 90, 90), font=f(11)); yy += 15
    if d.get("dialogue"):
        ln = d["dialogue"][0]; dr.text((tx, y0+TH-18), (("(画外)" if ln.get("offscreen") else "") + ln["char"] + "：" + ln["line"])[:24], fill=(150, 255, 160), font=f(12))
im.save(OUTP); print(OUTP, im.size)
