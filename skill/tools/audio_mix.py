"""previs-pro temp sound: dialogue (TTS) + synthesized scratch SFX + ambience beds on the edit timeline.
v6: everything is DATA-DRIVEN (nothing is written for one film):
  * one-shot SFX   <- physics events of the blocking (qa_report sfx: impacts, slams, swash 'surf'/'wash', 'splash', 'wave_hit',
                      'wood_thunk' boarding, ...) + footsteps of every gait on a location with  "footsteps": "sand"|"hard"
  * ambience beds  <- sets.locations.<L>.ambience  {"rain": 0.05, "clock": 0.08, "sea": 0.06, "wind": 0.03, ...}
                      (+ director shot sound_cue keywords 雨/风/海/浪/钟 add that bed for the shot)
  * engine beds    <- sets.vehicles.<V>.engine  {"kind": "boat_motor"|"scooter"|"bus"|"car", "gain": 0.06}; pitch and level
                      follow the vehicle's real speed from the motion evaluator, from its first drive to its last stop.
Writes OUT.wav and OUT.wav.json (manifest: which beds / sfx were placed where -> acceptance can verify the mix).
usage: python audio_mix.py PROJECT RUN OUT.wav"""
import json, os, sys, wave, math
import numpy as np
SR = 48000
rng = np.random.default_rng(7)
def env(n, a=0.002, d=0.2):
    t = np.arange(n)/SR; return (np.minimum(1, t/max(a, 1e-6))*np.exp(-t/d)).astype(np.float32)
def noise(sec): return rng.standard_normal(max(1, int(sec*SR))).astype(np.float32)
def lp(x, k): return np.convolve(x, np.ones(k)/k, mode='same').astype(np.float32)
def hp(x, k): return (x - lp(x, k)).astype(np.float32)
def tone(f, sec, wave="sin"):
    n = max(1, int(sec*SR)); ph = 2*np.pi*np.cumsum(np.broadcast_to(np.asarray(f, np.float64), (n,)))/SR
    return (np.sin(ph) if wave == "sin" else 2*((ph/(2*np.pi)) % 1)-1).astype(np.float32)
def slow_mod(sec, rate=0.12, depth=0.5, seed=0):
    t = np.arange(int(sec*SR))/SR; r = np.random.default_rng(seed)
    m = sum(np.sin(2*np.pi*rate*k*t + r.uniform(0, 6.28))/k for k in (1, 1.7, 2.9))
    return (1 + depth*m/1.8).astype(np.float32)
def N(sec): return int(sec*SR)
def _addp(*xs):
    """sum of clips of different lengths (zero-padded)"""
    n = max(len(x) for x in xs); o = np.zeros(n, dtype=np.float32)
    for x in xs: o[:len(x)] += x
    return o
