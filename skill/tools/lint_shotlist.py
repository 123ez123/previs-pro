"""previs-pro shot-list linter: HEALTH FLAGS, not hard rules. Each flag must be justified in the shot's
health_flags[].justification (matching flag code) or the shot revised. Exit code 0 always; prints a report
and writes PROJECT/lint_report.json + rhythm_map.png (tension vs shot duration).
usage: python lint_shotlist.py PROJECT_DIR"""
import json, os, sys, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from physics import VERBS, parse_speed
import shot_review_policy
P = sys.argv[1]
STORY_FIRST=shot_review_policy.story_first(P)
D = json.load(open(os.path.join(P, "director.json")))
DPL = {d["id"]: d for d in json.load(open(os.path.join(P, "dp.json")))["shots"]} if os.path.exists(os.path.join(P, "dp.json")) else {}
TM = {s["id"]: s for s in json.load(open(os.path.join(P, "timing.json")))["shots"]} if os.path.exists(os.path.join(P, "timing.json")) else {}
shots = D["shots"]; flags = []
beats = {}
for sc in D["scenes"]:
    for b in sc.get("emotional_curve", []): beats[b["beat"]] = b["tension"]
def F(sid, code, msg, level="B"):
    sh = next(s for s in shots if s["id"] == sid)
    just = [h for h in sh.get("health_flags", []) if h.get("flag") == code and h.get("justification")]
    flags.append(dict(shot=sid, code=code, msg=msg, level=level, justified=bool(just), justification=just[0]["justification"] if just else None))
REQ = ["dramatic_intent", "audience_focus", "subject", "shot_size", "angle", "camera_motion", "duration_feel", "why_this_shot"]
WEAK = ["动", "走", "拿", "看", "做"]
for i, s in enumerate(shots):
    for k in REQ:
        if not s.get(k): F(s["id"], "missing_field", f"缺少字段 {k}", "A")
    for a in s.get("actions", []):
        for k in ("verb", "intent", "intensity", "ref_speed", "anticipation", "impact", "follow_through"):
            v_ = a.get(k)
            if v_ in (None, "") or (a.get("intensity", 3) >= 3 and k in ("anticipation", "impact", "follow_through") and str(v_).strip() in ("—", "-", "无", "n/a")):
                F(s["id"], "physics_missing", f"动作 {a.get('verb')} 缺 {k}", "A")
        if a.get("verb") in WEAK: F(s["id"], "weak_verb", f"无力动词 '{a['verb']}'")
        v, sec = parse_speed(a.get("ref_speed", ""))
        if a.get("intensity", 3) >= 4 and v is not None and v < 2.0 and "vehicle" in a.get("physical_reference", ""):
            F(s["id"], "slow_vehicle", "高强度车辆动作速度 < 2 m/s（步行速度赛车？）", "A")
    cm = s.get("camera_motion", {})
    if cm.get("type") not in (None, "static") and not cm.get("motivation"): F(s["id"], "unmotivated_move", "运镜无动机", "A")
    # who-speaks-gets-the-shot
    spk = [d["char"] for d in s.get("dialogue", []) if not d.get("offscreen")]
    if spk and s.get("subject", "").split(".")[0] in spk and len(s.get("dialogue", [])) > 0: s["_speaker_shot"] = True
# sequence-level flags
def window(n):
    for i in range(len(shots)-n+1): yield shots[i:i+n]
for w in window(3):
    if all(x.get("shot_size") in ("MS", "MLS") and x.get("angle") == "eye" for x in w):
        F(w[-1]["id"], "flat_medium_run", "连续 3 镜平视中景")
    if len({x.get("shot_size") for x in w}) == 1 and len({x.get("angle") for x in w}) == 1:
        F(w[-1]["id"], "repetitive", f"连续 3 镜同景别同角度 {w[0].get('shot_size')}/{w[0].get('angle')}")
dl = [s for s in shots if s.get("dialogue")]
if dl:
    sp = [s for s in dl if s.get("_speaker_shot")]
    ratio = len(sp)/len(dl)
    if ratio > 0.75: F(sp[-1]["id"], "speaker_gets_shot", f"{ratio:.0%} 的有台词镜头拍的是说话者（反应镜头不足）")
    if not any(d.get("offscreen") for s in dl for d in s["dialogue"]): F(dl[0]["id"], "no_offscreen_dialogue", "没有任何台词压在反应镜头上")
for s in shots:
    if s.get("camera_motion", {}).get("type") == "static" and s.get("duration_feel") in ("延留", "拖长到不适") and not s.get("actions") and not s.get("dialogue"):
        F(s["id"], "long_static_empty", "长时静止且无动作无台词（是刻意的呼吸吗？）", "C")
