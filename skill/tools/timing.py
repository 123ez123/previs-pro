"""previs-pro timing calculator: shot durations from duration_feel + dialogue audio + director min/explicit,
then shot start times inside each sequence and global frame ranges. Writes timing.json.
No per-scene-type seconds: duration_feel words map to a *starting point*; dialogue and action length dominate.
usage: python timing.py PROJECT_DIR [--fps 24]"""
import json, sys, os, math
FEEL = {"瞬间": 0.6, "短促": 1.3, "正常": 2.4, "延留": 3.8, "拖长到不适": 6.0}
LEAD, GAP, TAIL = 0.25, 0.3, 0.45

def compute(P, fps=24, markers=None, need=None, trim=None):
    """need[sid] = seconds the shot's show_in actions require (union of their windows, measured from the cut);
    trim[sid] = (<= 0) time handed to a later shot whose action starts early. v6: both are ABSOLUTE per-shot values
    recomputed every iteration (v5 accumulated '+need_end' per event, so two show_in actions in one shot stacked their
    extensions and a shot could only ever grow)."""
    markers = markers or {}; need = need or {}; trim = trim or {}
    d = json.load(open(os.path.join(P, "director.json")))
    am = {}
    ap = os.path.join(P, "audio", "manifest.json")
    if os.path.exists(ap): am = json.load(open(ap))
    out = {"fps": fps, "shots": [], "lines": []}
    seq_t = {}; gframe = 1
    for sh in d["shots"]:
        q = sh["seq"]; t0 = seq_t.get(q, 0.0)
        # dialogue placement
        cur = sh.get("dialogue_lead", LEAD); lines = []
        for i, ln in enumerate(sh.get("dialogue", [])):
            key = f'{sh["id"]}_{i}'; L = am.get(key, {}).get("dur", 0.18*len(ln["line"]) + 0.3)
            at = ln.get("at", cur)
            lines.append(dict(key=key, char=ln["char"], line=ln["line"], at=at, dur=L, offscreen=ln.get("offscreen", False)))
            cur = at + L + ln.get("pause_after", GAP)
        dl = (lines[-1]["at"] + lines[-1]["dur"] + sh.get("dialogue_tail", TAIL)) if lines else 0
        feel = FEEL.get(sh.get("duration_feel", "正常"), 2.4)
        base = sh.get("dur") or max(feel, dl, sh.get("min_dur", 0))
        if sh.get("end_at"):       # physics-driven cut point: shot ends at a blocking marker (e.g. "@bus_turn+0.3")
            import re
            m = re.match(r"@([\w.]+)\s*([+-]\s*[\d.]+)?", sh["end_at"]); k = q + ":" + m.group(1)
            if k in markers: base = max(0.4, markers[k] + float((m.group(2) or "0").replace(" ", "")) - t0)
        nd = 0.0 if sh.get("dur") else need.get(sh["id"], 0.0)
        dur = max(0.4, max(base, nd) + trim.get(sh["id"], 0.0))
        nf = max(1, round(dur*fps)); dur = nf/fps
        out["shots"].append(dict(id=sh["id"], seq=q, start=t0, dur=dur, frames=nf, gstart=gframe, gend=gframe+nf-1, lines=lines,
                                 base_dur=round(base, 3), dialogue_end=round(dl, 3), action_need=round(nd, 3), trim=round(trim.get(sh["id"], 0.0), 3)))
        for ln in lines: out["lines"].append(dict(ln, shot=sh["id"], gtime=(gframe-1)/fps + ln["at"]))
        seq_t[q] = t0 + dur; gframe += nf
    out["total_sec"] = (gframe-1)/fps
    return out

def _tail(ev):
    if ev.get("tail") is not None: return ev["tail"]
    return 0.35 if ev["op"] in ("throw", "door", "fall", "topple", "drive", "shake") else 0.12