SFX = {
 "growl":lambda: (tone(82,.7,'saw')*.2+lp(noise(.7),60)*.7)*env(N(.7),.08,.5),
 "chirp":lambda: tone(np.linspace(1500,3000,N(.4)),.4)*env(N(.4),.02,.16)*.12,
 "wing":lambda: lp(noise(.35),35)*env(N(.35),.04,.12)*.45,
 "bite":lambda: hp(noise(.15),12)*env(N(.15),.002,.04)*.15,
 "sigh":lambda: lp(noise(.9),40)*env(N(.9),.1,.4)*.18,
 "leaf":lambda: hp(noise(.4),8)*env(N(.4),.03,.15)*.09,
 # --- v5 interior / street kit (unchanged)
 "door_slam":   lambda: lp(noise(0.6), 30)*env(N(0.6), 0.001, 0.12)*3 + tone(55, 0.6)*env(N(0.6), 0.001, 0.15)*0.8,
 "keys_slam":   lambda: noise(0.25)*env(N(0.25), 0.0005, 0.03)*0.7 + tone(3200, 0.25)*env(N(0.25), 0.0005, 0.06)*0.25,
 "keys_soft":   lambda: tone(2800, 0.2)*env(N(0.2), 0.001, 0.04)*0.15,
 "bowl_clatter":lambda: tone(1300, 0.4)*env(N(0.4), 0.001, 0.1)*0.3 + noise(0.4)*env(N(0.4), 0.001, 0.05)*0.2,
 "glass_crack": lambda: noise(0.5)*env(N(0.5), 0.0005, 0.08)*0.6 + tone(4200, 0.5)*env(N(0.5), 0.001, 0.1)*0.15,
 "knock":       lambda: lp(noise(0.15), 40)*env(N(0.15), 0.001, 0.03)*2.5,
 "door_creak":  lambda: tone(np.linspace(380, 520, N(1.2)), 1.2, "saw")*env(N(1.2), 0.2, 0.8)*0.08,
 "paper":       lambda: noise(0.3)*env(N(0.3), 0.01, 0.1)*0.15,
 "impact_small":lambda: noise(0.2)*env(N(0.2), 0.001, 0.04)*0.4,
 "clatter":     lambda: noise(0.3)*env(N(0.3), 0.001, 0.06)*0.3,
 "skid":        lambda: tone(np.linspace(1500, 900, N(1.6)), 1.6, "saw")*env(N(1.6), 0.02, 0.9)*0.12 + noise(1.6)*env(N(1.6), 0.02, 0.8)*0.2,
 "bus_brake":   lambda: noise(2.4)*np.concatenate([env(N(1.9), 0.05, 1.5)*0.15, env(N(0.5), 0.001, 0.3)*0.6]),
 "bell":        lambda: (tone(2100, 0.8)+tone(2650, 0.8))*env(N(0.8), 0.001, 0.25)*0.12,
 "scooter_rev": lambda: tone(np.linspace(90, 260, N(2.5)), 2.5, "saw")*env(N(2.5), 0.05, 2.0)*0.12,
 "bus_engine":  lambda: tone(48, 3.0, "saw")*env(N(3.0), 0.3, 2.0)*0.12,
 # --- v6 water / beach / boat kit
 # breaking wave: low rumble swells in (~0.5 s), crashes, then a long fizzing decay
 "surf":        lambda: (lp(noise(3.2), 60)*1.6 + hp(noise(3.2), 8)*0.35) * np.concatenate([np.linspace(0, 1, N(0.5))**2, np.exp(-np.arange(N(2.7))/SR/0.9)]).astype(np.float32)*0.55,
 # backwash: thin hiss / gravel fizz that fades out
 "wash":        lambda: hp(noise(2.2), 5)*np.concatenate([np.linspace(0.2, 1, N(0.4)), np.linspace(1, 0, N(1.8))**2]).astype(np.float32)*0.22,
 "splash":      lambda: (hp(noise(0.7), 4)*0.9 + lp(noise(0.7), 25)*0.8)*env(N(0.7), 0.003, 0.18)*0.7,
 "splash_small":lambda: (hp(noise(0.4), 4)*0.6 + lp(noise(0.4), 25)*0.4)*env(N(0.4), 0.003, 0.09)*0.5,
 # bow slamming into a crest: hull thump + big splash
 "wave_hit":    lambda: _addp(tone(np.linspace(90, 45, N(0.6)), 0.6)*env(N(0.6), 0.002, 0.12)*1.2, (hp(noise(1.2), 4)*0.9 + lp(noise(1.2), 20))*env(N(1.2), 0.005, 0.3)*0.8),
 "wood_thunk":  lambda: (tone(170, 0.3)*0.9 + tone(330, 0.3)*0.4)*env(N(0.3), 0.001, 0.06) + lp(noise(0.3), 12)*env(N(0.3), 0.0005, 0.02)*0.6,
 "step_sand":   lambda: lp(noise(0.16), 18)*env(N(0.16), 0.01, 0.045)*0.55 + hp(noise(0.16), 6)*env(N(0.16), 0.005, 0.03)*0.12,
 "step_hard":   lambda: lp(noise(0.12), 30)*env(N(0.12), 0.001, 0.02)*1.2,
}
def bed(kind, sec, gain, seed=0, speed=None):
    """continuous ambience / engine bed of `sec` seconds. speed: per-sample vehicle speed array (m/s) for engines."""
    n = N(sec)
    if kind == "rain":  return lp(noise(sec), 6)*gain
    if kind == "sea":   # distant surf wash: low rumble with slow swell modulation + a little hiss
        return (lp(noise(sec), 90)*2.2 + hp(noise(sec), 6)*0.25)*slow_mod(sec, 0.11, 0.7, seed)[:n]*gain
    if kind == "wind":  return (lp(hp(noise(sec), 40), 8)*1.6)*slow_mod(sec, 0.07, 0.8, seed + 3)[:n]*gain
    if kind == "clock":
        out = np.zeros(n, np.float32); k_ = SFX["knock"]()*gain          # one tick per second
        for s in range(int(sec)):
            i = int((s + 0.5)*SR)
            if i < n: m = min(len(k_), n - i); out[i:i+m] += k_[:m]
        return out
    if kind in ("boat_motor", "scooter", "bus", "car"):
        v = speed if speed is not None else np.zeros(n)
        vref = {"boat_motor": 7.0, "scooter": 14.0, "bus": 12.0, "car": 20.0}[kind]
        x = np.clip(v/vref, 0, 1)
        if kind == "boat_motor":   # two-stroke outboard: buzzing saw + putter AM, idles at ~40 % level
            f = 38 + 85*x; s_ = tone(f*2, sec, "saw")*0.6 + tone(f, sec, "saw")*0.5 + lp(noise(sec), 10)*0.3
            am = 0.75 + 0.25*np.sin(2*np.pi*np.cumsum(f/2)/SR)
            return (s_*am*(0.4 + 0.6*x)*gain).astype(np.float32)
        if kind == "scooter": f = 70 + 140*x; return (tone(f, sec, "saw")*gain).astype(np.float32)
        f = (45 if kind == "bus" else 60) + 60*x; return (tone(f, sec, "saw")*(0.5 + 0.5*x)*gain).astype(np.float32)
    return np.zeros(n, np.float32)