# DP flags
ids = [s["id"] for s in shots]
for i in range(2, len(ids)):
    w = [DPL.get(x) for x in ids[i-2:i+1]]
    if all(w) and max(x.get("lens_mm", 35) for x in w)-min(x.get("lens_mm", 35) for x in w) <= 5 and len({str(x.get("height", "eye")) for x in w}) == 1:
        F(ids[i], "dp_same_lens_height", "连续 3 镜同焦段±5mm且同高度")
    if all(w) and all(x.get("placement", "front") == "front" and x.get("world_azimuth") is None and abs(x.get("azimuth", 0)) < 15 for x in w):
        F(ids[i], "dp_all_frontal", "连续 3 镜正面平拍（azimuth<15°）")
for sid, d in DPL.items():
    if any(m["type"] != "static" for m in d.get("moves", [])) and not d.get("motivation"): F(sid, "dp_unmotivated", "DP 运镜无 motivation", "A")
    if d.get("placement") == "fixed" and not d.get("fixed_reason"): F(sid, "dp_fixed_no_reason", "固定坐标机位没有 fixed_reason（优先用求解器放置）", "A")
# v2: every shot whose director actions have intensity>=3 must have a blocking event shown in it
BP = os.path.join(P, "blocking.json")
if os.path.exists(BP):
    shown = set()
    for q in json.load(open(BP))["sequences"]:
        for tr in q["tracks"]:
            for ev in tr["events"]:
                if ev.get("show_in"): shown.add(ev["show_in"])
                t = ev.get("t")
                if isinstance(t, str) and t.startswith("SH"): shown.add(t.split("+")[0].split("-")[0])
    for s in shots:
        if any(a.get("intensity", 0) >= 3 for a in s.get("actions", [])) and s["id"] not in shown:
            F(s["id"], "action_not_staged", "强度≥3 的动作没有在 blocking 中用 show_in/镜头相对时间落到本镜", "A")
# ---- v4 subjectivity / audience-experience health flags (justify or revise; not quotas)
CLOSE = ("ECU", "CU", "INSERT")
def is_pov(x): return x.get("subjective") == "pov" or DPL.get(x["id"], {}).get("placement") == "pov"
def is_close(x): return x.get("shot_size") in CLOSE or DPL.get(x["id"], {}).get("framing") in CLOSE
def is_subj(x): return is_pov(x) or is_close(x) or x.get("subjective") in ("reaction", "insert", "pov", "experience")
scene_of = {}
for sc in D["scenes"]:
    for b in sc.get("emotional_curve", []): scene_of[b["beat"]] = sc["scene_id"]
by_scene, by_beat = {}, {}
for x in shots:
    by_scene.setdefault(x.get("scene") or scene_of.get(x.get("beat"), "?"), []).append(x); by_beat.setdefault(x.get("beat"), []).append(x)
for b, xs in by_beat.items():
    if beats.get(b, 3) >= 4 and not any(is_close(x) or is_pov(x) for x in xs):
        F(xs[0]["id"], "emotional_beat_no_cu_pov", f"情绪节拍 {b}（张力 {beats.get(b)}）没有任何 CU/ECU/INSERT/POV：观众只在旁观", "A")
    if beats.get(b, 3) >= 4 and xs and all(x.get("shot_size") in ("MS", "MLS", "LS", "ELS", "VLS") and not is_pov(x) for x in xs[-2:]) and len(xs) >= 3:
        F(xs[-1]["id"], "peak_not_pushed_closer", f"情绪节拍 {b} 结尾两镜仍是中景或更远：情绪顶点没有推近")
for sc, xs in by_scene.items():
    if not any(is_pov(x) for x in xs): F(xs[0]["id"], "scene_no_pov", f"场景 {sc} 没有任何 POV 镜头（观众从未借用角色的眼睛）", "A")
    nclose = sum(1 for x in xs if is_close(x))
    if xs and nclose/len(xs) < 0.25: F(xs[0]["id"], "few_close_shots", f"场景 {sc} 近景/特写/插入镜头只占 {nclose}/{len(xs)}（<25%）")
    if not any(x.get("shot_size") == "INSERT" or x.get("subjective") == "insert" for x in xs):
        F(xs[0]["id"], "no_insert", f"场景 {sc} 没有有意义细节的插入镜头（INSERT）")
run = 0
for x in shots:
    run = 0 if is_subj(x) else run + 1
    if run == 5: F(x["id"], "objective_streak", "连续 5 镜都是客观中/远景（无特写/POV/反应），观众离角色太远")
