"""previs-pro camera solver + atomic move library (ideas from CinemaTraj atomic camera moves).
The DP never types camera coordinates by hand. DP gives intent-level parameters:
  subject, framing (shot size), lens_mm, placement (front/ots/pov/two_shot/profile/vehicle_mount/fixed),
  azimuth (deg relative to subject facing, 0 = in front of subject, 90 = subject's left side),
  height ('eye'|'low'|'ground'|'high'|'overhead' or metres), screen_x (0..1 where subject sits),
  moves: list of atomic moves composed over the shot.
The solver turns this into a per-frame camera that is guaranteed to aim at the evaluated subject.
"""
import math
from motion import rotz, mv, add

SENSOR_W = 36.0
ASPECT = 16/9
SENSOR_H = SENSOR_W / ASPECT

# vertical extent (metres at subject distance) per shot size for a 1.75 m human; scaled by actor height
FRAME_V = {"INSERT": 0.3, "ECU": 0.16, "CU": 0.38, "MCU": 0.62, "MS": 0.95, "MLS": 1.35, "LS": 2.4, "ELS": 7.0, "VLS": 14.0}
# where the frame centre sits relative to the head top (fraction of V below head top), keeps headroom
CENTER_BELOW_TOP = {"INSERT": 0.5, "ECU": 0.62, "CU": 0.42, "MCU": 0.42, "MS": 0.40, "MLS": 0.42, "LS": 0.55, "ELS": 0.6, "VLS": 0.6}
HEIGHTS = {"ground": 0.25, "low": 0.75, "hip": 1.0, "chest": 1.3, "eye": None, "high": 2.7, "overhead": 6.0}
# v2: for ECU..MLS the angle words mean an ELEVATION relative to the subject (degrees), not an absolute height.
# (round-1 failure: 'low' = 0.75 m absolute put MCU cameras under the dining table.)
ELEV = {"ground": -32, "low": -16, "hip": -8, "chest": -4, "eye": 0, "high": 20, "overhead": 70}
TIGHT = ("ECU", "CU", "MCU", "MS", "MLS", "INSERT")

def vfov(lens): return 2*math.atan(SENSOR_H/2/lens)
def hfov(lens): return 2*math.atan(SENSOR_W/2/lens)
def dist_for(V, lens): return V/2/math.tan(vfov(lens)/2)

def look_rot(pos, tgt, roll=0.0):
    dx, dy, dz = [tgt[i]-pos[i] for i in range(3)]
    yaw = math.atan2(dy, dx) - math.pi/2
    pitch = math.atan2(dz, math.hypot(dx, dy)) + math.pi/2
    if not roll:
        return [pitch, 0.0, yaw]  # preserve the established zero-roll convention
    # Optical roll is a LOCAL Z rotation after the look orientation, not a
    # world Euler-Y component. R = Rz(yaw) Rx(pitch) Rz(roll).
    cy, sy, cp, sp, cr, sr = math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch), math.cos(roll), math.sin(roll)
    r00, r10, r20 = cy*cr-sy*cp*sr, sy*cr+cy*cp*sr, sp*sr
    r11, r12, r21, r22 = -sy*sr+cy*cp*cr, -cy*sp, sp*cr, cp
    ry = math.asin(max(-1.0, min(1.0, -r20)))
    if abs(math.cos(ry)) > 1e-8:
        return [math.atan2(r21, r22), ry, math.atan2(r10, r00)]
    return [math.atan2(-r12, r11), ry, 0.0]

def _ease(u, k="inout"):
    """v4: default is smootherstep (C2: velocity AND acceleration start/end at zero -> no jolt).
    'in'/'out' are kept C1 at the free end; 'linear' only when the move declares linear_ok."""
    u = max(0, min(1, u))
    if k == "in": return u*u*u*(2-u)            # zero start velocity, finishes moving
    if k == "out": return 1-(1-u)**3*(1+u)
    if k == "linear_ok": return u
    if k == "smooth_hold": return u*u*u*(u*(6*u-15)+10)      # pure smootherstep (camera really settles at the ends)
    # v5 default 'inout' = 35% linear + 65% smootherstep: still jolt-free (acceleration is bounded), but the camera
    # is already moving at the cut (edge speed 0.35 x mean) instead of creeping for ~10 frames at each end, which
    # rendered as near-duplicate frames at every shot head/tail (末班车 v4 SH05: 12 + 9 frozen frames).
    return 0.35*u + 0.65*u*u*u*(u*(6*u-15)+10)

