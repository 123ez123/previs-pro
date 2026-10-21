"""previs-pro physics & timing library (pure python, works inside Blender's python too).
Verb -> real-world speed table + easing. Values are calibration references, not rules:
blocking may override any number, but the linter flags deviations > tolerance so they must be justified.
Units: metres, seconds, m/s, degrees.
"""
import math
G = 9.81

# ---------------------------------------------------------------- verb table
# kind: gait | throw | door | vehicle | fall | body
VERBS = {
  # --- gaits (adult 1.75 m; scaled by sqrt(height/1.75) for children)
  "creep":        dict(kind="gait", v=0.35, a=0.8,  note="蹑手蹑脚 / 极慢靠近"),
  "walk_slow":    dict(kind="gait", v=0.9,  a=1.0,  note="迟疑、沉重地走"),
  "walk":         dict(kind="gait", v=1.35, a=1.5,  note="正常步行 1.3-1.4 m/s"),
  "walk_fast":    dict(kind="gait", v=1.9,  a=2.0,  note="快步 / 急着"),
  "jog":          dict(kind="gait", v=3.0,  a=3.0,  note="小跑"),
  "run":          dict(kind="gait", v=5.0,  a=4.5,  note="奔跑（成人）"),
  "sprint":       dict(kind="gait", v=7.5,  a=5.5,  note="冲刺"),
  "step":         dict(kind="gait", v=0.8,  a=2.5,  note="上前一步"),
  # --- throws: v = release speed; arc_deg = launch elevation tendency
  "toss_gentle":  dict(kind="throw", v=2.5,  arc=45, note="轻抛给近处的人/床上，高抛物线，强度1"),
  "toss":         dict(kind="throw", v=4.0,  arc=35, note="随手丢，强度2"),
  "throw":        dict(kind="throw", v=10.0, arc=10, note="用力扔/传，强度3"),
  "slam_throw":   dict(kind="throw", v=8.0,  arc=-25, note="向下摔（钥匙摔桌上），短距离、向下，强度4"),
  "hurl":         dict(kind="throw", v=20.0, arc=5,  note="全力投掷，强度5"),
  # --- doors: omega = peak angular speed deg/s; dur for 90 deg
  "door_crack":   dict(kind="door", omega=25,   ease="inout", note="推开一条缝，迟疑"),
  "door_open":    dict(kind="door", omega=90,   ease="inout", note="正常开门 ~1 s/90°"),
  "door_push":    dict(kind="door", omega=200,  ease="out",   note="急推开"),
  "door_slam":    dict(kind="door", omega=650,  ease="in", rebound=6, note="愤怒摔门 90° ≈0.14 s，撞击反弹+门框震动"),
  "door_close":   dict(kind="door", omega=80,   ease="inout", note="轻轻关门"),
  # --- vehicles: v = cruise m/s, a = accel m/s^2, decel = braking m/s^2
  "bus_depart":   dict(kind="vehicle", v=11.1, a=1.2, decel=1.5, note="公交起步加速到 40 km/h"),
  "bus_cruise":   dict(kind="vehicle", v=11.1, a=1.0, decel=1.5, note="40 km/h"),
  "bus_brake_hard": dict(kind="vehicle", v=8.3, a=1.0, decel=4.5, note="急刹 30 km/h→0 约 1.9 s"),
  "scooter_full": dict(kind="vehicle", v=14.0, a=3.0, decel=5.0, note="电动摩托满油门 50 km/h"),
  "scooter_alley":dict(kind="vehicle", v=9.0,  a=3.0, decel=6.0, note="窄巷 32 km/h"),
  "scooter_skid": dict(kind="vehicle", v=9.0,  a=3.0, decel=7.0, note="急刹横滑"),
  "car_chase":    dict(kind="vehicle", v=11.0, a=4.0, decel=8.0, note="小汽车在窄巷追赶 40 km/h"),
  "car_brake_hard": dict(kind="vehicle", v=9.0, a=4.0, decel=8.0, note="小汽车急刹 8 m/s²"),
  "car_race":     dict(kind="vehicle", v=55.0, a=8.0, decel=12.0, note="赛车 200 km/h"),
  "tricycle":     dict(kind="vehicle", v=4.0,  a=1.0, decel=3.0, note="三轮车 15 km/h"),
  # --- v6 boats (water drag: a boat with the throttle closed decelerates ~0.3-1 m/s^2; no brakes)
  "rowboat":      dict(kind="vehicle", v=1.6,  a=0.4, decel=0.35, note="划桨小船 6 km/h"),
  "boat_idle":    dict(kind="vehicle", v=1.0,  a=0.3, decel=0.3,  note="怠速靠岸/离岸 3.6 km/h"),
  "motorboat":    dict(kind="vehicle", v=6.0,  a=1.2, decel=0.9,  note="小型舷外机木船 22 km/h"),
  "motorboat_beach": dict(kind="vehicle", v=3.5, a=1.0, decel=1.0, note="收油门滑向沙滩 13 km/h→0"),
  "speedboat":    dict(kind="vehicle", v=18.0, a=3.0, decel=2.0,  note="快艇 65 km/h"),
  # --- falls / small objects
  "fall":         dict(kind="fall", restitution=0.25, note="自由落体 g=9.81"),
  # --- body timing (seconds for the gesture)
  "sit_to_stand": dict(kind="body", dur=0.9, note="正常起身；愤怒 0.45"),
  "stand_angry":  dict(kind="body", dur=0.4),
  "turn_head":    dict(kind="body", dur=0.3),
  "turn_body":    dict(kind="body", dur=0.6),
  "knock":        dict(kind="body", dur=0.25, note="每次敲击"),
  # --- v6 lying / ground / boat transitions (box proxy: hips fold, body roll; seconds for an adult, intensity scales)
  "lie_to_sit":   dict(kind="body", dur=1.2, note="仰躺→坐起（腰腹发力）；惊醒 0.7"),
  "sit_ground_to_stand": dict(kind="body", dur=1.3, note="坐在地上→站起（撑地）"),
  "lie_down":     dict(kind="body", dur=1.4, note="站/坐→躺下"),
  "sit_down":     dict(kind="body", dur=0.7, note="在船上/椅子上坐下"),
  "board_step":   dict(kind="body", dur=0.75, note="跨步上船（抬腿越过船舷）"),
  "board_jump":   dict(kind="body", dur=0.55, note="从浅水/码头跳上船"),
  "alight_step":  dict(kind="body", dur=0.75, note="跨出船舷下船"),
  "alight_jump":  dict(kind="body", dur=0.6,  note="从船舷跳进浅水/上岸"),
  # --- v6 water (wave front on a beach = swash; open-sea crest)
  "swash":        dict(kind="water", up=1.3, hold=0.35, down=1.9, note="碎浪冲上沙滩：快冲、减速爬升、停顿、回落"),
  "swash_big":    dict(kind="water", up=1.6, hold=0.45, down=2.4, note="大浪冲滩"),
  "wave_crest":   dict(kind="water", v=3.5, note="近岸涌浪/小船迎浪 相速度约 3-5 m/s"),
}

