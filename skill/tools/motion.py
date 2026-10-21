"""previs-pro motion evaluator. Compiles blocking.json (sequences of events) into time functions
for actors (root + joint angles), props, doors and vehicles. Pure python; the Blender builder
bakes these per frame and the camera solver / checks query the SAME functions, so camera aim,
speed measurement and render can never disagree.

Conventions: z-up metres. yaw in degrees, yaw 0 = facing +Y, positive = counter-clockwise (facing -X at 90).
Event time "t" is seconds inside the sequence, or a string "SHOTID+0.4" (shot-relative) or "@marker+0.1".
"""
import math, re
import collide
import spatial_paths,proxy_geometry
from physics import VERBS, verb, Profile, ballistic, ballistic_pos, fall_time, door_duration, ease, G, gait_speed

# ---------------------------------------------------------------- rig
def rig_dims(H):
    s = H / 1.75
    return dict(s=s, hip=0.95*s, torso=0.50*s, neck=0.08*s, head_r=0.11*s, sh_w=0.20*s, sh_drop=0.05*s,
                ua=0.30*s, fa=0.28*s, hip_w=0.10*s, thigh=0.46*s, shin=0.46*s)

POSES = {   # degrees. spine/neck: +forward lean. sh: +forward raise, sho: +outward. el: +bend. hip:+forward. kn:+bend. z: root drop (m, scaled)
 "stand":   dict(),
 "sit":     dict(hipL=90, hipR=90, knL=90, knR=90, z=-0.47, spine=5, shL=20, shR=20, elL=30, elR=30),
 "sit_read":dict(hipL=90, hipR=90, knL=90, knR=90, z=-0.47, spine=12, neck=25, shL=45, shR=45, elL=70, elR=70, shoL=10, shoR=10),
 "sit_table":dict(hipL=90, hipR=90, knL=90, knR=90, z=-0.47, spine=6, neck=0, shL=50, shR=50, elL=60, elR=60, shoL=8, shoR=8),
 "sit_hunch":dict(hipL=95, hipR=95, knL=100, knR=100, z=-0.47, spine=30, neck=20, shL=55, shR=55, elL=95, elR=95),
 "kneel_chair":dict(hipL=10, hipR=10, knL=90, knR=90, z=-0.02, spine=20, neck=15, shL=50, shR=50, elL=40, elR=40),
 "hug_obj": dict(shL=40, shR=40, elL=95, elR=95, shoL=-10, shoR=-10, spine=8),
 "arms_open":dict(shL=30, shR=30, shoL=70, shoR=70, elL=10, elR=10),
 "reach_R": dict(shR=80, elR=10, spine=10),
 "offer_R": dict(shR=60, elR=25, spine=8, neck=10),
 "offer_both":dict(shL=55, shR=55, elL=30, elR=30, spine=10),
 "raise_R": dict(shR=150, elR=20),              # throw wind-up / knock raise
 "throw_R_wind": dict(shR=-40, elR=60, sho_R=0, spine=-10),
 "throw_R_release": dict(shR=70, elR=0, spine=25),
 "knock":   dict(shR=75, elR=100),
 "point_R": dict(shR=90, elR=0),
 "crouch":  dict(hipL=80, hipR=80, knL=110, knR=110, z=-0.35, spine=40, shL=50, shR=50),
 "bend_pick":dict(hipL=40, hipR=40, knL=50, knR=50, z=-0.15, spine=55, shR=70, shL=40, neck=10),
 "hold_frame":dict(shL=35, shR=35, elL=80, elR=80, neck=25, spine=5),
 "ride":    dict(hipL=70, hipR=70, knL=80, knR=80, z=-0.25, spine=25, shL=60, shR=60, elL=30, elR=30),
 "ride_back":dict(hipL=70, hipR=70, knL=80, knR=80, z=-0.22, spine=20, shL=55, shR=40, elL=60, elR=95),
 "head_down":dict(neck=35, spine=10),
 "shoulders_shake":dict(spine=15, neck=20, shL=40, shR=40, elL=95, elR=95),
 "hand_hold_L": dict(shL=12, shoL=8),
 "hand_hold_R": dict(shR=12, shoR=8),
 "shout":   dict(spine=-8, neck=-10, shL=10, shR=10, shoL=20, shoR=20),
 # v6 ground / lying poses (box proxy: whole body pivots at the PELVIS: tilt = pitch of the body, +forward / -backward;
 # roll = lean onto the right side +). yaw of a lying actor = the direction the LEGS point (= where he faces once he sits up).
 # Pelvis heights: lie_back 0.13 m, lie_side 0.19 m, sit_ground 0.12 m -> the boxes rest ON the ground, never in it.
 "lie_back":  dict(tilt=-90, z=-0.82, neck=-4, shL=8, shR=8),                    # supine, face up
 "lie_back_lookup": dict(tilt=-90, z=-0.82, neck=35, shL=8, shR=8),             # supine, head raised toward the feet
 "lie_elbows":dict(tilt=-62, hipL=62, hipR=62, z=-0.80, neck=20, shL=-30, shR=-30, elL=80, elR=80),   # propped on elbows (lie->sit waypoint)
 "lie_side":  dict(roll=90, z=-0.76, hipL=25, hipR=25, knL=35, knR=35, spine=8, neck=-10, shL=40, shR=40),
 "sit_ground":dict(hipL=90, hipR=90, z=-0.83, spine=12, neck=6, shL=-25, shR=-25),            # sitting on sand, legs straight forward
 "sit_ground_hunch":dict(hipL=95, hipR=95, z=-0.83, spine=32, neck=18, shL=40, shR=40, elL=90, elR=90),
 "sit_boat":  dict(hipL=90, hipR=90, knL=90, knR=90, z=-0.47, spine=8, shL=30, shR=30, elL=40, elR=40),   # on a thwart (seat height 0.32 m + floor)
 "sit_boat_tiller": dict(hipL=90, hipR=90, knL=90, knR=90, z=-0.47, spine=10, neck=5, shR=55, elR=35, shoR=25, shL=25, elL=40),
 "brace":     dict(hipL=90, hipR=90, knL=90, knR=90, z=-0.47, spine=-6, neck=-8, shL=70, shR=70, elL=20, elR=20, shoL=25, shoR=25),  # seated, bracing against a hit
 "step_high": dict(hipL=70, knL=80, spine=12, shL=20, shR=-10),                 # stepping over a gunwale (lead leg raised)
}
JOINTS = ["spine","neck","shL","shR","shoL","shoR","elL","elR","hipL","hipR","knL","knR","z","tilt","roll"]
# poses whose pelvis is at the ground: get_up / lie_down route through these waypoints (never through the floor)
GROUND_POSES = ("lie_back", "lie_back_lookup", "lie_elbows", "lie_side", "sit_ground", "sit_ground_hunch")

def pose_vals(name):
    if isinstance(name, dict): d = name
    else:
        d = {}
        for part in name.split("+"):          # poses combine: "sit+offer_R"
            d.update(POSES[part.strip()])
    return {j: d.get(j, 0.0) for j in JOINTS}

# ---------------------------------------------------------------- small linear algebra
def rotx(a):
    c, s = math.cos(a), math.sin(a); return [[1,0,0],[0,c,-s],[0,s,c]]
def roty(a):
    c, s = math.cos(a), math.sin(a); return [[c,0,s],[0,1,0],[-s,0,c]]
def rotz(a):
    c, s = math.cos(a), math.sin(a); return [[c,-s,0],[s,c,0],[0,0,1]]