def _noise(t, seed, f):
    return sum(math.sin(2*math.pi*(f*m)*t + seed*m*1.7)/m for m in (1, 2.3, 4.1))/1.6

def subject_height(scene, subj):
    a = subj.split(".")[0]
    return scene.sets["actors"].get(a, {}).get("height", 1.75)

def solve_frame(scene, qid, dp, t, u, cache):
    """camera for one frame. t = seq time, u = 0..1 within shot."""
    subj = dp["subject"]; lens = dp.get("lens_mm", 35); size = dp.get("framing", "MS")
    place = dp.get("placement", "front")
    is_actor = not (isinstance(subj, list) or ":" in subj)
    H = subject_height(scene, subj) if is_actor else 1.75
    V = FRAME_V[size]*(H/1.75 if size in ("ECU","CU","MCU","MS","MLS","LS") else 1)
    if "subject_size" in dp: V = dp["subject_size"]*2.2
    # ---- aim point
    if is_actor:
        a = subj.split(".")[0]; st = scene.actor_state(qid, a, t); pts = st["pts"]
        part = subj.split(".")[1] if "." in subj else "head"
        if part in ("head", "head_top", "eye"):
            top = pts["head_top"][2]; aim = [pts["head"][0], pts["head"][1], top - V*CENTER_BELOW_TOP[size]]
            if size in ("LS", "ELS", "VLS"): aim[2] = max(aim[2], st["root"][2] + min(V, H)*0.45)
        else: aim = list(pts[part])
        facing = st["yaw"]
        if dp.get("facing_at") is not None and "_t0" in dp:      # v3: azimuth relative to facing at a chosen moment
            facing = scene.actor_state(qid, a, dp["_t0"] + dp["facing_at"]*dp["_dur"])["yaw"]
        elif "_t0" in dp and dp.get("placement", "front") not in ("ots", "pov", "vehicle_mount", "fixed") and dp.get("base", "auto") != "follow" \
                and not any(m["type"] == "follow" for m in dp.get("moves", [])):
            facing = scene.actor_state(qid, a, dp["_t0"])["yaw"]   # v3: do not let the camera swing when the actor turns
    else:
        aim = scene.point(qid, subj, t); facing = dp.get("facing_ref", 0.0)
        if isinstance(subj, str) and subj.startswith("veh:"):
            facing = scene.vehicle_state(qid, subj[4:].split(".")[0], t)[1]
    if dp.get("aim_offset"): aim = add(aim, dp["aim_offset"])
    # ---- move modifiers (composed)
    dmul, daz, dh, lat, dlens, roll, fwd = 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0
    shake = dp.get("handheld", 0.0)
    for m in dp.get("moves", []):
        typ = m["type"]; r = m.get("range", [0, 1])
        # v4: a move spans the WHOLE shot unless a hold is motivated and declared (hold_reason);
        # an undeclared partial range used to make the camera stop dead mid-shot.
        if r != [0, 1] and not m.get("hold_reason") and typ != "whip": r = [0, 1]
        ek = m.get("ease", "inout"); ek = "inout" if ek == "linear" else ek
        uu = (u - r[0])/max(1e-6, r[1]-r[0]); e = _ease(uu, ek)
        amt = m.get("amount", 0.3)
        if typ == "push_in": dmul *= (1+amt*(1-e)) * (1-amt*0.5*e)
        elif typ == "pull_out": dmul *= (1-amt*0.5*(1-e)) * (1+amt*e)
        elif typ == "orbit": daz += m.get("deg", 30)*(e-0.5)
        elif typ == "crane_up": dh += m.get("dz", 1.5)*(e-0.5)
        elif typ == "crane_down": dh -= m.get("dz", 1.5)*(e-0.5)
        elif typ == "truck": lat += m.get("dist", 1.0)*(e-0.5)
        elif typ == "dolly_zoom": dlens += lens*amt*(e-0.5)*2
        elif typ == "roll": roll += math.radians(m.get("deg", 5))*e
        elif typ == "handheld": shake = max(shake, amt)
        elif typ in ("follow", "pan", "tilt", "static", "lock_off"): pass
        elif typ == "whip": pass
        else: raise ValueError("unknown move " + typ)
    lens_now = lens + dlens
    if not math.isfinite(lens_now) or lens_now <= 0:
        raise ValueError("camera focal length must stay finite and positive")
    d = dist_for(V, lens_now) * dmul * dp.get("distance_mul", 1.0)
    # ---- placement
    if place == "pov":
        a = dp["pov_of"]; st = scene.actor_state(qid, a, t); pos = list(st["pts"]["eye"])
        # v4.1 rider POV: when the viewer RIDES the vehicle that is the subject (or the aim point is the viewer's own
        # ride / lies < 2.5 m away and > 35 deg below the eye), a rider looks DOWN THE ROAD, not at his own handlebar.
        # Aim = 12 m ahead along the vehicle heading, 0.8 m below eye height (road + bars at the frame bottom).
        # (末班车 SH29 v4 final: aiming at veh:scooter.front from the eye gave a frame of scooter body and ground)
        try: at_ = scene.seqs[qid][a]["attach"].at(t)
        except Exception: at_ = None
        own = at_[1] if at_ and at_[0] == "veh" else None
        sv = subj[4:].split(".")[0] if isinstance(subj, str) and subj.startswith("veh:") else None
        dz_, dh_ = aim[2]-pos[2], math.hypot(aim[0]-pos[0], aim[1]-pos[1])
        if not dp.get("pov_look_at_subject") and (own and (sv == own or (dh_ < 2.5 and math.degrees(math.atan2(-dz_, dh_)) > 35))):
            yv = math.radians(scene.vehicle_state(qid, own, t)[1])
            aim = [pos[0] - math.sin(yv)*12.0, pos[1] + math.cos(yv)*12.0, pos[2] - 0.8]
        # v4: the 'eye' lens sits 6 cm in front of the eye toward the look target (never inside a neighbour / own head)
        dv = [aim[i]-pos[i] for i in range(3)]; Ld = math.sqrt(sum(x*x for x in dv)) or 1
        pos = [pos[i] + dv[i]/Ld*dp.get("pov_forward", 0.06) for i in range(3)]
    elif place == "ots":
        over = dp["over"]; so = scene.actor_state(qid, over, t)["pts"]
        sh = so["shoulder_R" if dp.get("over_side", "R") == "R" else "shoulder_L"]
        # v2: distance-aware OTS. Camera sits on the subject->shoulder line at the distance the shot size
        # needs; if that would be in front of the shoulder, it stays 0.45 m behind it and the LENS gets longer.
        dx, dy = sh[0]-aim[0], sh[1]-aim[1]; L = math.hypot(dx, dy) or 1
        ux, uy = dx/L, dy/L; side = 1 if dp.get("over_side", "R") == "R" else -1
        dist = max(d, L + dp.get("ots_back", 0.45))
        if dist > d: lens_now = lens_now*dist/d
        # v3: lateral offset puts the foreground head at the frame edge instead of over the subject
        lat_o = dp.get("ots_lateral", 0.42)
        pos = [aim[0]+ux*dist + uy*lat_o*side, aim[1]+uy*dist - ux*lat_o*side, sh[2]+0.10]
    elif place == "vehicle_mount":
        vn = dp["vehicle"]; vp, vy, vpitch = scene.vehicle_state(qid, vn, t)
        pos = add(vp, mv(rotz(math.radians(vy)), dp.get("mount", [0, -6, 2])))
    elif place == "fixed":
        pos = list(dp["pos"])
    else:
        az0 = {"front": 0, "profile_L": 90, "profile_R": -90, "back": 180, "three_quarter_L": 40, "three_quarter_R": -40}.get(place, 0)
        az = math.radians(facing + az0 + dp.get("azimuth", 0) + daz)
        if dp.get("world_azimuth") is not None: az = math.radians(dp["world_azimuth"] + daz)
        # follow vs locked base: 'pan'/'static' freeze the camera base at shot start unless 'follow' given
        dirv = [-math.sin(az), math.cos(az)]
        hspec = dp.get("height", "eye")
        if "elev" in dp or (isinstance(hspec, str) and (size in TIGHT or not is_actor)):
            el = math.radians(dp.get("elev", ELEV.get(hspec, 0)))
            dh2 = d*math.cos(el); hz = aim[2] + d*math.sin(el) + dh
        else:
            if isinstance(hspec, (int, float)): hz = hspec
            elif hspec == "eye": hz = aim[2] + 0.1
            else: hz = HEIGHTS[hspec] + (scene_ground(scene, qid, aim))
            hz += dh
            dz = hz - aim[2]; dh2 = math.sqrt(max(0.01, d*d - dz*dz)) if abs(dz) < d else 0.3*d
        hz = max(hz, 0.12)
        pos = [aim[0]+dirv[0]*dh2, aim[1]+dirv[1]*dh2, hz]
        if lat: pos = [pos[0] + dirv[1]*lat, pos[1] - dirv[0]*lat, pos[2]]
    # freeze base for locked shots (camera does not translate; only pans)
    mode = dp.get("base", "auto")
    moving_subject = dp.get("_subject_moves", False)
    if mode == "auto": mode = "follow" if any(m["type"] == "follow" for m in dp.get("moves", [])) else ("lock" if not any(m["type"] in ("push_in","pull_out","orbit","crane_up","crane_down","truck","dolly_zoom") for m in dp.get("moves", [])) else "move")
    if place in ("front","profile_L","profile_R","back","three_quarter_L","three_quarter_R") and mode == "lock":
        # v3: the locked camera base is solved at base_u (default: 0 for still subjects, 0.6 for moving ones —
        # an operator plants the tripod where the action culminates, not where it starts)
        if "base" not in cache:
            bu = dp.get("base_u", 0.6 if dp.get("_subject_moves") else 0.0)
            if bu and "_t0" in dp and not cache.get("_solving_base"):
                sub = dict(dp); sub["base_u"] = 0; sub.pop("_t0", None) if False else None
                cc = {"_solving_base": True}
                cache["base"] = solve_frame(scene, qid, dict(dp, base_u=0), dp["_t0"] + bu*dp["_dur"], bu, cc)["base_pos"]
            else:
                cache["base"] = pos
            # v4: a locked camera must not stand on (or near) the moving subject's path: keep the closest approach
            # of the subject's trajectory >= 0.6 x framing distance by sliding the tripod perpendicular to the travel
            if dp.get("_subject_moves") and "_t0" in dp and not cache.get("_solving_base"):
                trj = [scene.point(qid, dp["subject"], dp["_t0"] + dp["_dur"]*k/12) for k in range(13)]
                dmin = max(1.2, 0.6*d) if not dp.get("min_pass") else dp["min_pass"]
                b = cache["base"]
                for _ in range(30):
                    j = min(range(13), key=lambda k: math.hypot(trj[k][0]-b[0], trj[k][1]-b[1]))
                    cd = math.hypot(trj[j][0]-b[0], trj[j][1]-b[1])
                    if cd >= dmin: break
                    a_, c_ = trj[max(0, j-1)], trj[min(12, j+1)]; tx, ty = c_[0]-a_[0], c_[1]-a_[1]; tl = math.hypot(tx, ty) or 1
                    nx, ny = -ty/tl, tx/tl
                    side = 1 if (b[0]-trj[j][0])*nx + (b[1]-trj[j][1])*ny >= 0 else -1
                    if dp.get("pass_side"): side = dp["pass_side"]
                    b = [b[0] + nx*side*0.3, b[1] + ny*side*0.3, b[2]]
                cache["base"] = b
        pos = cache["base"]
    # v5 LIVING CAMERA: a camera with no real move (no moves / only static, lock_off, pan, tilt, handheld) and no declared
    # `static_reason` creeps in by `drift` (default 4%) of its distance over the whole shot (linear: constant slow speed,
    # no ease creep). Combined with the actor life layer no frame is ever an exact repeat. Not for POV / vehicle mounts.
    real = [m for m in dp.get("moves", []) if m["type"] not in ("static", "lock_off", "pan", "tilt", "handheld")]
    if not real and not dp.get("static_reason") and place not in ("pov", "vehicle_mount") and dp.get("camera_contract", {}).get("adjustment", {}).get("allow_auto_drift", "camera_contract" not in dp):
        dr = dp.get("drift", 0.04)
        pos = [pos[i] + (aim[i]-pos[i])*dr*u for i in range(3)]          # starts at the designed framing, ends dr closer
    # v6.1 CREEP (set by the rendered near-duplicate check, any placement incl. pov / vehicle_mount, on top of every
    # move): constant-speed push of creep.push x distance + slow pan of creep.pan degrees over the shot, starting at the
    # designed framing. Keeps image motion above the near-dup floor when the subject comes to rest (T10 SH05/SH11/SH13).
    cr = dp.get("creep")
    if cr:
        if cr.get("orbit"):          # arc around the aim point: parallax, subject keeps its place and size
            oa = math.radians(cr["orbit"])*u; ca, sa = math.cos(oa), math.sin(oa); rx_, ry_ = pos[0]-aim[0], pos[1]-aim[1]
            pos = [aim[0] + rx_*ca - ry_*sa, aim[1] + rx_*sa + ry_*ca, pos[2]]
        if cr.get("rise"):
            pos = [pos[0], pos[1], pos[2] + cr["rise"]*math.dist(pos, aim)*u]
        if cr.get("truck"):          # lateral slide (fraction of distance over the shot): parallax on low-texture sets
            dx, dy = aim[0]-pos[0], aim[1]-pos[1]; L = math.hypot(dx, dy) or 1
            pos = [pos[0] + dy/L*cr["truck"]*L*u, pos[1] - dx/L*cr["truck"]*L*u, pos[2]]
        pos = [pos[i] + (aim[i]-pos[i])*cr.get("push", 0.0)*u for i in range(3)]
        pa = math.radians(cr.get("pan", 0.0))*u
        if pa:
            dx, dy = aim[0]-pos[0], aim[1]-pos[1]; ca, sa = math.cos(pa), math.sin(pa)
            aim = [pos[0] + dx*ca - dy*sa, pos[1] + dx*sa + dy*ca, aim[2]]
    # whip pan: aim jumps from aim_from to subject in the given range
    for m in dp.get("moves", []):
        if m["type"] == "whip":
            src = scene.point(qid, m["from"], t); r = m.get("range", [0, 0.25]); e = _ease((u-r[0])/max(1e-6, r[1]-r[0]), "inout")
            aim = [src[i] + (aim[i]-src[i])*e for i in range(3)]
    # composition: subject placed at screen_x (rotate look target sideways)
    sx = dp.get("screen_x", 0.5)
    if abs(sx-0.5) > 1e-3:
        dx, dy = aim[0]-pos[0], aim[1]-pos[1]; L = math.hypot(dx, dy) or 1
        off = (sx-0.5)*2*math.tan(hfov(lens_now)/2)*L
        # moving the look target to the subject's opposite side puts the subject at sx
        aim = [aim[0] + (dy/L)*off, aim[1] - (dx/L)*off, aim[2]]
    # smoothing (camera operator lag) for followed fast subjects
    if dp.get("lag", 0) and "prev" in cache:
        k = dp["lag"]; pos = [cache["prev"][0][i]*k + pos[i]*(1-k) for i in range(3)]
    cache["prev"] = (pos, aim)
    rl = roll + math.radians(dp.get("dutch", 0))
    drot = [0.0, 0.0, 0.0]; dpos = [0.0, 0.0, 0.0]
    if shake:
        drot = [math.radians(1.2*shake)*_noise(t, 1, 1.1), math.radians(0.8*shake)*_noise(t, 2, 0.9), math.radians(1.5*shake)*_noise(t, 3, 0.7)]
        dpos = [0.02*shake*_noise(t, 4, 1.3), 0, 0.02*shake*_noise(t, 5, 1.7)]
    for imp in dp.get("_impacts", []):     # impact shake
        dtt = t - imp
        if 0 <= dtt < 0.5:
            k = math.exp(-8*dtt)*math.sin(40*dtt); drot = [drot[0] + math.radians(1.5)*k, drot[1], drot[2] + math.radians(0.8)*k]
    rot0 = look_rot(pos, aim, rl)
    return dict(pos=add(pos, dpos), rot=[rot0[i]+drot[i] for i in range(3)], lens=lens_now, aim=aim,
                base_pos=list(pos), base_aim=list(aim), roll=rl, dpos=dpos, drot=drot)

