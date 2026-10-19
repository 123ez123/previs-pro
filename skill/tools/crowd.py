"""v7 crowd + traffic generators (idea adapted from scenario-labs/skills `scenario-blender-blockout` K.crowd/K.drive,
MIT, (c) 2026 Scenario Inc.; re-implemented for previs-pro: box+head grey extras, collision-aware via collide.py).

sets.json, per location:
  "crowd":   {"count": 10, "area": [x0, y0, x1, y1], "speed": [0.6, 1.3], "seed": 1, "height": [1.6, 1.85]}
  "traffic": [{"lane": [[x, y], ...], "count": 1, "speed": 8.0, "start": 2.0, "gap": 6.0, "kind": "car", "color": "#7f8790"}]
Extras GLIDE (no steps) around a clear elongated loop at constant speed (smooth turning, never still: no
near-duplicate frames). Every candidate path is rejected if, at any frame of its shots, it
  - enters a solid set prim (r = 0.35 m), a traffic lane corridor, or comes within 0.7 m of a hero / other extra,
  - crosses a camera -> subject sightline (keep-clear corridor 0.45 m) or comes within 0.8 m of a lens.
After 40 failed tries the extra is not placed (reported). Traffic cars drive the lane at constant speed; a car's
start is delayed in 0.5 s steps until no hero / extra comes within its footprint + 0.6 m.
"""
import math, random
import collide

def _seg_pt(a, b, p):
    ax, ay = a; bx, by = b; dx, dy = bx-ax, by-ay; L2 = dx*dx + dy*dy or 1e-9
    u = max(0.0, min(1.0, ((p[0]-ax)*dx + (p[1]-ay)*dy)/L2)); return math.hypot(ax + u*dx - p[0], ay + u*dy - p[1]), u

def _poly_at(pts, s):
    for i in range(len(pts)-1):
        a, b = pts[i], pts[i+1]; L = math.dist(a, b)
        if s <= L: u = s/L if L else 0; return [a[0] + (b[0]-a[0])*u, a[1] + (b[1]-a[1])*u], math.degrees(math.atan2(b[1]-a[1], b[0]-a[0])) - 90
        s -= L
    a, b = pts[-2], pts[-1]; return list(b), math.degrees(math.atan2(b[1]-a[1], b[0]-a[0])) - 90

def traffic_tracks(spec_list, nframes, fps, heroes, L=4.3, W=1.8):
    """heroes(f) -> [(x, y, radius)] ; returns [dict(name, kind, color, frames: {f: (x, y, yaw)}, start)]"""
    out = []
    for li, sp in enumerate(spec_list or []):
        pts = sp["lane"]; tot = sum(math.dist(pts[i], pts[i+1]) for i in range(len(pts)-1)); v = sp.get("speed", 8.0)
        for k in range(sp.get("count", 1)):
            t0 = sp.get("start", 0.0) + k*sp.get("gap", 6.0); ok = False
            for _ in range(40):
                fr = {}
                for f in range(nframes):
                    s = (f/fps - t0)*v
                    if 0 <= s <= tot: p, yaw = _poly_at(pts, s); fr[f] = (p[0], p[1], yaw)
                bad = False
                for f, (x, y, yaw) in fr.items():
                    for hx, hy, hr in heroes(f):
                        dx, dy = hx-x, hy-y; a = math.radians(-yaw); lx = dx*math.cos(a) - dy*math.sin(a); ly = dx*math.sin(a) + dy*math.cos(a)
                        if abs(lx) < W/2 + hr + 0.3 and abs(ly) < L/2 + hr + 0.3: bad = True; break
                    if bad: break
                if not bad: ok = True; break
                t0 += 0.5
            out.append(dict(name=f"traffic{li}_{k}", kind=sp.get("kind", "car"), color=sp.get("color", "#7f8790"), frames=fr if ok else {}, start=round(t0, 2), placed=ok, L=L, W=W))
    return out

def crowd_tracks(spec, solid, nframes, fps, heroes, sight, lanes, others_fn=None):
    """solid: collide.solid_prims list; heroes(f) -> [(x,y,radius)]; sight(f) -> [((cx,cy),(sx,sy))] active camera->subject
    segments at frame f; lanes: [(pts, half_width)]. returns list of extras dict(name, frames: [(x,y,yaw)], h, placed)"""
    if not spec: return []
    rg = random.Random(spec.get("seed", 1)); x0, y0, x1, y1 = spec["area"]; sp0, sp1 = spec.get("speed", [0.6, 1.3])
    h0, h1 = spec.get("height", [1.6, 1.85]); out = []; placed_paths = []
    def free(p, r=0.35):
        if any(collide.dist2d(o, p) < r for o in solid): return False
        return all(_seg_pt(pts[i], pts[i+1], p)[0] > hw + r for pts, hw in lanes for i in range(len(pts)-1))
    for e in range(spec.get("count", 8)):
        best = None
        for _try in range(40):
            # closed elongated loop (ellipse A x B): constant glide speed, smooth turning, never a dead stop
            c = [rg.uniform(x0, x1), rg.uniform(y0, y1)]; ang = rg.uniform(0, math.pi); A = rg.uniform(2.0, 4.5); B = rg.uniform(0.4, 0.9)
            ca, sa = math.cos(ang), math.sin(ang)
            def P(th): ex, ey = A*math.cos(th), B*math.sin(th); return [c[0] + ex*ca - ey*sa, c[1] + ex*sa + ey*ca]
            ring = [P(2*math.pi*k/36) for k in range(36)]
            if not all(x0 <= q[0] <= x1 and y0 <= q[1] <= y1 and free(q) for q in ring): continue
            v = rg.uniform(sp0, sp1); per = math.pi*(3*(A+B) - math.sqrt((3*A+B)*(A+3*B))); ph = rg.uniform(0, 2*math.pi)
            dirn = rg.choice((1, -1)); fr = []
            for f in range(nframes):
                th = ph + dirn*2*math.pi*v*(f/fps)/per; p = P(th); q = P(th + dirn*0.01)
                fr.append((p[0], p[1], math.degrees(math.atan2(q[1]-p[1], q[0]-p[0])) - 90))
            bad = False
            for f in range(0, nframes, 2):
                x, y, _ = fr[f]
                if any(math.hypot(x-hx, y-hy) < hr + 0.35 for hx, hy, hr in heroes(f)): bad = True; break
                if any(math.hypot(x-q[f][0], y-q[f][1]) < 0.7 for q in placed_paths): bad = True; break
                for c, s_ in sight(f):
                    if math.hypot(x-c[0], y-c[1]) < 0.8: bad = True; break
                    dd, u = _seg_pt(c, s_, (x, y))
                    if dd < 0.45 and u < 0.97: bad = True; break
                if bad: break
            if not bad: best = fr; break
        out.append(dict(name=f"extra{e:02d}", frames=best or [], h=rg.uniform(h0, h1), placed=best is not None))
        if best: placed_paths.append(best)
    return out