CUE = {"雨": "rain", "风": "wind", "海": "sea", "浪": "sea", "钟": "clock"}

def plan(P, R=None):
    """-> dict(events=[(kind, edit_t, gain)], beds=[(kind, a, b, gain, extra)], lines=[...]); no audio rendered."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import motion
    J = lambda n: json.load(open(os.path.join(P, n)))
    tm, sets, blk, D = J("timing.json"), J("sets.json"), J("blocking.json"), J("director.json")
    fps = tm["fps"]
    rep = json.load(open(os.path.join(R, "qa_report.json"))) if R and os.path.exists(os.path.join(R, "qa_report.json")) else None
    SC = motion.Scene(sets, blk, {s["id"]: (s["seq"], s["start"]) for s in tm["shots"]})
    sfx = rep["sfx"] if rep else SC.sfx
    def seq_to_edit(q, t):
        for s in tm["shots"]:
            if s["seq"] == q and s["start"] - 1e-6 <= t < s["start"] + s["dur"]:
                return (s["gstart"]-1)/fps + (t - s["start"])
        return None
    events = []
    for q, t, kind, inten in sfx:
        g = seq_to_edit(q, t)
        if g is not None and kind in SFX: events.append((kind, round(g, 3), 0.6 + 0.12*inten))
    # footsteps from gait (stride = 1.4 m walk / 2.2 m run, one step per half stride)
    for q_ in blk["sequences"]:
        L = sets["locations"].get(q_.get("location"), {}); fk = L.get("footsteps")
        if not fk: continue
        kind = "step_sand" if fk == "sand" else "step_hard"
        for s in tm["shots"]:
            if s["seq"] != q_["id"]: continue
            for an, e in SC.seqs[q_["id"]].items():
                if e["kind"] != "actor": continue
                last = None
                for k in range(s["frames"]):
                    t = s["start"] + k/fps; g = e["gait"].at(t)
                    if not g: last = None; continue
                    gk, dist, v = g; half = (1.4 if gk == "walk" else 2.2)*e["H"]/1.75/2; n_ = int(dist/half)
                    if last is not None and n_ != last: events.append((kind, round((s["gstart"]-1)/fps + k/fps, 3), 0.5 + 0.1*min(3, v)))
                    last = n_
    # ambience beds per location span (+ sound_cue overlays per shot)
    beds = []
    spans = {}
    for s in tm["shots"]:
        a, b = (s["gstart"]-1)/fps, s["gend"]/fps; r = spans.setdefault(s["seq"], [a, b]); r[0] = min(r[0], a); r[1] = max(r[1], b)
    loc_of = {q_["id"]: q_.get("location") for q_ in blk["sequences"]}
    for q, (a, b) in spans.items():
        for kind, gain in sets["locations"].get(loc_of.get(q), {}).get("ambience", {}).items():
            beds.append((kind, a, b, float(gain), {}))
    DSH = {x["id"]: x for x in D["shots"]}
    for s in tm["shots"]:
        cue = DSH.get(s["id"], {}).get("sound_cue", "")
        have = {k for k, a_, b_, g_, _ in beds if a_ <= (s["gstart"]-1)/fps < b_}
        for ch, kind in CUE.items():
            if ch in (cue or "") and kind not in have:
                beds.append((kind, (s["gstart"]-1)/fps, s["gend"]/fps, 0.03, {"cue": s["id"]})); have.add(kind)
    # engine beds following real vehicle speed
    for vn, V in sets.get("vehicles", {}).items():
        eng = V.get("engine")
        if not eng: continue
        eng = {"kind": eng} if isinstance(eng, str) else eng
        for q_ in blk["sequences"]:
            drives = [ev for tr in q_["tracks"] if tr.get("vehicle") == vn for ev in tr["events"] if ev.get("op") == "drive"]
            if not drives: continue
            evs = [e for e in SC.events if e["seq"] == q_["id"] and e["ent"] == vn and e["op"] == "drive"]
            if not evs: continue
            t0 = min(e["t0"] for e in evs) - eng.get("pre", 0.6); t1 = max(e["t1"] for e in evs) + eng.get("post", 1.0)
            for s in tm["shots"]:
                if s["seq"] != q_["id"]: continue
                a = max(t0, s["start"]); b = min(t1, s["start"] + s["dur"])
                if b - a < 0.05: continue
                ts = np.linspace(a, b, max(2, int((b - a)*50)))
                ps = [SC.vehicle_state(q_["id"], vn, float(t))[0] for t in ts]
                sp = [0.0] + [math.dist(ps[i][:2], ps[i-1][:2])/(ts[i]-ts[i-1]) for i in range(1, len(ts))]
                ea = (s["gstart"]-1)/fps + (a - s["start"])
                beds.append((eng.get("kind", "car"), round(ea, 3), round(ea + (b - a), 3), float(eng.get("gain", 0.06)), {"speed_t": [float(x - a) for x in ts], "speed": sp}))
    lines = [dict(key=l["key"], gtime=l["gtime"]) for l in tm["lines"]]
    return dict(events=events, beds=beds, lines=lines, total=tm["total_sec"] + 0.5)

def render(P, R, OUT):
    pl = plan(P, R); total = pl["total"]
    mix = np.zeros((int(total*SR), 2), np.float32)
    def put(sig, t, gain=1.0, pan=0.0):
        i = int(t*SR)
        if i < 0 or i >= len(mix): return
        sig = sig[:len(mix)-i]
        mix[i:i+len(sig), 0] += sig*gain*(1-pan)*0.5*2**0.5; mix[i:i+len(sig), 1] += sig*gain*(1+pan)*0.5*2**0.5
    for k, (kind, a, b, gain, ex) in enumerate(pl["beds"]):
        sec = b - a + 0.05; sp = None
        if "speed" in ex: sp = np.interp(np.arange(N(sec))/SR, ex["speed_t"], ex["speed"])
        sig = bed(kind, sec, gain, seed=k, speed=sp)
        fade = min(N(0.25), len(sig)//4); w = np.ones(len(sig), np.float32)
        if fade > 1: w[:fade] = np.linspace(0, 1, fade); w[-fade:] = np.linspace(1, 0, fade)
        put(sig*w, a, 1.0, 0.25 if kind == "clock" else 0.0)
    for kind, t, gain in pl["events"]: put(SFX[kind](), t, gain)
    A = os.path.join(P, "audio")
    for ln in pl["lines"]:
        w = os.path.join(A, ln["key"] + ".wav")
        if not os.path.exists(w): continue
        with wave.open(w) as f: x = np.frombuffer(f.readframes(f.getnframes()), np.int16).astype(np.float32)/32768
        put(x, ln["gtime"], 1.4, 0.0)
    peak = np.max(np.abs(mix)) or 1; mix = np.tanh(mix/peak*1.6)*0.85        # v5 limiter (export adds alimiter + AAC 192k)
    with wave.open(OUT, "w") as f:
        f.setnchannels(2); f.setsampwidth(2); f.setframerate(SR); f.writeframes((mix*32767).astype(np.int16).tobytes())
    man = dict(beds=[dict(kind=k, a=a, b=b, gain=g, **({"cue": ex["cue"]} if "cue" in ex else {})) for k, a, b, g, ex in pl["beds"]],
               sfx={}, events=[dict(kind=k, t=t) for k, t, _ in pl["events"]])
    for k, t, _ in pl["events"]: man["sfx"][k] = man["sfx"].get(k, 0) + 1
    json.dump(man, open(OUT + ".json", "w"), ensure_ascii=False, indent=1)
    print(OUT, f"{len(mix)/SR:.1f}s", "beds:", sorted({b["kind"] for b in man["beds"]}), "sfx:", man["sfx"])

if __name__ == "__main__":
    render(*sys.argv[1:4])