def solve(P, fps=24):
    """iterate: timing -> compile blocking (markers) -> timing with end_at + action windows, until stable.
    Shot length = max(dialogue, feel floor / min_dur / end_at, UNION of its show_in action windows) - time lent to a
    later shot's early action. Recomputed from scratch each round, so it shrinks as well as grows."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import motion
    sets = json.load(open(os.path.join(P, "sets.json"))); blk = json.load(open(os.path.join(P, "blocking.json")))
    mk = {}; need = {}; trim = {}
    D = json.load(open(os.path.join(P, "director.json")))
    locked = {s["id"] for s in D["shots"] if s.get("dur")}
    for it in range(12):
        o = compute(P, fps, mk, need, trim)
        sc = motion.Scene(sets, blk, {s["id"]: (s["seq"], s["start"]) for s in o["shots"]})
        changed = sc.markers != mk; mk = dict(sc.markers)
        if changed and it < 3: continue        # let physics markers (end_at) settle before window adjustments
        byid = {s["id"]: s for s in o["shots"]}; order = [s["id"] for s in o["shots"]]
        # union of action windows per shot: every show_in action must finish (+ tail / follow-through) before the cut
        nn = {}
        for ev in sc.events:
            sid = ev.get("show_in")
            if not sid or sid not in byid or sid in locked: continue
            nn[sid] = max(nn.get(sid, 0.0), ev["t1"] + _tail(ev) - byid[sid]["start"])
        nn = {k: round(v, 4) for k, v in nn.items() if v > byid[k]["base_dur"] + 0.5/fps}
        if any(abs(nn.get(k, 0) - need.get(k, 0)) > 0.5/fps for k in set(nn) | set(need)): changed = True
        need = nn
        # an action that starts before (cut + 0.12 s) takes the time back from earlier unlocked shots of its sequence
        for ev in sc.events:
            sid = ev.get("show_in")
            if not sid or sid not in byid: continue
            s = byid[sid]; st = s["start"]
            # v6: an event anchored to its own shot ("SH02+1.2") moves with the cut, so lending it time can never
            # help (T10: the swash/crest approach windows drained SH01/SH08 to 0.6 s). The approach of a wave
            # before the cut is fine (it travels in from off-screen).
            tr = ev.get("tref")
            if isinstance(tr, str) and tr.replace(" ", "").startswith(sid): continue
            early = st + 0.12 - ev["t0"]
            if ev.get("cut_on_action"): early = st - 0.6 - ev["t0"]
            if early > 1/fps:
                i = order.index(sid); left = early
                for j in range(i-1, -1, -1):
                    pj = order[j]
                    if byid[pj]["seq"] != s["seq"]: break
                    if pj in locked: continue
                    ln = byid[pj]["lines"]; floor = max(0.6, (ln[-1]["at"] + ln[-1]["dur"] + 0.2) if ln else 0.6)
                    shj = next(x for x in D["shots"] if x["id"] == pj)     # v6: feel floor (75 %) and min_dur are never lent away
                    floor = max(floor, shj.get("min_dur", 0), 0.75*FEEL.get(shj.get("duration_feel", "正常"), 2.4))
                    for e2 in sc.events:          # never trim a shot below the window of its own show_in actions
                        if e2.get("show_in") == pj: floor = max(floor, e2["t1"] + 0.12 - byid[pj]["start"])
                    take = min(left, byid[pj]["dur"] - floor)
                    if take > 1/fps: trim[pj] = trim.get(pj, 0) - take; left -= take; changed = True
                    if left <= 1/fps: break
        if not changed: break
    # final verification on the converged timing: anything still outside its window is a WARN for the motion role
    o = compute(P, fps, mk, need, trim)
    sc = motion.Scene(sets, blk, {s["id"]: (s["seq"], s["start"]) for s in o["shots"]})
    byid = {s["id"]: s for s in o["shots"]}
    notes = []
    for s in o["shots"]:
        if s["action_need"] > s["base_dur"] + 1e-3: notes.append(f"{s['id']}: 动作窗口并集需要 {s['action_need']:.2f}s > 基础 {s['base_dur']:.2f}s → 延长 {s['action_need']-s['base_dur']:.2f}s")
        if s["trim"] < -1e-3: notes.append(f"{s['id']}: 缩短 {-s['trim']:.2f}s（让给下一镜提前开始的动作）")
    for ev in sc.events:
        sid = ev.get("show_in")
        if not sid or sid not in byid: continue
        s = byid[sid]; st, en = s["start"], s["start"] + s["dur"]
        if ev["t0"] < st + 0.05 and not (ev.get("cut_on_action") and ev["t0"] >= st - 0.6): notes.append(f"WARN {sid}: {ev['ent']}.{ev['op']} 在切点前 {st + 0.05 - ev['t0']:.2f}s 已开始")
        if ev["t1"] > en + 0.05: notes.append(f"WARN {sid}: {ev['ent']}.{ev['op']} 在切点后 {ev['t1'] - en:.2f}s 才结束")
    o["markers"] = mk; o["auto_adjust"] = {s["id"]: round(s["dur"] - s["base_dur"], 3) for s in o["shots"] if abs(s["dur"] - s["base_dur"]) > 0.5/fps}
    o["notes"] = notes
    o["events"] = [e for e in sc.events if e.get("show_in")]
    return o

if __name__ == "__main__":
    P = sys.argv[1]; o = solve(P)
    json.dump(o, open(os.path.join(P, "timing.json"), "w"), ensure_ascii=False, indent=1)
    print("shots %d  total %.1fs" % (len(o["shots"]), o["total_sec"]))
    for s in o["shots"]: print(f'{s["id"]:8s} {s["seq"]} start {s["start"]:6.2f} dur {s["dur"]:5.2f}')