INTENSITY_SCALE = {1: 0.55, 2: 0.8, 3: 1.0, 4: 1.35, 5: 1.7}   # multiplies gait/door speed when intensity given

def verb(name):
    if name not in VERBS:
        raise KeyError(f"unknown verb '{name}'. known: {sorted(VERBS)}")
    return VERBS[name]

# ---------------------------------------------------------------- easing
def ease(u, kind="inout"):
    u = max(0.0, min(1.0, u))
    if kind == "linear": return u
    if kind == "in":   return u ** 3            # accelerate (slam)
    if kind == "out":  return 1 - (1 - u) ** 3  # decelerate (arrive softly)
    if kind == "inout": return u * u * (3 - 2 * u)
    if kind == "expo_out": return 1 - 2 ** (-10 * u) if u < 1 else 1
    # v6 water: a breaking wave surges in fast and decelerates as it runs up the slope (start speed ~2.4x mean,
    # zero speed at the top); the backwash starts slowly, accelerates down the slope and thins out at the end.
    if kind == "surge": return 1 - (1 - u) ** 2.4
    if kind == "backwash": return u * u * (3 - 2 * u) * (0.6 + 0.4 * u) / (1.0) if u < 1 else 1
    return u

# ---------------------------------------------------------------- trapezoid motion profile
class Profile:
    """1-D distance-vs-time profile: accelerate from v0 at a to vmax, cruise, decelerate at d to v_end at distance L."""
    def __init__(self, L, vmax, a, d=None, v0=0.0, v_end=0.0):
        d = d or a
        self.L, self.v0, self.v_end = L, v0, v_end
        # find achievable peak
        vp2 = (2 * a * d * L + d * v0 ** 2 + a * v_end ** 2) / (a + d)
        vp = min(vmax, math.sqrt(max(vp2, 0)))
        vp = max(vp, v0, v_end)
        self.vp = vp
        self.t1 = (vp - v0) / a; self.s1 = (vp ** 2 - v0 ** 2) / (2 * a)
        self.s3 = (vp ** 2 - v_end ** 2) / (2 * d); self.t3 = (vp - v_end) / d
        s2 = max(0.0, L - self.s1 - self.s3); self.t2 = s2 / vp if vp > 0 else 0
        self.a, self.d = a, d
        self.T = self.t1 + self.t2 + self.t3
    def s(self, t):
        if t <= 0: return 0.0
        if t < self.t1: return self.v0 * t + 0.5 * self.a * t * t
        if t < self.t1 + self.t2: return self.s1 + self.vp * (t - self.t1)
        if t < self.T:
            tt = t - self.t1 - self.t2
            return self.s1 + self.vp * self.t2 + self.vp * tt - 0.5 * self.d * tt * tt
        return self.L + self.v_end * (t - self.T)      # keeps rolling if v_end>0
    def v(self, t, dt=1e-3):
        return (self.s(t + dt) - self.s(t - dt)) / (2 * dt)