def mm(A, B): return [[sum(A[i][k]*B[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
def mv(A, v): return [sum(A[i][k]*v[k] for k in range(3)) for i in range(3)]
def add(a, b): return [a[i]+b[i] for i in range(3)]

def joint_rot(j, val, side=None):
    """convert intuitive degrees to the local euler used in Blender (XYZ order: R = Ry*Rx)."""
    r = math.radians(val)
    return r

def fk(H, root, yaw_deg, pv):
    """forward kinematics -> dict of world points: pelvis, chest, neck, head, head_top, hand_L/R, foot_L/R, eye."""
    d = rig_dims(H); s = d["s"]
    R0 = rotz(math.radians(yaw_deg))
    pel = add(root, mv(R0, [0, 0, d["hip"] + pv["z"]*s]))
    # v6: whole-body tilt/roll pivots at the pelvis (lying, propped up, lying on the side). Blender: pelvis empty YXZ euler.
    Rb = mm(R0, mm(rotx(-math.radians(pv.get("tilt", 0.0))), roty(math.radians(pv.get("roll", 0.0)))))
    Rsp = mm(Rb, rotx(-math.radians(pv["spine"])))
    neck = add(pel, mv(Rsp, [0, 0, d["torso"]]))
    Rnk = mm(Rsp, rotx(-math.radians(pv["neck"])))
    head = add(neck, mv(Rnk, [0, 0, d["neck"] + d["head_r"]]))
    out = dict(root=list(root), pelvis=pel, chest=add(pel, mv(Rsp, [0,0,d["torso"]*0.7])), neck=neck, head=head,
               head_top=add(head, mv(Rnk, [0,0,d["head_r"]])), eye=add(head, mv(Rnk, [0, d["head_r"]*0.8, 0.01])))
    arm_rotations = {}
    for side, sx in (("L", -1), ("R", 1)):
        sho = add(neck, mv(Rsp, [sx*d["sh_w"], 0, -d["sh_drop"]]))
        Rsh = mm(Rsp, mm(roty(-sx*math.radians(pv["sho"+side])), rotx(math.radians(pv["sh"+side]))))
        elb = add(sho, mv(Rsh, [0, 0, -d["ua"]]))
        Rel = mm(Rsh, rotx(math.radians(pv["el"+side])))
        arm_rotations.update({"shoulder_"+side:Rsh,"elbow_"+side:Rel,"hand_"+side:Rel})
        hand = add(elb, mv(Rel, [0, 0, -d["fa"]]))
        hip = add(pel, mv(Rb, [sx*d["hip_w"], 0, 0]))
        Rh = mm(Rb, rotx(math.radians(pv["hip"+side])))
        knee = add(hip, mv(Rh, [0, 0, -d["thigh"]]))
        Rk = mm(Rh, rotx(-math.radians(pv["kn"+side])))
        foot = add(knee, mv(Rk, [0, 0, -d["shin"]]))
        out.update({"shoulder_"+side: sho, "elbow_"+side: elb, "hand_"+side: hand, "knee_"+side: knee, "foot_"+side: foot})
    # v6: the box proxy's lower segment is ONE box folded by min(95, mean hip) -> its end ("sole") is where shoes go.
    # foot_* (true FK through the knee) and sole_* differ when the knees bend; props on feet use sole_* + R["lower"].
    Rlow = mm(Rb, rotx(math.radians(min(95.0, (pv["hipL"] + pv["hipR"])/2))))
    for side, sx in (("L", -1), ("R", 1)):
        out["sole_"+side] = add(pel, mv(Rlow, [sx*0.08*s, 0, -d["hip"]]))
    out["_R"] = dict(root=R0, body=Rb, pelvis=Rb, spine=Rsp, chest=Rsp, neck=Rnk, head=Rnk, eye=Rnk, head_top=Rnk, lower=Rlow,
                     sole_L=Rlow, sole_R=Rlow, foot_L=Rlow, foot_R=Rlow, knee_L=Rlow, knee_R=Rlow)
    out["_R"].update(arm_rotations)
    return out

# ---------------------------------------------------------------- piecewise tracks
class Track:
    """list of (t0, t1, fn(t)->value) segments; holds last value outside."""
    def __init__(self, init): self.segs = []; self.init = init
    def add(self, t0, t1, fn): self.segs.append((t0, t1, fn)); self.segs.sort(key=lambda s: s[0])
    def at(self, t):
        val = self.init
        for t0, t1, fn in self.segs:
            if t < t0: break
            val = fn(min(t, t1))
        return val
    def end_value(self): return self.at(1e9)

def lerp(a, b, u): return [a[i] + (b[i]-a[i])*u for i in range(len(a))]
def lerp_angle(a, b, u):
    d = (b - a + 180) % 360 - 180; return a + d*u
def polyline(path):
    segs = []; L = 0
    for i in range(len(path)-1):
        a, b = path[i], path[i+1]; l = math.dist(a, b); segs.append((L, l, a, b)); L += l
    return segs, L
def along(segs, L, s):
    s = max(0, min(L, s))
    for s0, l, a, b in segs:
        if s <= s0 + l or (s0, l, a, b) == segs[-1]:
            u = (s - s0)/l if l > 0 else 0; p = lerp(a, b, u)
            yaw = math.degrees(math.atan2(-(b[0]-a[0]), b[1]-a[1]))
            return p, yaw
    return list(segs[-1][3]), 0

# ---------------------------------------------------------------- v6 water (location element)
def mat_to_euler_xyz(R):
    """3x3 -> Blender XYZ euler (R = Rz*Ry*Rx)."""
    y = math.asin(max(-1.0, min(1.0, -R[2][0])))
    if abs(R[2][0]) < 0.9999: x = math.atan2(R[2][1], R[2][2]); z = math.atan2(R[1][0], R[0][0])
    else: x = math.atan2(-R[1][2], R[1][1]); z = 0.0
    return [x, y, z]
def euler_xyz_to_mat(e):
    return mm(rotz(e[2]), mm(roty(e[1]), rotx(e[0])))

class Water:
    """sets.locations.<L>.water — a water plane with gentle undulation (two travelling sines; NO ocean simulation) and an
    optional beach shore: a foam/wave front that runs up the sand and back (swash). Same formulas are compiled into the
    Blender geometry-nodes modifier, so render, camera and checks agree. Never a collision obstacle."""
    def __init__(self, spec):
        self.spec = spec; self.level = spec.get("level", 0.0)
        sw = spec.get("swell", {}); self.A = sw.get("amp", 0.06); lam = sw.get("wavelength", 9.0)
        d = math.radians(sw.get("dir_deg", 0.0)); self.d1 = (-math.sin(d), math.cos(d))
        d2 = d + math.radians(35); self.d2 = (-math.sin(d2), math.cos(d2))
        self.k1 = 2*math.pi/lam; self.k2 = 1.63*self.k1
        self.w1 = math.sqrt(G*self.k1); self.w2 = math.sqrt(G*self.k2)          # deep-water dispersion
        self.A2 = 0.45*self.A
        sh = spec.get("shore"); self.shore = sh
        if sh:
            self.axis = 0 if sh.get("axis", "y") == "x" else 1; self.line = sh.get("line", 0.0); self.land = 1 if sh.get("land", 1) >= 0 else -1
            self.beach_z = sh.get("beach_z", 0.0); self.rest = sh.get("rest", 0.3)
            idl = sh.get("idle", {}); self.idle_amp = idl.get("amp", 0.5); self.idle_T = idl.get("period", 7.5)
    def land_dist(self, p):            # metres landward of the shoreline (negative = in the sea)
        return (p[self.axis] - self.line)*self.land if self.shore else -1e9
    def damp(self, x, y):              # swell dies out over the last 8 m before the shore
        if not self.shore: return 1.0
        sd = -self.land_dist([x, y, 0]); return max(0.25, min(1.0, 0.25 + 0.75*sd/8.0))
    def h(self, x, y, t):
        a = self.k1*(self.d1[0]*x + self.d1[1]*y) - self.w1*t
        b = self.k2*(self.d2[0]*x + self.d2[1]*y) - self.w2*t + 1.3
        return self.level + self.damp(x, y)*(self.A*math.sin(a) + self.A2*math.sin(b))
    def bed_z(self, p):                # sloping wet-sand sea bed under the shallows (== the Blender seabed mesh)
        ld = self.land_dist(p)
        if not self.shore or ld >= 0: return self.beach_z
        dmax = self.spec.get("bed_depth", 1.6); run = self.spec.get("bed_run", 18.0); z0 = self.beach_z - 0.02
        return z0 + (self.level - dmax - z0)*min(1.0, -ld/run)
    def idle(self, t):                 # gentle background lapping of the wave front (never still: G13)
        u = (t/self.idle_T) % 1.0
        sh = ease(u/0.3, "surge") if u < 0.3 else 1 - ease((u-0.3)/0.7, "backwash")
        return self.rest + self.idle_amp*sh

# ---------------------------------------------------------------- scene evaluator
class Scene:
    life = True     # v5 life layer (idle + speaking micro-motion); talk = [(seq, actor, t0, t1)] set by the builder from timing
    talk = ()
    def __init__(self, sets, blocking, shot_starts=None):
        self.sets, self.blk = sets, blocking
        self.shot_starts = shot_starts or {}      # shot id -> (seq id, start seconds in seq)
        self.markers = {}                         # name -> seq time
        self.seqs = {}
        self.sfx = []                             # (seq, t, kind, intensity)
        self.speed_log = []                       # expected speeds for check
        self.events = []                          # every compiled event with its [t0,t1] (action-in-window check)
        self.reroutes = []                        # v4: collision-aware path planning log
        self.loc = {q["id"]: q.get("location") for q in blocking["sequences"]}
        self._obs = {}
        for q in blocking["sequences"]:
            self.seqs[q["id"]] = self._compile(q)

    # time resolution
    def T(self, q, t):
        if isinstance(t, (int, float)): return float(t)
        m = re.match(r"^\s*(@?[\w.]+)\s*([+-]\s*[\d.]+)?\s*$", t)
        base, off = m.group(1), float((m.group(2) or "0").replace(" ", ""))
        if base.startswith("@"):
            key = q["id"] + ":" + base[1:]
            if key not in self.markers: raise KeyError("marker not defined yet: " + base)
            return self.markers[key] + off
        if base in self.shot_starts: return self.shot_starts[base][1] + off
        raise KeyError("unknown time ref " + t)

    def water_spec(self, qid):
        L = self.sets["locations"].get(self.loc.get(qid) or "", {})
        return L.get("water")
    def water(self, qid):
        if not hasattr(self, "_W"): self._W = {}
        if qid not in self._W:
            sp = self.water_spec(qid); self._W[qid] = Water(sp) if sp else None
        return self._W[qid]

    def _compile(self, q):
        ents = {}
        qid = q["id"]
        self.seqs[qid] = ents          # v6: visible during compile (lazy closures / vehicle frames)
        def mark(name, t): self.markers[qid + ":" + name] = t
        # events may reference markers produced by other tracks (@keys.impact): process tracks
        # incrementally, deferring a track at the first unresolved reference, until no progress.
        todo = []
        def new_ent(kind, name):
            vfx = kind == "prop" and self.sets.get("props", {}).get(name, {}).get("vfx", False)
            return dict(kind=kind, pos=Track([0,0,0]), yaw=Track(0.0), pose=Track(pose_vals("stand")), gait=Track(None),
                        attach=Track(None), rot=Track([0,0,0]), ang=Track(0.0), pitch=Track(0.0),
                        scale=Track(0.0 if vfx else 1.0), swashes=[], crests=[])
        if self.water_spec(qid) is not None: ents["~water"] = new_ent("water", "~water")      # v6: water lives with the location
        for tr in q["tracks"]:
            name = tr.get("actor") or tr.get("prop") or tr.get("door") or tr.get("vehicle") or ("~water" if "water" in tr else None)
            kind = "actor" if "actor" in tr else "prop" if "prop" in tr else "door" if "door" in tr else "vehicle" if "vehicle" in tr else "water"
            if kind == "water" and "~water" not in ents: raise KeyError(f"{qid}: water track but location {self.loc.get(qid)} has no 'water'")
            e = ents.setdefault(name, new_ent(kind, name))
            if kind == "actor": e["H"] = self.sets["actors"][name]["height"]
            todo.append([name, kind, e, list(tr["events"])])
        while todo:
            progress = False
            for item in list(todo):
                name, kind, e, evs = item
                while evs:
                    try: t = self.T(q, evs[0].get("t", 0))
                    except KeyError: break
                    # A jump captures its launch point eagerly. Compile the support
                    # track first, unlike ride's lazy world-space evaluation.
                    support = e["attach"].at(t) if evs[0].get("op") == "jump" and kind == "actor" else None
                    if support and support[0] == "veh" and any(i is not item and i[0] == support[1] and i[3] for i in todo):
                        break
                    ev = evs.pop(0); progress = True
                    before = {k: len(e[k].segs) for k in ("pos","yaw","pose","ang","rot")}
                    # v6: a user mark "beached" on entity boat is also reachable as "@boat.beached"
                    emark = lambda n, tt, nm=name: (mark(n, tt), None if "." in n else mark(nm + "." + n, tt))
                    self._followup = None; self._next_ev = evs[0] if evs else None
                    self._event(q, qid, ents, name, kind, e, ev, t, emark)
                    if self._followup: evs.insert(0, self._followup); self._followup = None
                    ends = [sg[1] for k in before for sg in e[k].segs[before[k]:] if sg[1] < 1e8]
                    # rolling vehicles add +30 s segments; use the profile end instead
                    tend = getattr(self, "_end", None) or max([x for x in ends if x - t < 25] or [t]); self._end = None
                    t0w = getattr(self, "_t0o", None); self._t0o = None          # v6: swash/crest windows start before their anchor time
                    self.events.append(dict(seq=qid, ent=name, op=ev["op"], verb=ev.get("verb"), t0=t if t0w is None else t0w, t1=tend, tref=ev.get("t", 0), show_in=ev.get("show_in"), cut_on_action=ev.get("cut_on_action", False)))
                if not evs: todo.remove(item)
            if not progress:
                raise KeyError("unresolvable time refs in " + qid + ": " + str([(i[0], i[3][0].get("t")) for i in todo]))
        return ents

    def _event(self, q, qid, ents, name, kind, e, ev, t, mark):
                op = ev["op"]
                cur_pos = e["pos"].at(t); cur_yaw = e["yaw"].at(t)
                if op == "place":
                    if "pos" in ev:
                        p = list(ev["pos"]) + [0]*(3-len(ev["pos"]))
                        if kind == "actor": p[2] = self._gz(qid, p, p[2])
                        e["pos"].add(t, t, lambda _t, p=p: p)
                    if "yaw" in ev: e["yaw"].add(t, t, lambda _t, y=ev["yaw"]: y)
                    if "pose" in ev: pv = pose_vals(ev["pose"]); e["pose"].add(t, t, lambda _t, pv=pv: pv)
                    if "rot" in ev: e["rot"].add(t, t, lambda _t, r=ev["rot"]: r)
                    if "angle" in ev: e["ang"].add(t, t, lambda _t, a=ev["angle"]: a)
                    e["attach"].add(t, t, lambda _t: None)
                elif op == "pose":
                    a = e["pose"].at(t); b = pose_vals(ev["pose"])
                    dur = ev.get("dur") or VERBS.get(ev.get("verb", ""), {}).get("dur", 0.5)
                    ek = ev.get("ease", "inout")
                    e["pose"].add(t, t+dur, lambda _t, a=a, b=b, t0=t, dur=dur, ek=ek: {j: a[j]+(b[j]-a[j])*ease((_t-t0)/dur, ek) for j in JOINTS})
                    if "mark" in ev: mark(ev["mark"], t+dur)
                elif op == "osc":      # oscillate a joint (knocking, shaking shoulders): joint, amp, freq, dur
                    base = e["pose"].at(t); j = ev["joint"]; amp, fr, dur = ev["amp"], ev["freq"], ev["dur"]
                    e["pose"].add(t, t+dur, lambda _t, base=base, j=j, amp=amp, fr=fr, t0=t: {**base, j: base[j] + amp*math.sin(2*math.pi*fr*(_t-t0))})
                    if ev.get("sfx"):
                        n = int(dur*fr)
                        for k in range(n): self.sfx.append((qid, t + (k+0.25)/fr, ev["sfx"], ev.get("intensity", 2)))
                elif op == "turn":
                    y0 = cur_yaw; y1 = ev["yaw"]; dur = ev.get("dur", VERBS["turn_body"]["dur"])
                    e["yaw"].add(t, t+dur, lambda _t, y0=y0, y1=y1, t0=t, dur=dur: lerp_angle(y0, y1, ease((_t-t0)/dur)))
                elif op == "move":    # actor locomotion along waypoints with verb gait
                    path = [cur_pos[:2]] + [list(p[:2]) for p in (ev["path"] if "path" in ev else [ev["to"]])]
                    if not ev.get("no_plan"):
                        H_ = e.get("H", 1.75)
                        path = collide.plan(self.obstacles(qid), path, 0.22*H_/1.75, z1=H_, cell=0.15, log=self.reroutes, tag=f"{qid} {name}.move@{t:.2f}")
                        path = collide.round_corners(self.obstacles(qid), path, 0.22*H_/1.75, (), H_, rad=0.35, n=4)
                    segs, L = polyline(path)
                    v, a = gait_speed(ev.get("verb", "walk"), e.get("H", 1.75))
                    v = ev.get("speed", v)
                    pr = Profile(L, v, ev.get("acceleration", a), ev.get("deceleration", ev.get("acceleration", a)))
                    z = cur_pos[2]
                    gz0 = self.water(qid).beach_z if (self.water(qid) and self.water(qid).shore and abs(z - self.water(qid).bed_z(cur_pos)) < 1e-6) else z
                    e["pos"].add(t, t+pr.T, lambda _t, segs=segs, L=L, pr=pr, t0=t, z=gz0: (lambda xy: xy + [self._gz(qid, xy, z)])(along(segs, L, pr.s(_t-t0))[0]))
                    face = ev.get("face", True)
                    if face:
                        y_end = ev.get("yaw_end")
                        e["yaw"].add(t, t+pr.T, lambda _t, segs=segs, L=L, pr=pr, t0=t, y0=cur_yaw, ye=y_end:
                                     (lerp_angle(y0, along(segs, L, pr.s(_t-t0))[1], min(1, (_t-t0)/0.35)) if (ye is None or (_t-t0) < pr.T-0.4)
                                      else lerp_angle(along(segs, L, L)[1], ye, min(1, (_t-t0-(pr.T-0.4))/0.4))))
                    gk = "run" if v > 2.4 else "walk"
                    e["gait"].add(t, t+pr.T, lambda _t, pr=pr, t0=t, gk=gk, T=pr.T: (gk, pr.s(_t-t0), pr.v(_t-t0)) if _t-t0 < T-1e-3 else None)
                    self.speed_log.append(dict(seq=qid, ent=name, verb=ev.get("verb","walk"), t0=t, t1=t+pr.T, expected=v, kind="peak"))
                    if "mark" in ev: mark(ev["mark"], t+pr.T)
                elif op == "jump":    # v4 box proxy: ballistic root (gravity), crouch before / after via lower-body fold
                    pre = ev.get("crouch", 0.25)
                    p0 = self.where(qid,ents,name,t+pre) if kind=='actor' and e['attach'].at(t) else list(cur_pos); p1 = list(ev["to"]) + [0]*(3-len(ev["to"])); hpk = ev.get("apex", 0.5)
                    # apex height above the higher end point; flight time from g
                    zt = max(p0[2], p1[2]) + hpk; t_up = math.sqrt(2*(zt-p0[2])/G); t_dn = math.sqrt(2*(zt-p1[2])/G); T = t_up + t_dn
                    vz = G*t_up
                    pc = pose_vals("crouch"); pst = e["pose"].at(t)
                    e["pose"].add(t, t+pre, lambda _t, a=pst, b=pc, t0=t, d=pre: {j: a[j]+(b[j]-a[j])*ease((_t-t0)/d) for j in JOINTS})
                    t1 = t + pre
                    if kind=='actor' and e['attach'].at(t):e['attach'].add(t1,t1,lambda _t:None)
                    e["pose"].add(t1, t1+0.12, lambda _t, a=pc, b=pst, t0=t1: {j: a[j]+(b[j]-a[j])*ease((_t-t0)/0.12) for j in JOINTS})
                    e["pos"].add(t1, t1+T, lambda _t, p0=p0, p1=p1, t0=t1, T=T, vz=vz: [p0[0]+(p1[0]-p0[0])*(_t-t0)/T, p0[1]+(p1[1]-p0[1])*(_t-t0)/T, p0[2] + vz*(_t-t0) - 0.5*G*(_t-t0)**2])
                    land = ev.get("land_pose", "crouch"); pl = pose_vals(land)
                    e["pose"].add(t1+T, t1+T+0.18, lambda _t, a=pst, b=pl, t0=t1+T: {j: a[j]+(b[j]-a[j])*ease((_t-t0)/0.18) for j in JOINTS})
                    e["pose"].add(t1+T+0.18, t1+T+0.6, lambda _t, a=pl, b=pst, t0=t1+T+0.18: {j: a[j]+(b[j]-a[j])*ease((_t-t0)/0.42) for j in JOINTS})
                    yaw_j = math.degrees(math.atan2(-(p1[0]-p0[0]), p1[1]-p0[1])); e["yaw"].add(t, t+0.2, lambda _t, y0=cur_yaw, y1=yaw_j, t0=t: lerp_angle(y0, y1, ease((_t-t0)/0.2)))
                    if "mark" in ev: mark(ev["mark"], t1+T)
                    mark(name + ".land", t1+T); self.sfx.append((qid, t1+T, ev.get("sfx", "impact_small"), ev.get("intensity", 3)))
                    self.speed_log.append(dict(seq=qid, ent=name, verb="jump", t0=t1, t1=t1+T, expected=math.hypot(math.dist(p0[:2], p1[:2])/T, vz), kind="release",
                                               apex=zt, flight=T, g_check=round(2*(zt-p0[2])/t_up**2, 2)))
                    self._end = t1 + T + 0.6
                elif op == 'path3d':
                    path=spatial_paths.Path3D(ev)
                    if math.dist(path.position(0),cur_pos)>.005:raise ValueError('path3d starts away from prior root; explicit teleport is not supported')
                    if kind=='actor':e['attach'].add(t,t,lambda _t:None)
                    e['pos'].add(t,t+path.duration,lambda _t,p=path,t0=t:p.position(_t-t0))
                    if ev.get('face',True):e['yaw'].add(t,t+path.duration,lambda _t,p=path,t0=t,y=cur_yaw:p.heading(_t-t0,y))
                    if kind=='vehicle':e['pitch'].add(t,t+path.duration,lambda _t,p=path,t0=t:p.pitch(_t-t0))
                    self._end=t+path.duration
                elif op == "ride":    # actor sits on a vehicle: offset in vehicle local frame (v6: or a seat index of a boat)
                    veh = ev["vehicle"]; pv = pose_vals(ev.get("pose", "sit_boat" if self.sets["vehicles"][veh].get("type") == "boat" else "ride"))
                    off = self._seat_off(veh, ev["seat"]) if "seat" in ev else ev.get("offset", [0,0,0])
                    yo = ev.get("yaw_off", 0)
                    e["attach"].add(t, t, lambda _t, veh=veh, off=off, yo=yo: ("veh", veh, off, yo))
                    e["pose"].add(t, t, lambda _t, pv=pv: pv)
                elif op == "attach":  # prop in actor hand / on a body part (v6: orient=true follows the part's rotation) / on a vehicle
                    if "vehicle" in ev:
                        e["attach"].add(t, t, lambda _t, v_=ev["vehicle"], off=ev.get("offset",[0,0,0]), r=ev.get("rot",[0,0,0]): ("veh", v_, off, 0, r))
                    else:
                        e["attach"].add(t, t, lambda _t, a=ev["actor"], h=ev.get("part", "hand_R"), off=ev.get("offset",[0,0,0]), o=ev.get("orient", False), r=ev.get("rot",[0,0,0]): ("actor", a, h, off, o, r))
                elif op in ("throw", "drop"):
                    vb = verb(ev.get("verb", "toss"))
                    p0 = self.where(qid, ents, name, t)
                    p1 = list(ev["to"])
                    T, vel = ballistic(p0, p1, ev.get("speed", vb["v"]), vb.get("arc", 30), strict=self.blk.get("physics_policy", {}).get("mode")=="realistic")
                    e["attach"].add(t, t, lambda _t: None)
                    e["pos"].add(t, t+T, lambda _t, p0=p0, vel=vel, t0=t: list(ballistic_pos(p0, vel, _t-t0)))
                    spin = ev.get("spin", 720)
                    r0 = e["rot"].at(t)
                    e["rot"].add(t, t+T, lambda _t, t0=t, sp=spin, r0=r0: [r0[0]+math.radians(sp)*(_t-t0), r0[1], r0[2]])
                    tend = t+T
                    self.speed_log.append(dict(seq=qid, ent=name, verb=ev.get("verb"), t0=t, t1=t+T, expected=math.sqrt(vel[0]**2+vel[1]**2+vel[2]**2), kind="release", nominal=ev.get("speed", vb["v"])))
                    if ev.get("bounce", 0) > 0:   # one hop + slide with restitution
                        hop = ev["bounce"]; th = 2*math.sqrt(2*hop/G); dirv = [vel[0]*0.25, vel[1]*0.25]
                        e["pos"].add(tend, tend+th, lambda _t, p1=p1, t0=tend, th=th, dv=dirv, hop=hop:
                                     [p1[0]+dv[0]*(_t-t0), p1[1]+dv[1]*(_t-t0), p1[2] + max(0, (_t-t0)*(th-(_t-t0))*G/2)])
                        pend = [p1[0]+dirv[0]*th, p1[1]+dirv[1]*th, p1[2]]
                        e["pos"].add(tend+th, tend+th+0.25, lambda _t, pe=pend, t0=tend+th, dv=dirv: [pe[0]+dv[0]*0.5*(1-(1-(_t-t0)/0.25)**2)*0.25, pe[1]+dv[1]*0.5*(1-(1-(_t-t0)/0.25)**2)*0.25, pe[2]])
                    rest = ev.get("rest_rot")
                    if rest is not None: e["rot"].add(tend, tend+0.2, lambda _t, r=rest: r)
                    mark(name + ".impact", tend)
                    self.sfx.append((qid, tend, ev.get("sfx", "impact_small"), ev.get("intensity", 3)))
                elif op == "topple":   # object tips over (bowl hit by keys)
                    r0 = e["rot"].at(t); r1 = ev.get("rot", [90, 0, 0]); dur = ev.get("dur", 0.35)
                    p0 = cur_pos; p1 = ev.get("to", p0)
                    e["rot"].add(t, t+dur, lambda _t, r0=r0, r1=r1, t0=t, dur=dur: lerp(r0, [math.radians(x) for x in r1], ease((_t-t0)/dur, "in")))
                    e["pos"].add(t, t+dur, lambda _t, p0=p0, p1=p1, t0=t, dur=dur: lerp(p0, p1, ease((_t-t0)/dur, "out")))
                    self.sfx.append((qid, t+dur, ev.get("sfx", "clatter"), ev.get("intensity", 3)))
                elif op == "fall":     # free fall to floor_z with tilt, one small bounce
                    p0 = self.where(qid, ents, name, t); fz = ev.get("floor_z", 0.0)
                    e["attach"].add(t, t, lambda _t: None)          # v4: a falling prop leaves the hand/head it was attached to
                    h = p0[2]-fz; T = fall_time(h); drift = ev.get("drift", [0, 0])
                    r0 = e["rot"].at(t); r1 = [math.radians(x) for x in ev.get("rot", [90, 0, 0])]
                    e["pos"].add(t, t+T, lambda _t, p0=p0, t0=t, dr=drift, T=T: [p0[0]+dr[0]*(_t-t0)/T, p0[1]+dr[1]*(_t-t0)/T, p0[2]-0.5*G*(_t-t0)**2])
                    e["rot"].add(t, t+T, lambda _t, r0=r0, r1=r1, t0=t, T=T: lerp(r0, r1, ((_t-t0)/T)**2))
                    pf = [p0[0]+drift[0], p0[1]+drift[1], fz]
                    e["pos"].add(t+T, t+T+0.2, lambda _t, pf=pf, t0=t+T: [pf[0], pf[1], pf[2] + max(0, 0.04*math.sin(math.pi*(_t-t0)/0.2))])
                    mark(name + ".impact", t+T); self.sfx.append((qid, t+T, ev.get("sfx", "glass_crack"), 4))
                    self.speed_log.append(dict(seq=qid, ent=name, verb="fall", t0=t, t1=t+T, expected=G*T, kind="impact"))
                elif op == "shake":    # decaying rotational oscillation (follow-through of an impact)
                    r0 = e["rot"].at(t); amp, fr, dur = math.radians(ev.get("amp", 4)), ev.get("freq", 6), ev.get("dur", 0.8)
                    ax = ev.get("axis", 1)
                    def f(_t, r0=r0, amp=amp, fr=fr, t0=t, dur=dur, ax=ax):
                        r = list(r0); r[ax] += amp*math.exp(-4*(_t-t0)/dur)*math.sin(2*math.pi*fr*(_t-t0)); return r
                    e["rot"].add(t, t+dur, f)
                    if ev.get("settle") is not None:
                        rs = [math.radians(x) for x in ev["settle"]]; e["rot"].add(t+dur, t+dur, lambda _t, rs=rs: rs)
                elif op == "door":
                    a0 = e["ang"].at(t); a1 = ev["to"]; vb = verb(ev.get("verb", "door_open"))
                    dur = ev.get("dur") or door_duration(a1-a0, ev.get("verb", "door_open"), ev.get("intensity"))
                    e["ang"].add(t, t+dur, lambda _t, a0=a0, a1=a1, t0=t, dur=dur, ek=vb["ease"]: a0 + (a1-a0)*ease((_t-t0)/dur, ek))
                    if vb.get("rebound"):
                        rb = vb["rebound"]*(1 if a1 >= a0 else -1)*-1
                        e["ang"].add(t+dur, t+dur+0.45, lambda _t, a1=a1, rb=rb, t0=t+dur: a1 + rb*math.exp(-6*(_t-t0))*abs(math.sin(math.pi*(_t-t0)/0.15)))
                    mark(name + ".end", t+dur)
                    if "mark" in ev: mark(ev["mark"], t+dur)
                    self.speed_log.append(dict(seq=qid, ent=name, verb=ev.get("verb"), t0=t, t1=t+dur, expected=abs(a1-a0)/dur, kind="door_mean_deg_s"))
                    # v6.1 life layer: a hand still on the door between two pushes in the same direction keeps it
                    # creeping (no dead hold -> no near-duplicate frames in a "door slowly opens" shot)
                    nx = getattr(self, "_next_ev", None)
                    if nx and nx.get("op") == "door" and not vb.get("rebound"):
                        try: tn = self.T(q, nx.get("t", 0))
                        except Exception: tn = None
                        sg_ = 1 if a1 >= a0 else -1
                        if tn is not None and 0.2 < tn - (t+dur) <= 2.5 and (nx["to"] - a1)*sg_ > 0:
                            amt = sg_*min(abs(nx["to"] - a1)*0.25, max(2.0, 4.0*(tn - t - dur)))
                            e["ang"].add(t+dur, tn, lambda _t, a1=a1, amt=amt, t0=t+dur, T_=tn-t-dur: a1 + amt*(_t-t0)/T_)
                    if ev.get("sfx", "door_creak" if vb["omega"] < 60 else None):
                        self.sfx.append((qid, t + (dur if vb.get("rebound") else 0), ev.get("sfx", "door_creak"), ev.get("intensity", 2)))
                    if vb.get("rebound") and not ev.get("sfx"): self.sfx.append((qid, t+dur, "door_slam", 5))
                elif op == "drive":
                    path = [cur_pos[:2]] + [list(p[:2]) for p in ev["path"]]
                    if not ev.get("no_plan"):
                        vs = self.sets["vehicles"][name]["size"]
                        path = collide.plan(self.obstacles(qid), path, vs[1]/2 + 0.15, z1=vs[2], cell=0.3, log=self.reroutes, tag=f"{qid} {name}.drive@{t:.2f}")
                    # v4: vehicles cannot turn on a point -> every corner becomes an arc of the vehicle's minimum radius
                    vs = self.sets["vehicles"][name]["size"]
                    # turning radius from physics: r = v^2 / a_lat (scooter/car ~4 m/s^2, bus ~2 m/s^2 lateral)
                    vb_ = verb(ev.get("verb", "bus_cruise")); vt = max(ev.get("v", vb_["v"]), ev.get("v0", 0), ev.get("v_end", 0))
                    alat = self.sets["vehicles"][name].get("a_lat", 2.0 if self.sets["vehicles"][name].get("type") == "bus" else 4.0)
                    rneed = max(vs[0]*0.9, vt*vt/alat)
                    # v4: junction between chained drive events: remember it, vehicle_state blends position/heading across it
                    hin = e.get("_drive_dir")
                    if hin and ev.get("v0", 0) > 0.5 and len(path) >= 2:
                        d1 = [path[1][0]-path[0][0], path[1][1]-path[0][1]]; l1 = math.hypot(*d1)
                        cth = (hin[0]*d1[0] + hin[1]*d1[1])/max(l1, 1e-6)
                        if l1 > 1e-3 and cth < math.cos(math.radians(8)):
                            th = math.degrees(math.acos(max(-1, min(1, cth))))
                            # blend width so the heading change stays under ~250 deg/s^2 (sigma = sqrt(theta/250))
                            e.setdefault("_junc", []).append((t, max(0.25, min(1.2, 2*math.sqrt(th/250)))))
                    path = collide.round_corners(self.obstacles(qid) if not ev.get("no_plan") else [], path, vs[1]/2, (), vs[2],
                                                 rad=ev.get("turn_radius", rneed), n=10)
                    _dl = [path[-1][0]-path[-2][0], path[-1][1]-path[-2][1]]; _ll = math.hypot(*_dl)
                    if _ll > 1e-6: e["_drive_dir"] = [_dl[0]/_ll, _dl[1]/_ll]
                    segs, L = polyline(path)
                    vb = verb(ev.get("verb", "bus_cruise"))
                    v = ev.get("v", vb["v"]); a = ev.get("a", vb["a"]); dcl = ev.get("decel", vb["decel"])
                    v0 = ev.get("v0", 0.0); v_end = ev.get("v_end", 0.0)
                    pr = Profile(L, v, a, dcl, v0, v_end)
                    z = cur_pos[2]
                    # v4 physics: lateral acceleration along the ACTUAL driven (rounded) path at the ACTUAL speed
                    alat_max = self.sets["vehicles"][name].get("a_lat_max", 3.0 if self.sets["vehicles"][name].get("type") in ("bus", "tricycle") else 6.0)
                    worst = (0, None); tt = 0.0
                    while tt < pr.T:
                        sc = pr.s(tt); vv = pr.v(tt)
                        if 0.75 < sc < L-0.75 and vv > 1.0:
                            h1 = along(segs, L, sc-0.75)[1]; h2 = along(segs, L, sc+0.75)[1]
                            kap = math.radians(abs((h2-h1+180) % 360 - 180))/1.5; al = vv*vv*kap
                            if al > worst[0]: worst = (al, (round(vv, 1), [round(x, 1) for x in along(segs, L, sc)[0]], round(1/max(kap, 1e-6), 1)))
                        tt += 0.05
                    if worst[0] > alat_max:
                        vv, at, rr = worst[1]
                        self.reroutes.append(f"{qid} {name}.drive@{t:.2f}: A 级 转弯过急 @ {at}：{vv} m/s 过半径 {rr} m 的弯，侧向加速度 {worst[0]:.1f} m/s² > {alat_max}（须减速到 ≤ {math.sqrt(alat_max*rr):.1f} m/s 或放宽弯道）")
                    e["pos"].add(t, t+pr.T + (30 if v_end > 0 else 0), lambda _t, segs=segs, L=L, pr=pr, t0=t, z=z:
                                 (along(segs, L, pr.s(_t-t0))[0] if pr.s(_t-t0) <= L else
                                  lerp(segs[-1][2], segs[-1][3], 1 + (pr.s(_t-t0)-L)/max(segs[-1][1], 1e-6))) + [z])
                    # v4: heading = chord direction over +/-1 m of path (continuous yaw rate through arcs, no per-vertex steps)
                    # v6: starting from rest the vehicle swings from its parked heading onto the path over the first
                    # ~2 m (T10 r1: a boat parked at -90 snapped to the -98 path heading in one frame -> 4800 deg/s^2 pan)
                    y_park = e["yaw"].at(t) if v0 < 0.5 else None; tb = 1.0
                    while tb < pr.T and pr.s(tb) < 2.0: tb += 0.05
                    def _yaw(_t, segs=segs, L=L, pr=pr, t0=t, yp=y_park, tb=tb):
                        sc = pr.s(_t-t0); a_ = along(segs, L, max(0, min(L, sc-1.0)))[0]; b_ = along(segs, L, max(0, min(L, sc+1.0)))[0]
                        if math.dist(a_, b_) < 0.2: yy = along(segs, L, min(L, sc+0.5))[1]
                        else: yy = math.degrees(math.atan2(-(b_[0]-a_[0]), b_[1]-a_[1]))
                        if yp is not None and _t - t0 < tb: return lerp_angle(yp, yy, ease((_t-t0)/tb))
                        return yy
                    e["yaw"].add(t, t+pr.T + (30 if v_end > 0 else 0), _yaw)
                    # body pitch from acceleration (nose dives on braking)
                    # v6: suspension lag -> the dive/squat follows a 0.4 s running mean of the acceleration (a trapezoid
                    # profile's accel is a step; with v6 rigid mounts inheriting body pitch that step was a 2000 deg/s^2
                    # camera jolt in 末班车 SH25)
                    def _pit(_t, pr=pr, t0=t):
                        vv_ = lambda u: pr.v0 if u < 0.002 else (pr.v_end if u > pr.T else pr.v(u))
                        u_ = _t - t0; acc_ = sum((vv_(u_ - 0.4*k/8 + 0.05) - vv_(u_ - 0.4*k/8 - 0.05))/0.1 for k in range(9))/9
                        return -0.6*max(-6, min(6, acc_))
                    e["pitch"].add(t, t+pr.T+1.0, _pit)
                    self.speed_log.append(dict(seq=qid, ent=name, verb=ev.get("verb"), t0=t, t1=t+pr.T, expected=pr.vp, kind="peak"))
                    if "mark" in ev: mark(ev["mark"], t+pr.T)
                    if ev.get("sfx"): self.sfx.append((qid, t, ev["sfx"], 3))
                    self._end = t + pr.T
                elif op in ("get_up", "lie_down"):
                    # v6: ground transitions through ground-safe waypoints (box legs never sink into the floor):
                    #   lying -> sit_ground : torso pivots up at the pelvis while the legs stay on the ground (lie_to_sit)
                    #   sit_ground -> stand : feet are drawn in under the body while the pelvis rises exactly as fast as the
                    #                         rigid leg box needs (pelvis = leg length x cos(hip)) -> tip stays on the floor
                    k = ev.get("speed", 1.0)          # 0.6 = startled / fast, 1.4 = slow, tired
                    if isinstance(k, str): k = {"fast": 0.6, "startled": 0.6, "normal": 1.0, "slow": 1.4}[k]
                    d1 = ev.get("dur_sit", VERBS["lie_to_sit"]["dur"]*k); d2 = ev.get("dur_stand", VERBS["sit_ground_to_stand"]["dur"]*k)
                    cur = e["pose"].at(t); H_ = e.get("H", 1.75); sc = H_/1.75
                    sitg = pose_vals(ev.get("via_pose", "sit_ground")); stand = pose_vals(ev.get("pose", "stand"))
                    lying = abs(cur.get("tilt", 0)) > 30 or abs(cur.get("roll", 0)) > 30
                    def sit_to_stand(u, a, b):        # a = sit_ground values, b = stand values, u in [0,1] (0 = sitting)
                        w = ease(u, "inout"); hip = a["hipL"]*(1-w) + b["hipL"]*w
                        pel = max(0.95*math.cos(math.radians(hip)) + 0.02, 0.12*(1-w) + 0.95*w)   # metres (scaled rig)
                        out = {j: a[j]+(b[j]-a[j])*w for j in JOINTS}
                        out["hipL"] = out["hipR"] = hip; out["z"] = (pel - 0.95)
                        out["spine"] += 30*math.sin(math.pi*u)                                      # lean forward to rise
                        return out
                    if op == "get_up":
                        t1 = t
                        if lying:
                            e["pose"].add(t, t+d1, lambda _t, a=cur, b=sitg, t0=t, d=d1: {j: a[j]+(b[j]-a[j])*ease((_t-t0)/d, "inout") for j in JOINTS})
                            t1 = t + d1; mark(name + ".sat_up", t1)
                        if ev.get("to", "stand") == "stand":
                            e["pose"].add(t1, t1+d2, lambda _t, a=sitg if lying else cur, b=stand, t0=t1, d=d2: sit_to_stand((_t-t0)/d, a, b))
                            t1 += d2; mark(name + ".up", t1)
                    else:
                        lie = pose_vals(ev.get("pose", "lie_back")); t1 = t
                        if cur["z"] > -0.6:
                            e["pose"].add(t, t+d2, lambda _t, a=sitg, b=cur, t0=t, d=d2: sit_to_stand(1 - (_t-t0)/d, a, b)); t1 = t + d2
                        e["pose"].add(t1, t1+d1, lambda _t, a=sitg, b=lie, t0=t1, d=d1: {j: a[j]+(b[j]-a[j])*ease((_t-t0)/d, "inout") for j in JOINTS})
                        t1 += d1; mark(name + ".down", t1)
                    if "mark" in ev: mark(ev["mark"], t1)
                    self._end = t1
                elif op == "board":
                    # v6: actor boards a vehicle (boat) with a real step / jump over the gunwale -> no teleport. The root
                    # follows an arc to the seat point IN the hull (evaluated live on the bobbing boat) and attaches on landing.
                    vn = ev["vehicle"]; V = self.sets["vehicles"][vn]; via = ev.get("via", "step")
                    off = self._seat_off(vn, ev.get("seat", 0)); yo = ev.get("yaw_off", 0)
                    T = ev.get("dur", VERBS["board_" + via]["dur"]); pre = 0.2 if via == "jump" else 0.0
                    p0 = list(cur_pos); y0 = cur_yaw; pst = e["pose"].at(t); tf = t + pre
                    if pre: e["pose"].add(t, tf, lambda _t, a=pst, b=pose_vals("crouch"), t0=t: {j: a[j]+(b[j]-a[j])*ease((_t-t0)/0.2) for j in JOINTS})
                    apex = ev.get("apex", 0.12 if via == "step" else 0.25)
                    e["pos"].add(tf, tf+T, lambda _t, vn=vn, off=off, p0=p0, t0=tf, T=T, apex=apex, ents=ents: self._hop(qid, ents, vn, p0, None, off, (_t-t0)/T, _t, apex, inward=True))
                    e["yaw"].add(tf, tf+T, lambda _t, y0=y0, vn=vn, yo=yo, t0=tf, T=T, ents=ents: lerp_angle(y0, self.vehicle_full(qid, vn, _t, ents)[1] + yo, ease(min(1, (_t-t0)/(0.7*T)))))
                    ps = pose_vals("step_high")
                    e["pose"].add(tf, tf+T, lambda _t, a=pst, b=ps, t0=tf, T=T: {j: a[j]+(b[j]-a[j])*math.sin(math.pi*min(1, (_t-t0)/T)) for j in JOINTS})
                    e["attach"].add(tf+T, tf+T, lambda _t, vn=vn, off=off, yo=yo: ("veh", vn, off, yo))
                    t2 = tf + T
                    sp = ev.get("pose", "sit_boat")
                    if sp:
                        ds = VERBS["sit_down"]["dur"]; pb = pose_vals(sp)
                        e["pose"].add(t2, t2+ds, lambda _t, a=pst, b=pb, t0=t2, d=ds: {j: a[j]+(b[j]-a[j])*ease((_t-t0)/d) for j in JOINTS}); t2 += ds
                    mark(name + ".boarded", tf+T); self.sfx.append((qid, tf+T, "wood_thunk", 3))
                    W_ = self.water(qid)
                    if W_ and W_.shore and W_.land_dist(p0) < 0.6: self.sfx.append((qid, tf, "splash_small", 2))
                    if "mark" in ev: mark(ev["mark"], t2)
                    self._end = t2
                elif op == "alight":
                    # v6: stand up in the hull (if seated), then step / jump over the gunwale to `to` (no teleport)
                    att = e["attach"].at(t)
                    if not (att and att[0] == "veh"): raise ValueError(f"{qid} {name}: alight but not on a vehicle at t={t:.2f}")
                    vn, off, yo = att[1], att[2], (att[3] if len(att) > 3 else 0)
                    via = ev.get("via", "step"); T = ev.get("dur", VERBS["alight_" + via]["dur"])
                    pc = e["pose"].at(t); ts = t; stand = pose_vals("stand")
                    if pc["z"] < -0.2:
                        e["pose"].add(t, t+0.8, lambda _t, a=pc, b=stand, t0=t: {j: a[j]+(b[j]-a[j])*ease((_t-t0)/0.8) for j in JOINTS}); ts = t + 0.8
                    pre = 0.18 if via == "jump" else 0.0
                    if pre: e["pose"].add(ts, ts+pre, lambda _t, a=stand, b=pose_vals("crouch"), t0=ts: {j: a[j]+(b[j]-a[j])*0.5*ease((_t-t0)/0.18) for j in JOINTS})
                    tf = ts + pre
                    gz_ = lambda p_, z_=None: self._gz(qid, p_, ev.get("z", self.water(qid).beach_z if self.water(qid) and self.water(qid).shore else 0.0) if z_ is None else z_)
                    # v6: you leave a hull over the gunwale beside your seat; a far `to` becomes land-beside-seat + walk
                    # (T10 r1: a 2.9 m 'jump' from the stern seat to a point abreast the bow = 9 m/s root step).
                    sp_ = self.veh_point(qid, ents, vn, off, tf); vy_ = math.radians(self.vehicle_full(qid, vn, tf, ents)[1])
                    fx, fy = -math.sin(vy_), math.cos(vy_); rx, ry = fy, -fx
                    tgt = list(ev.get("to", [sp_[0] + rx*2, sp_[1] + ry*2]))[:2]
                    lx = (tgt[0]-sp_[0])*rx + (tgt[1]-sp_[1])*ry; ly = (tgt[0]-sp_[0])*fx + (tgt[1]-sp_[1])*fy
                    side = 1 if lx >= 0 else -1; hw = self.sets.get("vehicles", {}).get(vn, {}).get("size", [4, 1.6])[1]/2
                    ll = max(-0.6, min(0.6, ly)); dl = side*(hw + 0.45)
                    if abs(lx) > abs(dl): dl = side*min(abs(lx), hw + 0.6)
                    Lp = [sp_[0] + rx*dl + fx*ll, sp_[1] + ry*dl + fy*ll]
                    to = Lp + [gz_(Lp)]
                    if "to" in ev and len(ev["to"]) == 3 and math.dist(Lp, tgt) < 0.05: to[2] = ev["to"][2]
                    if math.dist(Lp, tgt) > 0.35:
                        self._followup = {"t": None, "op": "move", "to": tgt, "verb": ev.get("then_verb", "walk"), "show_in": ev.get("show_in"), "_auto": "alight_walk"}
                    apex = ev.get("apex", 0.12 if via == "step" else 0.3)
                    e["attach"].add(tf, tf, lambda _t: None)
                    e["pos"].add(tf, tf+T, lambda _t, vn=vn, off=off, to=to, t0=tf, T=T, apex=apex, ents=ents: self._hop(qid, ents, vn, None, to, off, (_t-t0)/T, _t, apex, inward=False))
                    def _ya(_t, vn=vn, yo=yo, t0=tf, T=T, to=to, ents=ents, ye=ev.get("yaw_end")):
                        vy = self.vehicle_full(qid, vn, t0, ents)[1] + yo; sp_ = self.veh_point(qid, ents, vn, off, t0)
                        yt = ye if ye is not None else math.degrees(math.atan2(-(to[0]-sp_[0]), to[1]-sp_[1]))
                        return lerp_angle(vy, yt, ease(min(1, (_t-t0)/(0.6*T))))
                    e["yaw"].add(tf, tf+T, _ya)
                    ps = pose_vals("step_high"); land = pose_vals("crouch") if via == "jump" else stand
                    e["pose"].add(tf, tf+T, lambda _t, a=stand, b=ps, t0=tf, T=T: {j: a[j]+(b[j]-a[j])*math.sin(math.pi*min(1, (_t-t0)/T)) for j in JOINTS})
                    tl = tf + T
                    if via == "jump":
                        e["pose"].add(tl, tl+0.15, lambda _t, a=stand, b=land, t0=tl: {j: a[j]+(b[j]-a[j])*0.6*math.sin(math.pi*min(1, (_t-t0)/0.3)) for j in JOINTS})
                        e["pose"].add(tl+0.15, tl+0.5, lambda _t, a=stand, b=land, t0=tl+0.15: {j: a[j]+(b[j]-a[j])*0.6*(1-ease((_t-t0)/0.35)) for j in JOINTS})
                    W_ = self.water(qid); wet = bool(W_ and W_.shore and W_.land_dist(to) < W_.rest + 0.2)
                    self.sfx.append((qid, tl, "splash" if wet else ev.get("sfx", "step_sand" if W_ else "impact_small"), 3))
                    mark(name + ".alight", tl); mark(name + ".land", tl)
                    if "mark" in ev: mark(ev["mark"], tl)
                    self._end = tl + (0.5 if via == "jump" else 0.1)
                    if getattr(self, "_followup", None): self._followup["t"] = self._end + 0.1
                elif op == "swash":
                    # v6 wave front on the beach: arrives (front at max run-up) AT t. Fast surge -> decelerating run-up ->
                    # short stand -> slow-start backwash. reach_to = actor point(s) the water must touch (+over metres).
                    W_ = self.water(qid)
                    if not (W_ and W_.shore): raise ValueError(f"{qid}: swash needs water.shore in the location")
                    vb = VERBS[ev.get("verb", "swash")]; up, hold, down = ev.get("up", vb["up"]), ev.get("hold", vb["hold"]), ev.get("down", vb["down"])
                    cache = {}
                    def _R(cache=cache, ta=t, ev=ev, W_=W_):
                        if "R" not in cache:
                            rt = ev.get("reach_to")
                            if rt is None: cache["R"] = ev.get("reach", W_.rest + 3.0)
                            else:
                                refs = rt if isinstance(rt, list) and rt and isinstance(rt[0], str) else [rt]
                                cache["R"] = max(W_.land_dist(self.point(qid, r, ta)) for r in refs) + ev.get("over", 0.25)
                        return cache["R"]
                    e["swashes"].append(dict(t0=t-up, ta=t, th=t+hold, te=t+hold+down, R=_R, up=up, down=down))
                    mark(ev.get("mark", "swash"), t); mark("water.reach", t)
                    self.sfx.append((qid, t-up, "surf", ev.get("intensity", 3))); self.sfx.append((qid, t+hold, "wash", 2))
                    self._t0o = t - up; self._end = t + 0.35
                elif op == "crest":
                    # v6 travelling wave crest that meets `target` (e.g. "veh:boat.front") exactly at t. It is part of the
                    # water surface (boats ride it: bow lifts, then stern), drawn as a raised foam-topped ridge.
                    W_ = self.water(qid)
                    if not W_: raise ValueError(f"{qid}: crest needs water in the location")
                    v = ev.get("speed", VERBS["wave_crest"]["v"]); lead = ev.get("lead", 3.0)
                    cache = {}
                    def _geo(cache=cache, th=t, ev=ev):
                        if "g" not in cache:
                            tg = ev["target"]; self._nocrest = True
                            try:
                                P = self.point(qid, tg, th)          # target position on the swell alone (no self-reference)
                                yv = self._vehicle_base(qid, tg[4:].split(".")[0], th)[1] if isinstance(tg, str) and tg.startswith("veh:") else None
                            finally: self._nocrest = False
                            if yv is not None and ev.get("from_deg") is None:
                                y = math.radians(yv); dc = (math.sin(y), -math.cos(y))   # head-on
                            else:
                                y = math.radians(ev.get("from_deg", 0)); dc = (math.sin(y), -math.cos(y))
                            cache["g"] = (P, dc)
                        return cache["g"]
                    cr = dict(name=ev.get("name", "crest%d" % len(e["crests"])), th=t, t0=t-lead, t1=t+ev.get("after", 2.5), v=v,
                              H=ev.get("height", 0.45), W=ev.get("width", 6.0), sig=ev.get("sigma", 0.9), geo=_geo)
                    e["crests"].append(cr)
                    mark(ev.get("mark", cr["name"] + ".hit"), t); mark(cr["name"] + ".hit", t)
                    self.sfx.append((qid, t, "wave_hit", ev.get("intensity", 4)))
                    self._t0o = t - 0.25; self._end = t + 0.35
                elif op == "burst":
                    # v6 VFX burst (spray / splash): non-solid prop (sets.props.<p>.vfx = true). Appears at t at a point in a
                    # vehicle's frame (vehicle + offset, moves with the boat) or at `at`, flies ballistically, grows, vanishes.
                    dur = ev.get("dur", 0.9); vel = ev.get("vel", [0, 0, 3.0]); sc0, sc1 = ev.get("scale", [0.3, 1.3])
                    e["attach"].add(t, t, lambda _t: None)
                    if "vehicle" in ev:
                        vn = ev["vehicle"]; off = ev.get("offset", [0, 0, 0.5])
                        def _bp(_t, vn=vn, off=off, vel=vel, t0=t, ents=ents):
                            tt = _t - t0; lo = [off[0] + vel[0]*tt, off[1] + vel[1]*tt, max(off[2] - 0.3, off[2] + vel[2]*tt - 0.5*G*tt*tt)]
                            return self.veh_point(qid, ents, vn, lo, _t)
                        e["pos"].add(t, t+dur, _bp)
                    else:
                        p0 = self.point(qid, ev["at"], t) if "at" in ev else list(cur_pos)
                        e["pos"].add(t, t+dur, lambda _t, p0=p0, vel=vel, t0=t: [p0[0]+vel[0]*(_t-t0), p0[1]+vel[1]*(_t-t0), max(p0[2]-0.3, p0[2]+vel[2]*(_t-t0)-0.5*G*(_t-t0)**2)])
                    def _sc(_t, t0=t, d=dur, a=sc0, b=sc1):
                        u = (_t - t0)/d
                        if u >= 1: return 0.0
                        g = a + (b-a)*ease(min(1, u/0.35), "out")
                        return g*(1 - ease(max(0, (u-0.65)/0.35), "in"))
                    e["scale"].add(t, t+dur, _sc)
                    mark(name + ".burst", t); mark(name + ".end", t+dur)
                    if ev.get("sfx", "splash"): self.sfx.append((qid, t, ev.get("sfx", "splash"), ev.get("intensity", 4)))
                    self._end = t + min(dur, 0.5)
                elif op == "sfx":
                    self.sfx.append((qid, t, ev["name"], ev.get("intensity", 3)))
                elif op == "mark":
                    mark(ev["name"], t)
                else:
                    raise ValueError("unknown op " + op)

    # ---------------------------------------------------------------- queries
    def obstacles(self, qid):
        if qid not in self._obs: self._obs[qid] = collide.solid_prims(self.sets, self.loc.get(qid))
        return self._obs[qid]

    def where(self, qid, ents, name, t):
        e = ents[name]; att = e["attach"].at(t)
        if att is None: return list(e["pos"].at(t))
        if att[0] == "actor":
            st = self.actor_state(qid, att[1], t, ents)
            if len(att) > 4 and att[4]:          # v6 orient: offset is in the body part's own frame (shoe on a lying foot)
                R = st["pts"]["_R"].get(att[2], st["pts"]["_R"]["body"]); return add(st["pts"][att[2]], mv(R, att[3]))
            return add(st["pts"][att[2]], att[3])
        if att[0] == "veh":
            return self.veh_point(qid, ents, att[1], att[2], t)
        return list(e["pos"].at(t))

    def prop_rot(self, qid, ents, name, t):
        """v6: euler XYZ (radians) of a prop: own rot track, or the body part / vehicle frame it is attached to."""
        e = ents[name]; att = e["attach"].at(t)
        if att and att[0] == "actor" and len(att) > 4 and att[4]:
            st = self.actor_state(qid, att[1], t, ents); R = st["pts"]["_R"].get(att[2], st["pts"]["_R"]["body"])
            return mat_to_euler_xyz(mm(R, euler_xyz_to_mat([math.radians(x) for x in att[5]])))
        if att and att[0] == "veh":
            R = self.veh_R(qid, ents, att[1], t); r = att[4] if len(att) > 4 else [0, 0, 0]
            return mat_to_euler_xyz(mm(R, euler_xyz_to_mat([math.radians(x) for x in r])))
        return e["rot"].at(t)
    def prop_scale(self, qid, ents, name, t):
        return ents[name]["scale"].at(t) if name in ents else 1.0

    # ---- v6 water queries
    def crest_state(self, qid, cr, t):
        P, dc = cr["geo"](); tt = t - cr["th"]
        cx, cy = P[0] + dc[0]*cr["v"]*tt, P[1] + dc[1]*cr["v"]*tt
        if t < cr["t0"] or t > cr["t1"]: env = 0.0
        else:
            env = ease(min(1.0, (t - cr["t0"])/0.8), "inout") * (1 - ease(max(0.0, min(1.0, (t - cr["th"] - 0.5)/max(0.3, cr["t1"] - cr["th"] - 0.5))), "inout"))
        return (cx, cy), dc, cr["H"]*env
    def water_h(self, qid, x, y, t, ents=None):
        W = self.water(qid)
        if W is None: return None
        h = W.h(x, y, t); ents = ents or self.seqs.get(qid, {})
        for cr in (() if getattr(self, "_nocrest", False) else ents.get("~water", {}).get("crests", ())):
            if cr["t0"] <= t <= cr["t1"]:
                (cx, cy), dc, H = self.crest_state(qid, cr, t)
                if H <= 1e-4: continue
                al = (x-cx)*dc[0] + (y-cy)*dc[1]; ac = abs(-(x-cx)*dc[1] + (y-cy)*dc[0])
                tp = 1.0 if ac < cr["W"]/2 else max(0.0, math.cos(min(math.pi/2, (ac - cr["W"]/2)/2.0*math.pi/2)))**2
                h += H*math.exp(-0.5*(al/cr["sig"])**2)*tp
        return h
    def water_run(self, qid, t, ents=None):
        """landward distance (m) of the foam / wave front from the shoreline at seq time t."""
        W = self.water(qid)
        if not (W and W.shore): return None
        ents = ents or self.seqs.get(qid, {}); r = W.idle(t)
        for sw in ents.get("~water", {}).get("swashes", ()):
            if sw["t0"] <= t <= sw["te"]:
                b = W.idle(t); R = max(sw["R"](), b)
                if t <= sw["ta"]: v = b + (R - b)*ease((t - sw["t0"])/sw["up"], "surge")
                elif t <= sw["th"]: v = R
                else: v = R + (b - R)*ease((t - sw["th"])/sw["down"], "backwash")
                r = max(r, v)
        return r

    def _gz(self, qid, p, z):
        """v6 wading: a ground-level root that is seaward of the shoreline stands on the sloping sea bed."""
        W = self.water(qid)
        if W and W.shore and abs(z - W.beach_z) < 0.06 and W.land_dist(p) < 0: return W.bed_z(p)
        return z
    def _seat_off(self, vn, seat):
        V = self.sets["vehicles"][vn]
        fz = (V.get("floor", 0.12) - V.get("draft", 0.2)) if V.get("type") == "boat" else V.get("seat_z", 0.0)
        if isinstance(seat, (list, tuple)): return [seat[0], seat[1], seat[2] if len(seat) > 2 else fz]
        sl = V.get("seats", [0.0]); sv = sl[min(int(seat), len(sl)-1)]
        return [sv[0], sv[1], fz] if isinstance(sv, (list, tuple)) else [0.0, sv, fz]
    def _hop(self, qid, ents, vn, p0, p1, off, u, t, apex, inward):
        """v6 board / alight arc: straight blend between the outside point and the (moving) seat point, lifted so the
        feet clear the gunwale exactly where the path crosses the hull side."""
        u = max(0.0, min(1.0, u)); w = ease(u, "inout")
        seat = self.veh_point(qid, ents, vn, off, t); a, b = (p0, seat) if inward else (seat, p1)
        V = self.sets["vehicles"][vn]; L, Wd, Hh = V["size"]; gun = Hh - V.get("draft", 0.2) if V.get("type") == "boat" else Hh*0.5
        vp, vy, _, _ = self.vehicle_full(qid, vn, t, ents); yr = math.radians(vy)
        def loc(p): dx, dy = p[0]-vp[0], p[1]-vp[1]; return (dx*math.cos(-yr) - dy*math.sin(-yr), dx*math.sin(-yr) + dy*math.cos(-yr))
        la, lb = loc(a), loc(b); wc = 0.5
        for k in range(1, 41):
            x_ = la[0] + (lb[0]-la[0])*k/40; y_ = la[1] + (lb[1]-la[1])*k/40
            ins = abs(x_) < Wd/2 and abs(y_) < L/2
            if (ins if inward else not ins): wc = max(0.08, min(0.92, k/40)); break
        # the hull side is crossed at u = 0.45 (the top of the arc): horizontal progress is re-timed so that a crossing
        # right next to the actor becomes "lift the foot first, then over" (and a late one "over, then down")
        uc = 0.45; p_ = math.log(max(0.03, min(0.97, wc)))/math.log(ease(uc, "inout"))
        base = lerp(a, b, w ** p_)
        gz = self.veh_point(qid, ents, vn, [0, off[1], gun], t)[2]
        zc = a[2] + (b[2]-a[2])*wc
        hgt = max(apex, gz + 0.06 - zc + apex*0.5); gam = math.log(0.5)/math.log(uc)
        base[2] += hgt*math.sin(math.pi*(u**gam))
        return base
    def veh_R(self, qid, ents, vn, t):
        _, y, pi, ro = self.vehicle_full(qid, vn, t, ents)
        return mm(rotz(math.radians(y)), mm(roty(math.radians(ro)), rotx(math.radians(pi))))
    def veh_point(self, qid, ents, vn, off, t):
        p = self.vehicle_full(qid, vn, t, ents)[0]
        return add(p, mv(self.veh_R(qid, ents, vn, t), off))

    def vehicle_state(self, qid, name, t, ents=None):
        p, y, pi, _ = self.vehicle_full(qid, name, t, ents); return p, y, pi
    def vehicle_full(self, qid, name, t, ents=None):
        """(pos, yaw, pitch, roll) in metres / degrees. v6 boats: float on the water surface (heave = mean height under
        the hull, pitch/roll = surface slope, + speed trim and acceleration squat); beached part of a boat rests on its
        placed z (weight by the hull centre's distance from the shoreline)."""
        ents = ents or self.seqs[qid]; V = self.sets["vehicles"].get(name, {})
        p, y, pi = self._vehicle_base(qid, name, t, ents)
        W = self.water(qid) if V.get("type") == "boat" else None
        if not W: return p, y, pi, 0.0
        L, Wd = V["size"][0], V["size"][1]; yr = math.radians(y); hy = (-math.sin(yr), math.cos(yr)); hx = (math.cos(yr), math.sin(yr))
        ss = (-0.42*L, -0.21*L, 0.0, 0.21*L, 0.42*L)
        hs = [self.water_h(qid, p[0]+hy[0]*s_, p[1]+hy[1]*s_, t, ents) for s_ in ss]
        mean = sum(hs)/len(hs); slope = sum(s_*(h_-mean) for s_, h_ in zip(ss, hs))/sum(s_*s_ for s_ in ss)
        hl = self.water_h(qid, p[0]-hx[0]*0.4*Wd, p[1]-hx[1]*0.4*Wd, t, ents); hr = self.water_h(qid, p[0]+hx[0]*0.4*Wd, p[1]+hx[1]*0.4*Wd, t, ents)
        wgt = 1.0 if not W.shore else max(0.0, min(1.0, (-W.land_dist(p) + 0.5)/2.0))
        a_ = self._vehicle_base(qid, name, t-0.08, ents)[0]; b_ = self._vehicle_base(qid, name, t+0.08, ents)[0]
        spd = math.dist(a_[:2], b_[:2])/0.16
        a2 = self._vehicle_base(qid, name, t-0.25, ents)[0]; b2 = self._vehicle_base(qid, name, t+0.25, ents)[0]
        acc = (math.dist(b_[:2], b2[:2])/0.17 - math.dist(a2[:2], a_[:2])/0.17)/0.33
        trim = min(4.0, 0.6*spd) if spd < 9 else 2.5                   # displacement hull: bow rises with speed (~3.5 deg @ 6 m/s)
        pitch = wgt*math.degrees(math.atan(slope)) + trim + max(-3.0, min(3.0, 0.8*acc))
        roll = -wgt*math.degrees(math.atan((hr - hl)/(0.8*Wd)))
        z = p[2]*(1 - wgt) + wgt*mean
        return [p[0], p[1], z], y, pitch, roll

    def _vehicle_base(self, qid, name, t, ents=None):
        ents = ents or self.seqs[qid]; e = ents[name]
        for tj, w in e.get("_junc", ()):
            if abs(t - tj) < 2.6*w:
                # v4: Gaussian blend of the trajectory across a drive-event junction (no position/heading snap at the seam)
                def ps(tt):
                    acc = [0.0, 0.0, 0.0]; ws = 0.0
                    for k in range(-27, 28):
                        wk = math.exp(-0.5*(k/9.0)**2); p = e["pos"].at(tt + k*w/18); ws += wk
                        for i in range(3): acc[i] += wk*p[i]
                    return [a/ws for a in acc]
                # fade the blend in/out (cos^2 window) so the seam of the blend region itself is continuous
                al = math.cos(0.5*math.pi*min(1.0, abs(t - tj)/(2.6*w)))**2
                def pb(tt):
                    r_ = e["pos"].at(tt); s_ = ps(tt); a2 = math.cos(0.5*math.pi*min(1.0, abs(tt - tj)/(2.6*w)))**2
                    return [r_[i] + a2*(s_[i]-r_[i]) for i in range(3)]
                p0 = pb(t); a_ = pb(t-0.08); b_ = pb(t+0.08)
                yw = math.degrees(math.atan2(-(b_[0]-a_[0]), b_[1]-a_[1])) if math.dist(a_[:2], b_[:2]) > 0.05 else e["yaw"].at(t)
                y0 = e["yaw"].at(t); yw = y0 + al*(((yw - y0 + 180) % 360) - 180) if al < 0.999 else yw
                return p0, yw, e["pitch"].at(t)
        return list(e["pos"].at(t)), e["yaw"].at(t), e["pitch"].at(t)

    def actor_state(self, qid, name, t, ents=None):
        ents = ents or self.seqs[qid]; e = ents[name]; H = e["H"]
        att = e["attach"].at(t)
        pv = dict(e["pose"].at(t)); g = e["gait"].at(t)
        if att and att[0] == "veh":
            vp, vy, vpi, vro = self.vehicle_full(qid, att[1], t, ents)
            root = self.veh_point(qid, ents, att[1], att[2], t); yo = (att[3] if len(att) > 3 else 0); yaw = vy + yo
            if vpi or vro:       # v6: a passenger pitches / rolls with the hull (pivot at the pelvis = on the seat)
                c_, s_ = math.cos(math.radians(yo)), math.sin(math.radians(yo))
                pv["tilt"] = pv.get("tilt", 0) - vpi*c_ + vro*s_; pv["roll"] = pv.get("roll", 0) + vro*c_ + vpi*s_
        else:
            root = list(e["pos"].at(t)); yaw = e["yaw"].at(t)
        if g:
            # v4 box proxy: locomotion = translation + facing + body LEAN (+ small bob). No limb swing:
            # stiff keyframed limbs get copied by the video model; performance detail is left to it.
            gk, dist, v = g; stride = (1.4 if gk == "walk" else 2.2) * H / 1.75
            ph = 2*math.pi*dist/stride
            pv["spine"] += min(16.0, 3.0*v)                       # walk 1.35 m/s ~4 deg, run 5 m/s ~15 deg
            root = add(root, [0, 0, (0.012 if gk == "walk" else 0.035)*abs(math.sin(ph))])
        # v5 LIFE LAYER: a greybox actor is never mathematically still. timing.py may lengthen a shot for its dialogue
        # (TTS) beyond the blocked action; the old evaluator then held every value constant -> identical rendered frames
        # ("一卡一卡" freezes, 末班车 v4: 1080/3029 duplicate frames). Every actor now breathes / sways / shifts weight
        # continuously (smooth incommensurate sines, per-actor phase), and a SPEAKING actor (timing lines) nods and leans
        # into the line. Amplitudes are small (sub-degree to a few degrees, mm root) so physics/collision are unaffected.
        life_scale=self.sets['actors'][name].get('life_scale',1.0)
        if self.life and life_scale:
            ph0 = (sum(map(ord, name)) % 97) * 0.37
            def sw(f, a): return life_scale*a*math.sin(2*math.pi*f*t + ph0*(1+f))
            ride = bool(att and att[0] == "veh")
            pv["spine"] = pv.get("spine", 0) + sw(0.27, 0.9) + sw(0.11, 0.6)
            pv["neck"] = pv.get("neck", 0) + sw(0.21, 1.4) + sw(0.53, 0.5)
            # (no body-yaw sway: cameras are placed relative to facing; a yaw sway swung them across the axis, T4 SH08)
            if not ride and not g: root = add(root, [0, 0, sw(0.28, 0.004)])          # breathing rise
            for (q_, who, a_, b_) in self.talk:
                if q_ == qid and who == name and a_ - 0.15 <= t <= b_ + 0.25:
                    w = min(1.0, (t - a_ + 0.15)/0.3, (b_ + 0.25 - t)/0.4)            # ease in/out of the line
                    pv["neck"] += w*(2.2*math.sin(2*math.pi*1.7*(t - a_)) + 1.2)
                    pv["spine"] += w*(1.0 + 0.8*math.sin(2*math.pi*0.6*(t - a_)))
        spec=self.sets['actors'][name].get('proxy_geometry')
        pts=proxy_geometry.points(spec,t,root,yaw,-pv.get('tilt',0),pv.get('roll',0)) if spec else fk(H, root, yaw, pv)
        return dict(root=root, yaw=yaw, pose=pv, pts=pts, H=H, time_sec=t)

    def point(self, qid, ref, t):
        """'xiaoman.head' | 'prop:jar' | 'veh:bus' | 'door:door_bed' | [x,y,z]"""
        if isinstance(ref, list): return list(ref)
        ents = self.seqs[qid]
        if ref.startswith("veh:"):
            vn = ref[4:].split(".")[0]; V = self.sets["vehicles"][vn]; sz = V["size"]
            if V.get('proxy_geometry'):
                p,y,pi,ro=self.vehicle_full(qid,vn,t);key=ref.split('.',1)[1] if '.' in ref else 'center'
                return proxy_geometry.points(V['proxy_geometry'],t,p,y,pi,ro)[key]
            boat = V.get("type") == "boat"; dz = -V.get("draft", 0.2) if boat else 0.0
            off = [0, 0, 1.5] if not boat else [0, 0, sz[2]*0.5 + dz]
            if "." in ref:
                k = ref.split(".")[1]
                off = {"front": [0, sz[0]/2, sz[2]*0.5 + dz], "rear": [0, -sz[0]/2, sz[2]*0.5 + dz], "door": [sz[1]/2, sz[0]*0.35, 1.2],
                       "bow": [0, sz[0]*0.42, sz[2]*0.6 + dz], "stern": [0, -sz[0]*0.45, sz[2]*0.5 + dz], "center": [0, 0, sz[2]*0.5 + dz]}[k]
            return self.veh_point(qid, ents, vn, off, t)
        if ref.startswith("prop:"): return self.where(qid, ents, ref[5:], t)
        if ref.startswith("water:"):      # v6: "water:front" = foam front at the subject's shore position, "water:crestN"
            k = ref[6:]
            W = self.water(qid)
            if k.startswith("crest"):
                cr = next(c for c in ents["~water"]["crests"] if c["name"] == k); (cx, cy), _, H = self.crest_state(qid, cr, t)
                return [cx, cy, (self.water_h(qid, cx, cy, t) or 0)]
            r = self.water_run(qid, t); p = [0.0, 0.0, W.beach_z + 0.05]; p[W.axis] = W.line + W.land*r
            p[1 - W.axis] = W.shore.get("focus", 0.0); return p
        if ref.startswith("door:"):
            d = self.sets["doors"][ref[5:]]; return [d["hinge"][0], d["hinge"][1], d['hinge'][2]+d["height"]*0.6]
        a, part = ref.split(".") if "." in ref else (ref, "head")
        return self.actor_state(qid, a, t)["pts"][part]

    def seq_duration(self, qid):
        ends = []
        for e in self.seqs[qid].values():
            for tr in ("pos", "yaw", "pose", "ang", "rot"):
                for s in e[tr].segs:
                    if s[1] < 1e8: ends.append(s[1])
        return max(ends) if ends else 0