for x in shots:
    if x.get("dialogue") and beats.get(x.get("beat"), 3) >= 4:
        i = shots.index(x); nxt = shots[i+1:i+3]
        if not any(n.get("subjective") == "reaction" or (is_close(n) and n.get("subject", "").split(".")[0] != x.get("subject", "").split(".")[0]) for n in nxt) \
                and not any(d.get("offscreen") for d in x["dialogue"]):
            F(x["id"], "no_reaction_close", "高张力台词后 2 镜内没有听者的反应近景")
    pl = x.get("proxy_level", "box")
    if pl in ("mannequin", "full_limbs"): F(x["id"], "proxy_full_limbs", "v4 默认代理是 盒子身体+头；全肢体代理会被视频模型照抄僵硬动作", "A")
    proxy_reason=x.get('proxy_reason')
    content_proxy=STORY_FIRST and isinstance(proxy_reason,str) and bool(proxy_reason.strip())
    if pl == "box_hands" and not content_proxy and not (x.get("shot_size") in ("ECU", "CU", "MCU", "INSERT") and (any(a.get("verb") for a in x.get("actions", [])) or x.get("shot_size") == "INSERT" or ".hand" in x.get("subject", ""))):
        F(x["id"], "hands_tier_unneeded", "box_hands 只用于需要看清手部动作的近景")
for sid, d in DPL.items():
    for m in d.get("moves", []):
        if m.get("range", [0, 1]) != [0, 1] and m["type"] != "whip" and not m.get("hold_reason"):
            F(sid, "move_partial_no_reason", f"运镜 {m['type']} 只占镜头 {m.get('range')}，会中途停住；需 hold_reason 否则求解器拉满全镜", "B")
        if m.get("ease") == "linear": F(sid, "move_linear_ease", f"运镜 {m['type']} 线性缓动：起停生硬（求解器改为 smootherstep）", "C")
cnt = dict(shots=len(shots), close=sum(1 for x in shots if is_close(x)), pov=sum(1 for x in shots if is_pov(x)),
           insert=sum(1 for x in shots if x.get("shot_size") == "INSERT"), reaction=sum(1 for x in shots if x.get("subjective") == "reaction"))
# rhythm: tension vs duration correlation
rows = []
for s in shots:
    if s["id"] in TM: rows.append((beats.get(s.get("beat"), 3), TM[s["id"]]["dur"], s["id"]))
rh = {}
if rows:
    import statistics as st
    hi = [d for t, d, _ in rows if t >= 4]; lo = [d for t, d, _ in rows if t <= 2]
    rh = dict(mean_dur_high_tension=round(st.mean(hi), 2) if hi else None, mean_dur_low_tension=round(st.mean(lo), 2) if lo else None,
              cv_duration=round(st.pstdev([d for _, d, _ in rows])/st.mean([d for _, d, _ in rows]), 2))
    if hi and lo and st.mean(hi) >= st.mean(lo): F(rows[0][2], "rhythm_flat", f"高张力段平均镜头时长({st.mean(hi):.1f}s) 不短于低张力段({st.mean(lo):.1f}s)")
    if rh["cv_duration"] < 0.35: F(rows[0][2], "uniform_density", f"镜头时长变异系数 {rh['cv_duration']} 过低：密度均匀")
    try:
        from PIL import Image, ImageDraw, ImageFont
        W, H = 1400, 360; im = Image.new("RGB", (W, H), "white"); dr = ImageDraw.Draw(im)
        fnt = ImageFont.truetype("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 13) if os.path.exists("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc") else None
        tot = sum(d for _, d, _ in rows); x = 40
        for t, d, sid in rows:
            w = d/tot*(W-60); h = t*50
            dr.rectangle([x, H-40-h, x+w-1, H-40], fill=(int(60+t*38), 90, int(220-t*35)), outline="black"); 
            if w > 18: dr.text((x+2, H-36), sid.replace("SH", ""), fill="black", font=fnt)
            x += w
        dr.text((40, 8), "节奏地图：柱宽=镜头时长，柱高=张力(1-5)", fill="black", font=fnt)
        im.save(os.path.join(P, "rhythm_map.png"))
    except Exception as e: print("rhythm map failed", e)
if STORY_FIRST:
    for flag in flags:
        flag['blocking']=flag['code'] not in shot_review_policy.CRAFT_SUGGESTIONS
        if not flag['blocking']:flag['review_note']='构图/密度统计提示：按故事意图与实际画面复核，不要求添加此拍法。'
rep = dict(flags=flags, rhythm=rh, counts=cnt, unjustified=shot_review_policy.blocking_flags(P,flags))
if STORY_FIRST:
    rep.update(review_policy='story_first_v1',advisories=[f for f in flags if not f['blocking']],visual_review_required=True)
json.dump(rep, open(os.path.join(P, "lint_report.json"), "w"), ensure_ascii=False, indent=1)
for f in flags:
    prefix='ADVICE（非必修） ' if STORY_FIRST and not f['blocking'] else 'OK(理由) ' if f['justified'] else 'FLAG '
    print(prefix + f'[{f["level"]}] {f["shot"]} {f["code"]}: {f["msg"]}' + (f' -> {f["justification"]}' if f["justified"] else ""))
print("counts", cnt)
print("rhythm", rh, " unjustified:", len(rep["unjustified"]))
