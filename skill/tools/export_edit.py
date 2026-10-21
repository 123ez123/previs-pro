"""previs-pro exporter + editor.
 - per-shot greybox clips (RUN/export/clips/SHxx.mp4) with burned-in shot ID
 - first frame of each shot (RUN/export/first_frames/SHxx.jpg) — Seedance image input
 - 3-layer Seedance prompts (RUN/export/seedance_prompts.md / .json)
 - final edit with audio -> OUT.mp4
usage: python export_edit.py PROJECT RUN OUT.mp4 [audio.wav]
Exit: 0 success; 2 video exists but G13 quality failed; 3 technical/evidence failure."""
import json, os, sys, subprocess, shutil, glob
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from accept import EvidenceError, validate_frames, probe_video, measure_video_mpdecimate, measure_video_motion_scope, read_json, write_json

def main():
    P, R, OUT = sys.argv[1:4]; AUD = sys.argv[4] if len(sys.argv) > 4 else None
    D = {s["id"]: s for s in read_json(os.path.join(P, "director.json"))["shots"]}
    DP = {s["id"]: s for s in read_json(os.path.join(P, "dp.json"))["shots"]}
    TM = read_json(os.path.join(P, "timing.json")); fps = TM["fps"]
    # 在创建输出前核对完整时间线，拒绝缺镜、缺帧、多帧、错号和非24fps。
    frame_paths = validate_frames(TM, R)
    timing_ids = {s["id"] for s in TM["shots"]}
    if set(D) != timing_ids or set(DP) != timing_ids:
        raise EvidenceError("director/dp与timing镜头覆盖不一致")
    for filename in ("director.json", "dp.json"):
        entries = read_json(os.path.join(P, filename))["shots"]
        if len(entries) != len(timing_ids): raise EvidenceError(filename + "存在重复/缺失镜头")
    want = sum(s["frames"] for s in TM["shots"])
    if abs(TM["total_sec"] - want/fps) > 1e-6:
        raise EvidenceError("timing总时长与总帧数不一致")
    sets = read_json(os.path.join(P, "sets.json"))
    E = os.path.join(R, "export"); os.makedirs(E + "/clips", exist_ok=True); os.makedirs(E + "/first_frames", exist_ok=True)
    # macOS 没有 Linux 的字体目录，镜头编号使用系统自带的 Arial；其他平台保持原路径。
    FONT = "/System/Library/Fonts/Supplemental/Arial.ttf" if sys.platform == "darwin" else "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
    if sys.platform == "win32":
        font_source = os.environ.get("PREVIS_FONT", "C:/Windows/Fonts/msyh.ttc")
        FONT = "previs_font.ttf"
        if os.path.abspath(font_source) != os.path.abspath(FONT):
            shutil.copyfile(font_source, FONT)
    clips = []; prompts = []
    # v7 colour legend + hand-off sheet (idea from scenario-labs scenario-blender-blockout, MIT; see skill/NOTICE)
    QA = read_json(os.path.join(R, "qa_report.json")) if os.path.exists(os.path.join(R, "qa_report.json")) else {}
    LEG = QA.get("legend", [])
    import kits as _kits
    # v6: identity table comes from the project's sets.json (actors[*].desc, e.g. "阿海（30岁渔民，藏蓝外套）"; fallback
    # name / id) — v5 had the 《末班车》 cast hardcoded, so every other project got an empty layer 2.
    NAME = {a: (A.get("desc") or A.get("name") or a) for a, A in sets.get("actors", {}).items()}
    VNAME = {v: V.get("desc") for v, V in sets.get("vehicles", {}).items() if V.get("desc")}
    PNAME = {p_: P_.get("desc") for p_, P_ in sets.get("props", {}).items() if P_.get("desc")}
    COL = {a: A.get("color") for a, A in sets.get("actors", {}).items()}; COL.update({l["entity"]: l["color"] for l in LEG})   # v7 auto identity colours
    LEGTXT = "；".join(f"{_kits.color_word(l['color'])}（{l['color']}）= {NAME.get(l['entity'], VNAME.get(l['entity'], l['entity']))}" for l in LEG)
    for s in TM["shots"]:
        sid = s["id"]; fr = frame_paths[sid]
        d, dp = D[sid], DP[sid]
        c = os.path.join(E, "clips", sid + ".mp4")
        txt = f"{sid}  {d['shot_size']} {dp.get('lens_mm')}mm"
        # v5: full-range JPEG frames -> limited-range yuv420p (not yuvj420p), near-lossless intermediate (CRF 12);
        # every rendered frame goes in exactly once (-frames:v = shot frames, constant 24 fps, no dup/drop)
        vf = f"drawtext=fontfile={FONT}:text='{txt}':x=16:y=h-34:fontsize=20:fontcolor=white@0.85:box=1:boxcolor=black@0.45,scale=in_range=full:out_range=tv,format=yuv420p"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(fps), "-start_number", str(s["gstart"]), "-i", os.path.join(R, "frames", sid, "%04d.jpg"),
                        "-frames:v", str(s["frames"]), "-vf", vf, "-fps_mode", "passthrough", "-c:v", "libx264", "-preset", "veryfast", "-crf", "12",
                        "-pix_fmt", "yuv420p", "-color_range", "tv", c], check=True)
        # 必须先核对每个中间片段；否则末次CFR编码可能用重复帧掩盖前段缺帧。
        clip_probe = probe_video(c)
        if clip_probe["frames"] != s["frames"] or not clip_probe["cfr24"]:
            raise EvidenceError(f"{sid}:中间片段帧数/恒定24fps不符: {clip_probe}")
        shutil.copy(fr[0], os.path.join(E, "first_frames", sid + ".jpg")); clips.append(c)
        # 3-layer Seedance prompt
        acts = d.get("actions", []); ln = d.get("dialogue", [])
        who = sorted({a["actor"] for a in acts if a["actor"] in NAME} | ({d["subject"].split(".")[0]} if isinstance(d["subject"], str) else set()) & set(NAME))
        L1 = (f"【第1层·灰盒角色与镜头】参考灰盒视频为构图/机位/运动的唯一依据：{d['shot_size']}，{d['angle']}角度，{dp.get('lens_mm')}mm，"
              f"运镜 {','.join(m['type'] for m in dp.get('moves', [])) or 'static'}（{dp.get('motivation') or '固定'}）。灰盒中的色块人偶仅代表位置与姿态。叙事目的：{d['dramatic_intent']}；观众焦点：{d['audience_focus']}。")
        # actors of this shot = action actors + subject + anyone with a line; vehicles / props named in the shot when described
        who = sorted(set(who) | {l["char"] for l in s["lines"] if l["char"] in NAME})
        txt_ = json.dumps(d, ensure_ascii=False) + json.dumps(dp, ensure_ascii=False)
        objs = [f"{sets['vehicles'][v]['color']} 色{'船' if sets['vehicles'][v].get('type') == 'boat' else '车'}体 = {VNAME[v]}" for v in VNAME if v in txt_] + \
               [f"{sets['props'][p_]['color']} 色道具块 = {PNAME[p_]}" for p_ in PNAME if p_ in txt_]
        L2 = "【第2层·资产/身份绑定】" + "；".join([f"{_kits.color_word(COL[w])}色（{COL[w]}）人偶 = {NAME[w]}" for w in who if w in sets["actors"]] + objs) + \
             "。全片颜色图例：" + LEGTXT + "。灰色人偶 = 背景群演（只是占位，按场景生成路人）；车辆有车灯+黑色格栅的一端是车头，暗红一端是车尾，不得倒开。皮克斯式 3D 动画质感，场景参照对应概念图。"
        steps = []; t = 0.0
        for a in acts:
            steps.append(f"{a['actor']} {a['verb']}（强度{a['intensity']}，{a.get('ref_speed','')}；预备：{a.get('anticipation','')}；冲击：{a.get('impact','')}；延续：{a.get('follow_through','')}）")
        for l in s["lines"]: steps.append(f"{l['at']:.1f}s {'(画外)' if l['offscreen'] else ''}{l['char']}：「{l['line']}」口型{'不' if l['offscreen'] else ''}需对上")
        L3 = f"【第3层·逐秒动作校正】时长 {s['dur']:.1f}s。" + "；".join(steps) + "。速度必须符合真实物理，不得放慢或匀速化。"
        prompts.append(dict(id=sid, dur=round(s["dur"], 2), layer1=L1, layer2=L2, layer3=L3, first_frame=f"first_frames/{sid}.jpg", clip=f"clips/{sid}.mp4"))
    write_json(os.path.join(E, "seedance_prompts.json"), prompts, ensure_ascii=False, indent=1)
    with open(os.path.join(E, "seedance_prompts.md"), "w") as f:
        for p in prompts: f.write(f"## {p['id']} ({p['dur']}s)\n{p['layer1']}\n\n{p['layer2']}\n\n{p['layer3']}\n\n")
    # ---- v7 handoff.md (Chinese): legend, cut list, blocked vs text-only, motion words, artifacts, tie-breaks
    G0 = min(s["gstart"] for s in TM["shots"])            # edit frame 0 = first rendered frame
    def _tc(f): f = f - G0; return f"{int(f//fps//60):02d}:{(f/fps)%60:05.2f}"
    QS = {r_["id"]: r_ for r_ in QA.get("shots", [])}
    H = ["# 交接单 handoff（灰盒预演 → 视频生成）", "", f"项目：{os.path.basename(os.path.abspath(P))}；{fps} fps；共 {len(TM['shots'])} 个镜头，"
         f"{sum(s['frames'] for s in TM['shots'])} 帧（{sum(s['frames'] for s in TM['shots'])/fps:.2f} 秒）。", "", "## 1. 颜色图例（颜色 → 实体/角色）", "",
         "| 颜色 | 色值 | 实体 | 身份 |", "|---|---|---|---|"]
    if any(e["placed"] for e in QA.get("crowd", [])): LEG = LEG + [dict(color=_kits.EXTRA_GREY, entity="灰色群演", role="群演/背景（灰，占位）")]
    for t_ in QA.get("traffic", []):
        if t_["placed"]: LEG = LEG + [dict(color=sets["locations"][t_["loc"]]["traffic"][int(t_["name"][7:].split("_")[0])].get("color", "#7f8790"), entity=f"路过车辆 {t_['name']}", role="车流（车灯+格栅一端为车头，暗红为车尾）")]
    for l in LEG: H.append(f"| {_kits.color_word(l['color'])} | {l['color']} | {NAME.get(l['entity'], VNAME.get(l['entity'], l['entity']))} | {l['role']} |")
    H += ["", "## 2. 剪辑表（精确时间码/帧）", "", "（帧号从成片第 0 帧算起）", "", "| 镜头 | 入点 | 出点 | 帧范围 | 帧数 | 景别/镜头 | 运镜 |", "|---|---|---|---|---|---|---|"]
    for s in TM["shots"]:
        d, dp = D[s["id"]], DP[s["id"]]
        H.append(f"| {s['id']} | {_tc(s['gstart'])} | {_tc(s['gend']+1)} | {s['gstart']-G0}–{s['gend']-G0} | {s['frames']} | {d['shot_size']} {dp.get('lens_mm')}mm | {','.join(m['type'] for m in dp.get('moves', [])) or 'static'} |")
    blocked = [NAME.get(a, a) for a in sets.get("actors", {})] + [VNAME.get(v, v) for v in sets.get("vehicles", {})] + [PNAME.get(p_, p_) for p_ in sets.get("props", {})]
    ks = QA.get("kit_summary", {}); nx = sum(1 for e in QA.get("crowd", []) if e["placed"]); nt = sum(1 for t in QA.get("traffic", []) if t["placed"])
    kitw = "；".join(f"{lid}：" + "、".join(f"{k}×{n}" for k, n in d_.items()) for lid, d_ in ks.items())
    words_only = set()
    for d in D.values():
        for k_ in ("sound", "fx", "environment_text", "offscreen"):
            v_ = d.get(k_)
            if isinstance(v_, str) and v_: words_only.add(v_)
    H += ["", "## 3. 已搭建（灰盒里有几何）vs 只存在于文字", "", "- 已搭建：" + "、".join(blocked) + (f"；布景套件 {kitw}" if kitw else "") + (f"；灰色群演 {nx} 个" if nx else "") + (f"；路过车辆 {nt} 辆" if nt else ""),
          "- 只在文字里（灰盒没有几何，按文字生成）：" + ("、".join(sorted(words_only)) if words_only else "声音、天气细节、表情、服装材质、招牌文字、商品细节、灯光氛围") + "；群演的长相/服装/步态（灰盒里只是滑行的灰色方块）。"]
    H += ["", "## 4. 每个镜头的运动状态（文字）", ""]
    for s in TM["shots"]:
        mw = QS.get(s["id"], {}).get("motion_words", {})
        cam = "、".join(m["type"] for m in DP[s["id"]].get("moves", [])) or "固定机位"
        H.append(f"- **{s['id']}**（{_tc(s['gstart'])}–{_tc(s['gend']+1)}）：" + "；".join(f"{NAME.get(k, VNAME.get(k, k))}：{v}" for k, v in mw.items()) + f"；摄影机：{cam}")
    H += ["", "## 5. 灰盒伪影（不要照抄进成片）", ""]
    art = []
    for s in TM["shots"]:
        q = QS.get(s["id"], {}); tc = f"{s['id']} {_tc(s['gstart'])}–{_tc(s['gend']+1)}"
        hist = (q.get("g13_render") or {}).get("creep") or []
        cr = [h_["creep"] for h_ in hist if "creep" in h_]; ex = [h_["exposure_lift"] for h_ in hist if "exposure_lift" in h_]
        if cr: art.append(f"- {tc}：为避免静帧自动加了轻微机位蠕动 {json.dumps(cr[-1], ensure_ascii=False)}，不是导演运镜，成片可按导演意图处理。")
        if ex: art.append(f"- {tc}：暗场曝光被抬高 {ex[-1]} EV，仅为可读性，成片按剧本光线。")
        if q.get("hidden_wild"): art.append(f"- {tc}：活动墙 {'、'.join(q['hidden_wild'])} 被隐藏以放机位，成片中墙是存在的。")
        if (q.get("g13_render") or {}).get("declared_still"): art.append(f"- {tc}：导演声明的静止镜头（{q['g13_render']['declared_still']}）。")
    art += ["- 全片：人偶没有四肢、不迈步，只是滑行；灰色群演是位置占位，成片请生成正常步行的路人。",
            "- 全片：地面网格/色块材质、无阴影细节、字幕条里的镜头编号都是灰盒标记。"]
    H += art
    H += ["", "## 6. 冲突裁决（tie-break）", "", "- 文字与视频对运动描述不一致时，以视频（灰盒）为准；对外观/身份描述不一致时，以文字为准。",
          "- 颜色只用于区分身份，不是服装颜色：服装以角色描述为准。", "- 车头方向以车灯+格栅一端为准；船头以白色船头标记为准。",
          "- 时长/剪辑点以本表帧号为准（24 fps），不得放慢或匀速化动作。", "- 灰盒里没有的东西不要自行加入画面主体位置；群演不得挡住摄影机与主体之间的视线。"]
    Path(os.path.join(E, "handoff.md")).write_text("\n".join(H) + "\n", encoding="utf-8"); print("handoff:", os.path.join(E, "handoff.md"))
    lst = os.path.join(E, "concat.txt"); Path(lst).write_text("".join(f"file '{os.path.abspath(c).replace(chr(39), chr(39)+chr(92)+chr(39)+chr(39))}'\n" for c in clips), encoding="utf-8")
    silent = os.path.join(E, "edit_silent.mp4")
    # v5 final encode: ONE pass from the concatenated intermediates at constant 24 fps (cfr), yuv420p limited range,
    # ~6 Mbps (was CRF 23 veryfast ~0.4 Mbps: blocking/judder on slow moves). Frame count is verified below.
    ENC = ["-r", str(fps), "-fps_mode", "cfr", "-c:v", "libx264", "-preset", "slow", "-b:v", "6M", "-maxrate", "8M", "-bufsize", "12M",
           "-pix_fmt", "yuv420p", "-color_range", "tv", "-movflags", "+faststart"]
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst] + ENC + ["-an", silent], check=True)
    if AUD:
        # v5: AAC overshoot on synthetic transients -> limit ~-1.4 dBFS (v6: this comment used to swallow `check=True)` -> SyntaxError)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", silent, "-i", AUD, "-map", "0:v", "-map", "1:a", "-c:v", "copy",
                        "-af", "alimiter=limit=0.85:level=false", "-c:a", "aac", "-b:a", "192k", "-shortest", OUT], check=True)
    else: shutil.copy(silent, OUT)
    probe = probe_video(OUT); nf = probe["frames"]
    print("frame check:", nf, "encoded /", want, "rendered", "OK" if nf == want else "MISMATCH")
    if nf != want or not probe["cfr24"]:
        raise EvidenceError(f"导出帧数/恒定24fps核对失败: expected={want}, actual={probe}")
    print(OUT, len(clips), "clips")
    # v6.1 stutter check on the DELIVERED file: ffmpeg mpdecimate (defaults) must keep >= 97 % of the frames
    holds={sid:d['static_reason'] for sid,d in DP.items() if d.get('static_reason')}
    holds.update({sh['id']:sh['g13_render']['declared_still'] for sh in QA.get('shots',[]) if (sh.get('g13_render') or {}).get('declared_still')})
    measurement = (measure_video_motion_scope(OUT, TM['shots'], holds) if os.path.isfile(os.path.join(P,'agent_contract.json')) and read_json(os.path.join(P,'agent_contract.json')).get('version')==2 else measure_video_mpdecimate(OUT, nf))
    measurement["video_path"] = os.path.abspath(OUT)
    measurement["video_probe"] = probe
    write_json(os.path.join(E, "mpdecimate.json"), measurement, ensure_ascii=False, indent=1)
    _kept, _rat = measurement["kept"], measurement["drop_ratio"]
    print("mpdecimate:", _kept, "kept /", measurement["frames"], f"({_rat*100:.1f}% dropped)", "OK" if measurement["pass_"] else "FAIL (> 3 %: near-duplicate frames, fix the shot motion, never pad)")
    return 0 if measurement["pass_"] else 2

if __name__ == "__main__":
    try:
        if len(sys.argv) not in (4, 5):
            raise EvidenceError("usage: export_edit.py PROJECT RUN OUT.mp4 [audio.wav]")
        sys.exit(main())
    except Exception as exc:
        # 保留原约定：2表示视频已生成但G13质量失败；3是证据/编码等技术失败。
        print(f"EXPORT ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(3)
