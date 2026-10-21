"""previs-pro acceptance gate G1-G13. usage: accept.py PROJECT RUN [--spec spec.json] [--stage contact|final] [--shots SH01,SH02] [--video previs.mp4]
Writes RUN/accept.json and prints PASS/FAIL per metric. spec.json (optional, per test) adds special criteria:
 {"min_pov":1,"min_insert":1,"min_reaction":2,"one_take_min_s":10,"speed_ratio":[["throw","bag","toss","candy",2.0]],
  "door_ratio":[["door_a","door_b",5.0]],"g_check":true,"min_close":0,
  v6: "water_reach":true,"marker_in_shot":[["wet","SH01"]],"visible_in_shot":[["SH01","prop:shoe_R"]],"boat":["boat"],
      "no_teleport":true,"require_ops":["board","alight"],"vfx_props":["spray"],"no_face_flags":["SH01"],
      "audio_has":["surf","motor","splash"],"audio_not":["rain","clock","scooter"],"max_tail":0.6,"max_total_s":60}"""
import argparse
import json, os, sys, math, subprocess, tempfile, re
from pathlib import Path
from fractions import Fraction

def read_json(path):
    with open(path, encoding="utf-8") as source: return json.load(source)

def write_json(path, value, **options):
    with open(path, "w", encoding="utf-8") as target: json.dump(value, target, **options)

class EvidenceError(ValueError):
    """证据缺失/损坏属于技术错误，与画质阈值不通过分开。"""

def validate_frames(timing, run, shot_ids=None):
    ids = set(shot_ids or [s["id"] for s in timing["shots"]]); paths = {}; errors = []
    if timing.get("fps") != 24: raise EvidenceError("timing.fps必须为24")
    all_ids = [s["id"] for s in timing["shots"]]
    if not all_ids or len(all_ids) != len(set(all_ids)): raise EvidenceError("timing镜头为空或重复")
    previous = None
    for sh in timing["shots"]:
        start, end, count = sh["gstart"], sh["gend"], sh["frames"]
        if not all(isinstance(v, int) and not isinstance(v, bool) for v in (start, end, count)) or count <= 0 or end-start+1 != count:
            errors.append(sh["id"] + ":非法帧范围/数量"); continue
        if previous is not None and start != previous+1: errors.append(sh["id"] + ":全局帧号不连续")
        previous = end
        if abs(sh["dur"] - count/24) > 1e-6: errors.append(sh["id"] + ":时长与帧数不一致")
        if sh["id"] not in ids: continue
        folder = Path(run)/"frames"/sh["id"]
        expected = [folder/f"{i:04d}.jpg" for i in range(start, end+1)]
        actual = set(folder.glob("*.jpg"))
        missing = set(expected)-actual; extra = actual-set(expected)
        if missing or extra:
            errors.append(f"{sh['id']}:帧序列不完整 expected={count} actual={len(actual)} missing={len(missing)} extra={len(extra)}")
        paths[sh["id"]] = [str(p) for p in expected]
    if abs(timing["total_sec"] - sum(sh["frames"] for sh in timing["shots"])/24) > 1e-6:
        errors.append("总时长与总帧数不一致")
    unknown = [p.name for p in (Path(run)/"frames").glob("*") if p.is_dir() and p.name not in all_ids and list(p.glob("*.jpg"))]
    if unknown: errors.append("存在未知镜头帧目录: " + ",".join(unknown))
    if errors: raise EvidenceError("; ".join(errors))
    return paths

def probe_video(path):
    command = ["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_frames",
               "-show_entries", "stream=nb_read_frames,r_frame_rate,avg_frame_rate,width,height:frame=best_effort_timestamp_time", "-of", "json", str(path)]
    proc = subprocess.run(command, capture_output=True, text=True)
    if proc.returncode or proc.stderr.strip(): raise EvidenceError("ffprobe/解码失败: " + proc.stderr[-1000:])
    data = json.loads(proc.stdout); stream = data["streams"][0]
    count = int(stream["nb_read_frames"]); timestamps = [float(f["best_effort_timestamp_time"]) for f in data["frames"]]
    cfr = count == len(timestamps) and count > 0 and Fraction(stream["r_frame_rate"]) == 24 and Fraction(stream["avg_frame_rate"]) == 24
    cfr = cfr and all(abs(b-a-1/24) <= 0.00001 for a,b in zip(timestamps,timestamps[1:]))
    return dict(frames=count, cfr24=cfr, r_frame_rate=stream["r_frame_rate"], avg_frame_rate=stream["avg_frame_rate"], width=stream["width"], height=stream["height"])