def _padded(res, key, j):
    """odd-reflection padding: continues the path linearly past the shot edges (edge clamping
    would brake a moving camera to zero at the cut and create an artificial jolt)."""
    n = len(res)
    if 0 <= j < n: return res[j][key]
    if j < 0: a, b = res[0][key], res[min(n-1, -j)][key]
    else: a, b = res[n-1][key], res[max(0, 2*(n-1)-j)][key]
    return [2*a[i]-b[i] for i in range(3)]

def smooth_path(res, sigma, relative=False):
    """v4: gaussian smoothing of the camera BASE path and aim (before handheld/impact noise) so that
    subject trapezoid stops, path corners and base switches never reach the lens as a jolt.
    Endpoints are clamped (edge padding) so the framing of first/last frame is kept."""
    n = len(res)
    if n < 3 or sigma <= 0: return res
    R = int(3*sigma); w = [math.exp(-0.5*(k/sigma)**2) for k in range(-R, R+1)]; ws = sum(w)
    def sm(key):
        out = []
        for i in range(n):
            acc = [0.0, 0.0, 0.0]
            for k, wk in zip(range(-R, R+1), w):
                v = _padded(res, key, i+k)
                for j in range(3): acc[j] += wk*v[j]
            out.append([a/ws for a in acc])
        return out
    if relative:
        # camera rides / follows a fast subject: smoothing world positions would cut corners and leave the
        # camera metres behind. Smooth the camera-to-subject OFFSET instead, and the aim only lightly.
        for c in res: c["_off"] = [c["base_pos"][i]-c["base_aim"][i] for i in range(3)]
        O = sm("_off"); s0 = sigma; sigma = min(2.0, sigma)
        R2 = int(3*sigma); w2 = [math.exp(-0.5*(k/sigma)**2) for k in range(-R2, R2+1)]; ws2 = sum(w2)
        A = []
        for i in range(n):
            acc = [0.0, 0.0, 0.0]
            for k, wk in zip(range(-R2, R2+1), w2):
                v = _padded(res, "base_aim", i+k)
                for j in range(3): acc[j] += wk*v[j]
            A.append([a/ws2 for a in acc])
        P = [[A[i][j] + O[i][j] for j in range(3)] for i in range(n)]
        if any(c.get("_rigid") for c in res):
            # rigid mount / rider POV: the lens is bolted to the vehicle/head -> neither position nor aim is re-smoothed
            # (smoothing only the aim against an unsmoothed position created edge jolts: 末班车 SH29 regression)
            P = [c["base_pos"] for c in res]; A = [c["base_aim"] for c in res]
    else:
        P, A = sm("base_pos"), sm("base_aim")
    # Use the SAME edge continuation for focal length and spatial distance.
    # Clamping only focal length breaks constant framing at zoom shot edges.
    def lens_at(j):
        if 0 <= j < n: return res[j]["lens"]
        if j < 0: return 2*res[0]["lens"]-res[min(n-1, -j)]["lens"]
        return 2*res[-1]["lens"]-res[max(0, 2*(n-1)-j)]["lens"]
    L = [sum(lens_at(i+k)*wk for k, wk in zip(range(-R, R+1), w))/ws for i in range(n)]
    for i, c in enumerate(res):
        r0 = look_rot(P[i], A[i], c["roll"])
        c["base_pos"], c["base_aim"] = P[i], A[i]
        c["pos"] = add(P[i], c["dpos"]); c["rot"] = [r0[j]+c["drot"][j] for j in range(3)]; c["aim"] = A[i]; c["lens"] = L[i]
    return res