def gait_speed(name, height=1.75, intensity=None):
    vb = verb(name); v = vb["v"] * math.sqrt(height / 1.75)
    if intensity: v *= INTENSITY_SCALE[intensity] / INTENSITY_SCALE[3] if vb["kind"] != "gait" else 1
    return v, vb["a"]

# ---------------------------------------------------------------- ballistic
BALLISTIC_NOTES = []
def ballistic(p0, p1, speed, arc_deg, strict=False):
    """v3: solve flight time T so the RELEASE SPEED equals `speed` and the object lands exactly on p1.
    |v(T)|^2 = (h/T)^2 + ((dz + g T^2/2)/T)^2 has two solutions (flat & lob); arc_deg >= 25 picks the lob.
    If speed is below the physical minimum for that distance, the minimum-energy throw is used and noted
    (round-2 finding: 'toss_gentle 2.5 m/s' cannot reach a bed 2.3 m away)."""
    if strict:
        if not math.isfinite(speed) or speed <= 0:
            raise ValueError("strict ballistic release speed must be finite and positive")
        dx, dy, dz = (p1[i]-p0[i] for i in range(3))
        r2 = dx*dx+dy*dy
        minimum2 = G*(dz+math.sqrt(r2+dz*dz))
        if speed*speed < minimum2-1e-10:
            raise ValueError(f"strict ballistic unreachable: release {speed:.6g} m/s < minimum {math.sqrt(max(0,minimum2)):.6g} m/s; change blocking or documented input, not speed silently")
        a=.25*G*G; b=G*dz-speed*speed; c=r2+dz*dz
        disc=max(0.0,b*b-4*a*c); big=(-b+math.sqrt(disc))/(2*a)
        roots=[y for y in [big,c/(a*big) if big>1e-14 else 0] if y>1e-12]
        if not roots: raise ValueError("strict ballistic has no positive flight time")
        T=math.sqrt(max(roots) if arc_deg>=25 else min(roots))
        return T,(dx/T,dy/T,(dz+.5*G*T*T)/T)
    dx, dy, dz = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
    horiz = math.hypot(dx, dy)
    def vmag(T): vz = (dz + 0.5*G*T*T)/T; return math.sqrt((horiz/T)**2 + vz*vz)
    Ts = [0.03 + i*0.002 for i in range(1500)]
    vs = [vmag(T) for T in Ts]; imin = min(range(len(Ts)), key=lambda i: vs[i])
    if speed <= vs[imin]:
        T = Ts[imin]; BALLISTIC_NOTES.append(f"release speed {speed:.1f} m/s below physical minimum {vs[imin]:.1f} m/s for {horiz:.2f} m; using minimum")
    else:
        rng = range(imin, len(Ts)) if arc_deg >= 25 else range(imin, -1, -1)
        T = Ts[imin]
        for i in rng:
            if vs[i] >= speed: T = Ts[i]; break
    vz = (dz + 0.5*G*T*T)/T
    return T, (dx/T, dy/T, vz)

def ballistic_pos(p0, vel, t):
    return (p0[0] + vel[0] * t, p0[1] + vel[1] * t, p0[2] + vel[2] * t - 0.5 * G * t * t)

def fall_time(h):
    return math.sqrt(2 * max(h, 0) / G)

def door_duration(angle_deg, verb_name, intensity=None):
    vb = verb(verb_name); om = vb["omega"]
    if intensity: om *= INTENSITY_SCALE[intensity] / INTENSITY_SCALE[3]
    # with easing peak speed ~1.5x mean
    return max(0.08, abs(angle_deg) / om * (1.5 if vb["ease"] == "inout" else 1.2))

def parse_speed(text):
    """parse '约 10 m/s', '40 km/h', '0.15 秒' -> (value_mps or None, seconds or None)"""
    import re
    if not text: return None, None
    m = re.search(r"([\d.]+)\s*km/h", text)
    if m: return float(m.group(1)) / 3.6, None
    m = re.search(r"([\d.]+)\s*m/s", text)
    if m: return float(m.group(1)), None
    m = re.search(r"([\d.]+)\s*(秒|s\b)", text)
    if m: return None, float(m.group(1))
    return None, None

if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "table":
        for k, v in VERBS.items(): print(f"{k:16s} {v}")
    else:
        p = Profile(80, 11.1, 1.2, 1.5); print("bus 80m: T=%.2fs peak=%.1f m/s" % (p.T, p.vp))
        print("slam 90deg: %.2fs" % door_duration(90, "door_slam"), " open: %.2fs" % door_duration(90, "door_open"))
        print("toss 1.5m:", ballistic((0,0,1.2),(1.5,0,0.5),2.5,45)[0], " slam keys:", ballistic((0,0,1.3),(0.3,0,0.76),8,-25)[0])