def _mpdecimate(command, frames, filters="mpdecimate"):
    proc = subprocess.run(command + ["-vf", filters, "-an", "-fps_mode", "vfr", "-f", "null", "-"], capture_output=True, text=True)
    counts = re.findall(r"frame=\s*(\d+)", proc.stderr)
    if proc.returncode or not counts: raise EvidenceError("ffmpeg mpdecimate失败: " + proc.stderr[-1000:])
    kept = int(counts[-1]); ratio = 1-kept/frames
    if not 0 <= kept <= frames: raise EvidenceError("mpdecimate计帧超出输入范围")
    return dict(frames=frames, kept=kept, drop_ratio=round(ratio,4), pass_=ratio <= 0.03)

def measure_frames_mpdecimate(paths, fps):
    name = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as out:
            name = out.name
            for path in paths:
                # concat引号属于FFmpeg语法；路径中的单引号需要闭合后转义，不能直接拼接。
                escaped = os.path.abspath(path).replace("'", "'\\''")
                out.write(f"file '{escaped}'\nduration {1/fps:.6f}\n")
        return _mpdecimate(["ffmpeg", "-hide_banner", "-f", "concat", "-safe", "0", "-i", name], len(paths))
    finally:
        if name and os.path.exists(name): os.unlink(name)

def measure_video_mpdecimate(path, frames):
    return _mpdecimate(["ffmpeg", "-hide_banner", "-i", str(path)], frames)

def measure_video_motion_scope(path, shots, declared):
    """v2 uses the SAME declared-hold scope as proxy/frame checks; retain full raw measurement."""
    total = sum(s['frames'] for s in shots)
    raw = measure_video_mpdecimate(path, total)
    spans=[];offset=0;holds={}
    for s in shots:
        reason=declared.get(s['id'])
        if reason:
            spans.append((offset,offset+s['frames']-1));holds[s['id']]=dict(reason=reason,frames=s['frames'])
        offset+=s['frames']
    if not spans:return raw
    active=total-sum(h['frames'] for h in holds.values())
    if active:
        expr='+'.join(f'between(n,{a},{b})' for a,b in spans)
        result=_mpdecimate(['ffmpeg','-hide_banner','-i',str(path)],active,"select='not("+expr+")',mpdecimate")
    else:result=dict(frames=0,kept=0,drop_ratio=0,pass_=True)
    result.update(scope='non_declared_motion_shots',raw=raw,declared_holds=holds,
                  note='Declared holds require visual review; all original frames remain in the video.')
    return result