def motion_flags(res, fps, whip=False, rides=False, subj_acc=0.0, hull_ang_acc=0.0):
    """v4 QA: camera velocity continuity on the BASE path (noise excluded).
    - jolt: translational accel > 4 m/s^2 or angular accel > 300 deg/s^2 between frames
    - stall: camera moving (>35% of its peak) then stopped (<8% of peak) for >= 0.4 s mid-shot, then moving again
    - hard stop: speed drops from >35% peak to <8% within 4 frames before the last 10% of the shot."""
    n = len(res); flags = []
    if n < 6: return flags
    def ang(c):
        a, p = c["base_aim"], c["base_pos"]; dx, dy, dz = [a[i]-p[i] for i in range(3)]
        return math.degrees(math.atan2(dy, dx)), math.degrees(math.atan2(dz, math.hypot(dx, dy)))
    v = [math.dist(res[i+1]["base_pos"], res[i]["base_pos"])*fps for i in range(n-1)]
    av = []
    for i in range(n-1):
        (y0, p0), (y1, p1) = ang(res[i]), ang(res[i+1]); dyw = (y1-y0+180) % 360 - 180
        av.append(math.hypot(dyw, p1-p0)*fps)
    # v6: a lens bolted to a floating hull inherits the hull's pitch/roll/heave (physics, reported in vehicle_float):
    # the angular limit is raised by the hull's own angular acceleration and its rocking is not a "hard stop".
    for name, sp, acc_lim in (("平移", v, max(4.0, 1.2*subj_acc)), ("摇摄", av, 300.0 + 1.5*hull_ang_acc)):
        pk = max(sp)
        if pk < (0.15 if name == "平移" else 10.0): continue
        acc = [abs(sp[i+1]-sp[i])*fps for i in range(len(sp)-1)]
        j = max(range(len(acc)), key=lambda i: acc[i])
        if name == "平移" and rides: continue          # camera rides a vehicle: its acceleration IS the vehicle's (checked by physics)
        if acc[j] > acc_lim and not whip: flags.append(f"camera jolt: {name}加速度 {acc[j]:.1f} @f{j+1}")
        mov = [x > 0.35*pk for x in sp]; stop = [x < 0.08*pk for x in sp]
        k = 0
        while k < len(sp):
            if stop[k] and any(mov[:k]):
                k2 = k
                while k2 < len(sp) and stop[k2]: k2 += 1
                if (k2-k)/fps >= 0.4 and any(mov[k2:]): flags.append(f"camera stall: {name}在 {k/fps:.2f}-{k2/fps:.2f}s 停住后再启动"); break
                k = k2
            k += 1
        for i in range(len(sp)-4):
            if name == "摇摄" and hull_ang_acc > 0: break
            if i + 4 < 0.9*len(sp) and sp[i] > 0.35*pk and min(sp[i+1:i+5]) < 0.08*pk:
                flags.append(f"camera hard stop: {name}在 {i/fps:.2f}s 急停"); break
    return flags

def scene_ground(scene, qid, aim):
    return scene.sets.get("ground_z", {}).get(qid, 0.0)

MOVE_DOC = {
 "static/lock_off": "不动。默认。",
 "pan/tilt": "机位不动，镜头跟随主体转（base=lock 自动）。",
 "follow": "机位随主体平移，保持相对关系（跟拍、并行跟车）。可加 lag 0-0.9 模拟操作员延迟。",
 "push_in(amount)": "推近：意识到/逼近/决心。amount 0.1(察觉不到) - 0.6(强烈)。",
 "pull_out(amount)": "拉远：孤立/释放/揭示环境。",
 "orbit(deg)": "绕主体：关系变化、时间流逝、内心翻转。",
 "crane_up/crane_down(dz)": "升降：释放/压迫，揭示尺度。",
 "truck(dist)": "横移：并行观察，前景擦过产生速度感。",
 "dolly_zoom(amount)": "希区柯克变焦：眩晕、顿悟。慎用。",
 "whip(from)": "甩镜：从 from 快速甩到主体，0.2-0.3 s。",
 "handheld(amount)": "手持：0.2 呼吸感，0.5 紧张，1.0 失控。",
 "roll(deg)": "滚转/荷兰角渐变：失衡。",
}