def main(args):
    P, R = os.path.abspath(args.project), os.path.abspath(args.run)
    spec = read_json(args.spec) if args.spec else {}
    rep = read_json(os.path.join(R, "qa_report.json")); lint = read_json(os.path.join(P, "lint_report.json"))
    D = read_json(os.path.join(P, "director.json")); TM = read_json(os.path.join(P, "timing.json"))
    # 显式声明本轮范围；局部检查绝不能冒充全片验收。
    all_ids = [s["id"] for s in TM["shots"]]
    selected = args.shots.split(",") if args.shots else list(all_ids)
    if not selected or any(not sid or sid not in all_ids for sid in selected) or len(set(selected)) != len(selected):
        raise EvidenceError("--shots 包含空值、未知或重复镜头")
    for label, data in (("director", D["shots"]), ("dp", read_json(os.path.join(P, "dp.json"))["shots"]), ("timing", TM["shots"])):
        ids = [s["id"] for s in data]
        if len(ids) != len(set(ids)) or set(ids) != set(all_ids):
            raise EvidenceError(label + " 镜头ID重复或与timing不一致")
    if TM.get("fps") != 24:
        raise EvidenceError("本技能要求恒定24fps；timing.fps不是24")
    if not all_ids:
        raise EvidenceError("项目没有镜头")
    if lint.get("counts", {}).get("shots") != len(all_ids):
        raise EvidenceError("lint镜头总数与timing不一致")
    report_ids = [s["id"] for s in rep["shots"]]
    if len(report_ids) != len(set(report_ids)) or set(report_ids) - set(all_ids):
        raise EvidenceError("qa_report含重复或未知镜头")
    missing = sorted(set(selected) - set(report_ids))
    if missing:
        raise EvidenceError("qa_report缺少本轮镜头: " + ",".join(missing))
    required = ("entity_intersections", "collisions", "speed", "action_window", "head_attach")
    for key in required:
        if key not in rep:
            raise EvidenceError("qa_report缺少必需证据: " + key)
    if not rep["head_attach"] or any(h.get("frames", 0) <= 0 for h in rep["head_attach"].values()):
        raise EvidenceError("head_attach没有实际采样证据")
    for sh in rep["shots"]:
        for key in ("issues", "cam_intersections", "frames", "g13"):
            if key not in sh:
                raise EvidenceError(sh["id"] + " 缺少必需证据: " + key)
        if not all(key in sh["g13"] for key in ("frozen_runs", "twos")):
            raise EvidenceError(sh["id"] + " 缺少逐帧运动采样结果")
        if not all(tag in sh["frames"] for tag in ("first", "mid", "last")):
            raise EvidenceError(sh["id"] + " 缺少首/中/末帧检查")
    shots = [s for s in rep["shots"] if s["id"] in selected]
    n = len(shots); res = {}; technical_errors = []
    frame_paths = {}
    if args.stage == "final":
        try: frame_paths = validate_frames(TM, R, selected)
        except EvidenceError as exc: technical_errors.append(str(exc))
    coverage = dict(stage=args.stage, partial=set(selected) != set(all_ids), selected=selected,
                    project_shots=len(all_ids), report_shots=len(report_ids), checked_shots=n)
    def put(k, ok, val, note=""): res[k] = dict(pass_=bool(ok), value=val, note=note)
    put("G1 实体穿模", not rep.get("entity_intersections"), len(rep.get("entity_intersections", [])))
    put("G2 车辆-人物碰撞", not rep.get("collisions"), len(rep.get("collisions", [])))
    ci = [s["id"] for s in shots if s.get("cam_intersections")]; put("G3 摄影机穿模", not ci, ci)
    sm = [s["id"] for s in shots if any(i.startswith("smooth:") for i in s["issues"])]; put("G4 运镜顿挫/急停", not sm, sm)
    crit = [s["id"] for s in shots if any(("out of frame" in i and "secondary" not in i) or "occluded 100%" in i for i in s["issues"])]
    fr = [s["id"] for s in shots if any(not i.startswith(("smooth:", "sweep:", "motion:")) for i in s["issues"])]
    put("G5 主体在画内/尺寸", len(fr) <= max(1, 0.1*n) and not crit, dict(issues=fr, critical=crit))
    pf = [f for f in lint["flags"] if f["code"] in ("proxy_full_limbs", "hands_tier_unneeded") and not f["justified"]]
    hands = [s["id"] for s in D["shots"] if s.get("proxy_level") == "box_hands"]
    # v7.1: head must sit on the body in every sampled frame (previs_blender head_attach: detached > 3 cm / sunk > 3 cm)
    ha = rep.get("head_attach"); hf = {a: h["fails"][:3] for a, h in (ha or {}).items() if h["fails"]}
    put("G6 代理精度", not pf and ha is not None and not hf and all(s.get("proxy_level", "box") in ("box", "box_hands") for s in D["shots"]),
        dict(box_hands=hands, flags=len(pf), head_attach={a: dict(max_sep=h["max_sep"], min_sink=h["min_sink"], frames=h["frames"]) for a, h in (ha or {}).items()}, head_fails=hf),
        "" if ha is not None else "qa_report has no head_attach (pre-v7.1 run)")
    import shot_review_policy
    if shot_review_policy.story_first(P):
        import review_director
        design,design_code=review_director.review(P,'plan')
        put('G7 叙事设计记录（不设拍法配额）',design_code==0,design,
            'Plan structure only; actual emotion, readability and pacing require visual review.')
    else:
        ef = [f["shot"] + ":" + f["code"] for f in lint["flags"] if f["code"] in ("emotional_beat_no_cu_pov", "scene_no_pov") and not f["justified"]]
        put("G7 情绪节拍 CU/POV", not ef, ef)
    bad = []
    for sp in rep["speed"]:
        m, e, nom = sp.get("measured_peak"), sp.get("expected"), sp.get("table_nominal")
        if not m or not e or sp["kind"] != "peak": continue
        if abs(m-e)/e > 0.25: bad.append(f"{sp['ent']} {sp.get('verb')} 实测{m}/计划{e:.2f}")          # baked motion != plan
        if nom and e > 1.25*nom and not sp.get("intent"): bad.append(f"{sp['ent']} {sp.get('verb')} 计划{e:.2f} > 1.25×表值{nom}")  # faster than its class
    put("G8 物理速度", not bad, bad)
    aw = [x for x in rep.get("action_window", []) if "OUTSIDE" in x]; put("G9 动作落在镜头内", not aw, aw)
    # G10 axis: per sequence, minority side shots without axis_cross
    dmap = {s["id"]: s for s in D["shots"]}; viol = []
    seqs = {}
    for s in shots:
        if "axis_side" in s: seqs.setdefault(dmap[s["id"]]["seq"], []).append(s)
    for q, xs in seqs.items():
        pos = sum(1 for s in xs if s["axis_side"] > 0); side = 1 if pos >= len(xs)-pos else -1
        viol += [s["id"] for s in xs if s["axis_side"] != side and not dmap[s["id"]].get("axis_cross")]
    put("G10 轴线", not viol, viol)
    if shot_review_policy.story_first(P):
        # Reclassify by a code whitelist, never trust a supplied blocking:false flag.
        unresolved=shot_review_policy.blocking_flags(P,lint['flags']+lint['unjustified'])
        pending={f['shot']+':'+f['code'] for f in unresolved}
        put('G11 结构与执行Lint',not pending,sorted(pending),'Craft observations remain in lint_report.advisories; no aesthetic certification.')
    else:
        put("G11 Lint 未说明", not lint["unjustified"], [f["shot"] + ":" + f["code"] for f in lint["unjustified"]])
    # G12必须逐镜拿到可解码的真实图像；缺图/坏图属于技术证据不足，不能默认为亮度通过。
    from PIL import Image
    lum = []; lum_errors = []
    dpj_lum = {x["id"]: x for x in read_json(os.path.join(P, "dp.json"))["shots"]}
    for sh in shots:
        sid = sh["id"]
        try:
            if args.stage == "final":
                ts = next(x for x in TM["shots"] if x["id"] == sid)
                image_path = os.path.join(R, "frames", sid, f"{ts['gstart'] + ts['frames']//2:04d}.jpg")
            else:
                # 接触表必须有完整首/中/末图，坏图同样不能当作已检查。
                for tag in "abc":
                    with Image.open(os.path.join(R, "stills", f"{sid}_{tag}.png")) as evidence_image:
                        evidence_image.verify()
                image_path = os.path.join(R, "stills", f"{sid}_b.png")
            with Image.open(image_path) as source:
                im = source.convert("L"); im.load()
            W, H = im.size; fm = sh["frames"]["mid"]
            xy = fm.get("head_xy") or fm.get("center_xy") or [0.5, 0.5]
            x, y = min(max(xy[0], 0.05), 0.95)*W, (1-min(max(xy[1], 0.05), 0.95))*H
            box = im.crop((int(x-W*0.08), int(y-H*0.12), int(x+W*0.08), int(y+H*0.12)))
            px = list(box.getdata()); v_ = sum(px)/len(px)/255
            if isinstance(dpj_lum[sid].get("subject"), list):
                al = sorted(im.getdata()); v_ = max(v_, al[int(len(al)*0.98)]/255)
            lum.append((sid, v_))
        except Exception as exc:
            lum_errors.append(f"{sid}: {type(exc).__name__}: {exc}")
    technical_errors.extend(lum_errors)
    dark = [f"{k}:{v:.2f}" for k, v in lum if v < 0.12]
    put("G12 夜景可读", not dark and not lum_errors and len(lum) == n,
        dict(dark=dark, measured=len(lum), required=n, evidence_errors=lum_errors))
    # G13 v5 per-frame motion continuity: (a) sampled every frame on the baked functions (qa_report, all runs);
    # (b) when full frames were rendered (final runs), frame-difference analysis of the actual images:
    # v6.1: a run of >= 8 near-duplicate frames (framediff < 0.15) or an on-twos pattern fails; film mpdecimate > 3 %
    # fails (proxy estimate, rendered frames, exported mp4). Declared holds are listed separately (declared_still).
    mo = [s["id"] for s in shots if any(i.startswith("motion:") for i in s["issues"])]
    dpm = {x["id"]: x for x in read_json(os.path.join(P, "dp.json"))["shots"]}
    img = {}; declared = {s["id"]: dict(reason=s["g13_render"]["declared_still"]) for s in shots if (s.get("g13_render") or {}).get("declared_still")}
    declared.update({k: dict(reason=v["static_reason"]) for k, v in dpm.items() if v.get("static_reason") and k not in declared})
    gf = rep.get("g13_film")          # v6.1 film-level mpdecimate estimate from the motion proxies (contact runs too)
    if gf and gf["drop_ratio"] > 0.03: img["_mpdecimate_proxy"] = gf
    fdir = os.path.join(R, "frames")
    for sh in shots:
        rendered = sh.get("g13_render") or {}
        runs = rendered.get("near_dup_runs", [])
        if sh["id"] not in declared and any(run[1] >= 8 for run in runs):
            img[sh["id"]] = dict(proxy_near_dup_runs=runs)
    if args.stage == "contact":
        # contact没有正式帧序列，因此必须有本轮每镜的运动代理证据。
        absent_proxy = [sh["id"] for sh in shots if not sh.get("g13_render")]
        timing_by_id = {ts["id"]: ts for ts in TM["shots"]}
        invalid_proxy = [sh["id"] for sh in shots if sh.get("g13_render") and
                         sh["g13_render"].get("frames") != timing_by_id[sh["id"]]["frames"]]
        if invalid_proxy:
            technical_errors.append("contact运动代理帧数与timing不符: " + ",".join(invalid_proxy))
            img["_invalid_proxy"] = invalid_proxy
        if absent_proxy or gf is None:
            technical_errors.append("contact缺少运动代理证据: " + ",".join(absent_proxy))
            img["_missing_proxy"] = absent_proxy or ["g13_film"]
    if args.stage == "final":
        import numpy as np
        # 逐镜流式读取，避免长片一次加载所有帧；原阈值与隔帧判定保持不变。
        for ts in TM["shots"]:
            if ts["id"] not in selected: continue
            paths = frame_paths.get(ts["id"], [])
            if len(paths) != ts["frames"]:
                img[ts["id"]] = dict(evidence_error="实际JPEG帧序列不完整")
                continue
            try:
                prev = None; dd = []
                for path in paths:
                    with Image.open(path) as im:
                        now = np.asarray(im.convert("L").resize((160, 90)), np.float32)
                    if prev is not None: dd.append(float(np.abs(now-prev).mean()))
                    prev = now
                st = [x < 0.15 for x in dd]; longest = run = 0
                for x in st: run = run+1 if x else 0; longest = max(longest, run)
                tw = sum(1 for k in range(len(st)-6) if all(st[k+j] != st[k+j+1] for j in range(5)))
                if longest >= 8 or tw:
                    if longest >= 8 and not tw and ts["id"] in declared:
                        declared[ts["id"]]["longest"] = longest
                    else: img[ts["id"]] = dict(dup=sum(st), longest=longest, twos=tw)
            except Exception as exc:
                technical_errors.append(f"{ts['id']}:无法读取实际帧: {exc}")
                img[ts["id"]] = dict(evidence_error=str(exc))
        try:
            lst = [f for ts in TM["shots"] if ts["id"] in selected and ts["id"] not in declared for f in frame_paths.get(ts["id"], [])]
            if lst:
                measurement = measure_frames_mpdecimate(lst, TM["fps"])
                res["_mpdec"] = measurement
                if not measurement["pass_"]: img["_mpdecimate"] = measurement
        except Exception as exc:
            technical_errors.append("实际帧mpdecimate技术错误: " + str(exc))
            img["_mpdecimate_error"] = str(exc)
    coverage["video_checked"] = False
    # 已有成片不能只信旧JSON；重新探测文件、重新测mpdecimate，防止沿用旧结果。
    video_path = args.video
    manifest_path = os.path.join(R, "export", "mpdecimate.json")
    manifest = read_json(manifest_path) if os.path.exists(manifest_path) else None
    if not video_path and manifest and manifest.get("video_path"):
        video_path = manifest["video_path"]
    if not video_path:
        candidates = [os.path.join(R, "previs.mp4"), os.path.join(P, "previs.mp4"), os.path.join(R, "export", "edit_silent.mp4")]
        video_path = next((p for p in candidates if os.path.isfile(p)), None)
    if args.stage == "final" and video_path:
        try:
            probe = probe_video(video_path)
            coverage["video_checked"] = True
            expected = sum(ts["frames"] for ts in TM["shots"] if ts["id"] in selected)
            if probe["frames"] != expected or not probe["cfr24"]:
                technical_errors.append(f"成片帧数/帧率不符: expected={expected}, actual={probe}")
                img["_video_integrity"] = probe
            _m = (measure_video_motion_scope(video_path, [s for s in TM['shots'] if s['id'] in selected], {k:v['reason'] for k,v in declared.items()}) if os.path.isfile(os.path.join(P,'agent_contract.json')) and read_json(os.path.join(P,'agent_contract.json')).get('version')==2 else measure_video_mpdecimate(video_path, probe['frames']))
            _m["video_path"] = os.path.abspath(video_path)
            res["_mpdec_mp4"] = _m
            if not _m["pass_"]: img["_mpdecimate_mp4"] = _m
        except Exception as exc:
            technical_errors.append("成片检查技术错误: " + str(exc))
            img["_video_error"] = str(exc)
    elif args.stage == "final" and manifest:
        # 缺少原视频时不能让旧的mpdecimate清单充当实际文件证据。
        technical_errors.append("已有mpdecimate清单但未找到对应视频；请传--video")
        img["_video_error"] = "video missing"
    put("G13 逐帧运动连续（含近重复/mpdecimate）", not mo and not img, dict(sampled=mo, rendered=img, mpdecimate=res.pop("_mpdec", None), mpdecimate_mp4=res.pop("_mpdec_mp4", None), proxy_film=gf, declared_still=declared))
    import story_events
    import review_scale
    if review_scale.enabled(P):
        scale_result,scale_code=review_scale.review(P,'measured',os.path.join(R,'scale_geometry.json'))
        put('S SCALE 现实尺寸与实际代理',scale_code==0,scale_result,'Source-bound project sizes; not biological or force certification.')
    if story_events.enabled(P):
        event_result,event_code=story_events.review(P,'measured',os.path.join(R,'story_event_geometry.json'))
        put('S STORY 剧情事件条件',event_code==0,event_result,'Explicit event scope only; not a certificate of story comprehension or artistic quality.')
    # special per-test criteria
    cnt = lint.get("counts", {})
    for k, key in (("min_pov", "pov"), ("min_insert", "insert"), ("min_reaction", "reaction"), ("min_close", "close")):
        if k in spec: put(f"S {k}", cnt.get(key, 0) >= spec[k], cnt.get(key, 0))
    if "one_take_min_s" in spec:
        mx = max(s["dur"] for s in TM["shots"]); put("S one_take", mx >= spec["one_take_min_s"], round(mx, 2))
    sp = {(x["ent"], x.get("verb")): x for x in rep["speed"]}
    for a_ent, a_verb, b_ent, b_verb, ratio in spec.get("speed_ratio", []):
        a = sp.get((a_ent, a_verb)); b = sp.get((b_ent, b_verb))
        ok = a and b and a["measured_peak"] and b["measured_peak"] and a["measured_peak"] >= ratio*b["measured_peak"]
        put(f"S speed {a_ent}/{b_ent}≥{ratio}x", ok, [a and a["measured_peak"], b and b["measured_peak"]])
    for da, db, ratio in spec.get("door_ratio", []):
        a = [x for x in rep["speed"] if x["ent"] == da and x["kind"] == "door_mean_deg_s"]; b = [x for x in rep["speed"] if x["ent"] == db and x["kind"] == "door_mean_deg_s"]
        va = max(x["expected"] for x in a) if a else 0; vb = min(x["expected"] for x in b) if b else 1e9
        put(f"S door {da}/{db}≥{ratio}x", va >= ratio*vb, [round(va, 1), round(vb, 1)])
    if spec.get("g_check"):
        js = [x for x in rep["speed"] if x.get("verb") in ("jump", "fall")]
        # ballistic props: measured apex/flight vs g from the keyed trajectory (motion.ballistic_pos uses G)
        js += [dict(x, g_check=x["g_check"]) for x in rep["speed"] if x.get("kind") == "release" and x.get("g_check")]
        ok = bool(js) and all(abs(x.get("g_check", 9.81)-9.81)/9.81 <= 0.1 for x in js)
        put("S gravity", ok, [(x["ent"], x.get("verb"), x.get("g_check", "fall: T=sqrt(2h/g)")) for x in js])
    for kind, n in spec.get("sfx_count", {}).items():
        c = sum(1 for x in rep.get("sfx", []) if x[2] == kind); put(f"S sfx {kind}={n}", c == n, c)
    # ---- v6 special criteria (water / boat / lying / audio / timing union)
    def _win(sid):
        s_ = next((x for x in TM["shots"] if x["id"] == sid), None); return (s_["seq"], s_["start"], s_["start"] + s_["dur"]) if s_ else None
    if spec.get("water_reach"):
        wr = rep.get("water_reach", []); put("S 浪冲到目标", bool(wr) and all(w["reaches"] for w in wr), wr)
    for mk_, sid in spec.get("marker_in_shot", []):
        w_ = _win(sid); t_ = rep.get("markers", {}).get(f"{w_[0]}:{mk_}") if w_ else None
        put(f"S 标记 {mk_} 在 {sid} 内", t_ is not None and w_[1] <= t_ <= w_[2], [t_, w_ and [round(w_[1], 2), round(w_[2], 2)]])
    dpj = {x["id"]: x for x in read_json(os.path.join(P, "dp.json"))["shots"]}
    for sid, ref in spec.get("visible_in_shot", []):
        sh_ = next((x for x in shots if x["id"] == sid), None); dpx = dpj.get(sid, {})
        named = dpx.get("subject") == ref or ref in dpx.get("also_in_frame", [])
        bad_ = [i for i in (sh_ or {}).get("issues", []) if "occluded" in i or "out of frame" in i or "inside" in i]
        put(f"S {ref} 在 {sid} 可见", bool(sh_) and named and not bad_, dict(subject=dpx.get("subject"), issues=bad_))
    SETS = read_json(os.path.join(P, "sets.json"))
    for vn in spec.get("boat", []):
        V = SETS.get("vehicles", {}).get(vn, {}); vf = rep.get("vehicle_float", {}).get(vn, {})
        ok = V.get("type") == "boat" and vf.get("z_range", 0) > 0.01 and vf.get("pitch_range", 0) > 0.3 and vf.get("wheels", 0) == 0
        put(f"S 船 {vn}（无轮、浮动）", ok, dict(vf, type=V.get("type")))
    if spec.get("no_teleport"):
        tp_ = [x for x in rep.get("root_steps", []) if x["teleport"]]
        ops_ = {e.get("op") for q_ in read_json(os.path.join(P, "blocking.json"))["sequences"] for tr in q_["tracks"] for e in tr["events"]}
        need_ = set(spec.get("require_ops", []))
        put("S 上下船不瞬移", not tp_ and need_ <= ops_, dict(teleports=tp_, missing_ops=sorted(need_ - ops_), max_step=max([x["max_step"] for x in rep.get("root_steps", [])] or [0])))
    for pn in spec.get("vfx_props", []):
        put(f"S {pn} 为非实体特效", SETS.get("props", {}).get(pn, {}).get("vfx") is True, SETS.get("props", {}).get(pn, {}).get("vfx"))
    if spec.get("no_face_flags"):
        ff = [f"{x['id']}: {i}" for x in shots if x["id"] in spec["no_face_flags"] for i in x["issues"] + x.get("warnings", []) if "back of head" in i or "face hidden" in i]
        put("S 仰躺无误报", not ff, ff)
    if spec.get("audio_has") or spec.get("audio_not"):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import audio_mix
        pl = audio_mix.plan(P, R); kinds = {b[0] for b in pl["beds"]} | {e[0] for e in pl["events"]}
        GROUP = {"surf": {"surf", "sea", "wash"}, "motor": {"boat_motor"}, "splash": {"splash", "splash_small", "wave_hit"},
                 "rain": {"rain"}, "clock": {"clock"}, "scooter": {"scooter", "scooter_rev"}, "wind": {"wind"}}
        has = {g: bool(GROUP.get(g, {g}) & kinds) for g in spec.get("audio_has", [])}; nots = {g: bool(GROUP.get(g, {g}) & kinds) for g in spec.get("audio_not", [])}
        put("S 声音（数据驱动）", all(has.values()) and not any(nots.values()), dict(has=has, must_not=nots, kinds=sorted(kinds)))
    if "max_tail" in spec:
        over = []
        for s_ in TM["shots"]:
            evs = [e for e in TM.get("events", []) if e.get("show_in") == s_["id"]]
            if not evs: continue
            tail = lambda e: e.get("tail") if e.get("tail") is not None else (0.35 if e["op"] in ("throw", "door", "fall", "topple", "drive", "shake") else 0.12)
            union = max(e["t1"] + tail(e) for e in evs) - s_["start"]
            limit = max(s_.get("base_dur", 0), union) + 1/TM["fps"] + 0.01
            if s_["dur"] > limit and s_["dur"] - union > spec["max_tail"]: over.append(f"{s_['id']}: {s_['dur']:.2f}s > {limit:.2f}s")
        put("S 无 show_in 叠加尾巴", not over, over)
    if "max_total_s" in spec: put("S 总时长", TM["total_sec"] <= spec["max_total_s"], round(TM["total_sec"], 2))
    allpass = all(v["pass_"] for v in res.values()) and not technical_errors
    coverage["acceptance_level"] = "delivered_video" if coverage["video_checked"] else ("rendered_frames" if args.stage == "final" else "contact_proxy")
    # 全片技术门通过不代表画质档位或视觉审片已通过。
    full_technical = args.stage == "final" and not coverage["partial"] and coverage["video_checked"] and allpass
    status = "ERROR" if technical_errors else ("PASS" if allpass else "FAIL")
    result = dict(passed=allpass, full_technical_pass=full_technical, status=status, coverage=coverage,
                  technical_errors=technical_errors, metrics=res)
    write_json(os.path.join(R, "accept.json"), result, ensure_ascii=False, indent=1)
    for k, v in res.items(): print(("PASS " if v["pass_"] else "FAIL ") + k, v["value"])
    print("SCOPE:", json.dumps(coverage, ensure_ascii=False))
    for error in technical_errors: print("ERROR:", error)
    if args.stage == "final" and not video_path:
        label = "ACCEPT FRAMES" + (" PARTIAL" if coverage["partial"] else "")
    else:
        label = "ACCEPT" if args.stage == "final" and not coverage["partial"] else "ACCEPT " + args.stage.upper() + (" PARTIAL" if coverage["partial"] else "")
    print(label + ":", status)
    return 2 if technical_errors else (0 if allpass else 1)

def cli():
    parser = argparse.ArgumentParser(description="previs-pro分阶段验收；0通过，1质量失败，2技术/证据错误")
    parser.add_argument("project"); parser.add_argument("run"); parser.add_argument("--spec")
    parser.add_argument("--stage", choices=("contact", "final"), default="contact")
    parser.add_argument("--shots", help="显式局部检查，逗号分隔；永不宣称正式全片通过")
    parser.add_argument("--video", help="成片路径；final时重新ffprobe及mpdecimate")
    args = parser.parse_args()
    try: return main(args)
    except Exception as exc:
        result = dict(passed=False, full_technical_pass=False, status="ERROR", stage=args.stage,
                      technical_errors=[f"{type(exc).__name__}: {exc}"], metrics={})
        try:
            with open(os.path.join(args.run, "accept.json"), "w") as out: json.dump(result,out,ensure_ascii=False,indent=1)
        except OSError: pass
        print("ACCEPT ERROR:", result["technical_errors"][0], file=sys.stderr)
        return 2

if __name__ == "__main__": sys.exit(cli())
