"""previs-pro v4 collision geometry + path planner (pure python, shared by motion.py, the Blender QA sweep and lint).
Static obstacles = every set prim of the sequence's location that stands between knee and head height
(floors, roads, curbs <= 0.35 m, ceilings / signs above 2.3 m are not obstacles for ground movers).
A prim may override with "solid": true/false.  Boxes may carry rot=[rx,ry,rz]; only rz is used for footprints.
plan(): straight segments are kept if clear; otherwise A* on a grid inflated by the mover radius, then
line-of-sight string pulling and corner rounding -> smooth collision-free polyline.  Reports every reroute."""
import math, heapq

def prims_of(sets, loc):
    ps = sets["locations"].get(loc, {}).get("prims", []) if loc else []
    if any(p.get("type") not in ("box", "cyl", "sph") for p in ps):      # v7 kit prims (stall/tree/...) -> box/cyl, in place
        import kits; kits.expand(sets)
    return sets["locations"].get(loc, {}).get("prims", []) if loc else []

def solid_prims(sets, loc, zlo=0.35, zhi=2.3, include_wild=True):
    out = []
    for i, p in enumerate(prims_of(sets, loc)):
        name = f'{loc}_{p.get("name", "p%d" % i)}'
        if p["type"] == "box":
            cz, sz = p["center"][2], p["size"][2]
        else:
            cz, sz = p["center"][2], p["h"] if p.get("axis", "z") == "z" else 2*p["r"]
        bot, top = cz - sz/2, cz + sz/2
        solid = p.get("solid")
        if solid is None: solid = top > zlo and bot < zhi
        if not solid or (p.get("wild") and not include_wild): continue
        seat = p.get("seat", any(k in name for k in ("chair", "sofa", "bed", "bench", "stool")) and top < 1.3)
        out.append(dict(name=name, p=p, bot=bot, top=top, seat=seat))
    return out

def _local(p, q):
    """q in prim-local XY (box) coordinates."""
    c = p["center"]; rz = math.radians((p.get("rot") or [0, 0, 0])[2])
    dx, dy = q[0]-c[0], q[1]-c[1]
    return dx*math.cos(-rz) - dy*math.sin(-rz), dx*math.sin(-rz) + dy*math.cos(-rz)

def dist2d(o, q):
    """signed-ish distance from point q to prim footprint (<=0 inside)."""
    p = o["p"]
    if p["type"] == "box":
        lx, ly = _local(p, q); hx, hy = p["size"][0]/2, p["size"][1]/2
        ox, oy = abs(lx)-hx, abs(ly)-hy
        if ox <= 0 and oy <= 0: return max(ox, oy)
        return math.hypot(max(ox, 0), max(oy, 0))
    r = p["r"]; return math.hypot(q[0]-p["center"][0], q[1]-p["center"][1]) - r

def inside3d(o, q, margin=0.0):
    p = o["p"]
    if p["type"] == "box":
        lx, ly = _local(p, q); s = p["size"]
        return abs(lx) < s[0]/2 - margin and abs(ly) < s[1]/2 - margin and o["bot"] + margin < q[2] < o["top"] - margin
    return dist2d(o, q) < -margin and o["bot"] < q[2] < o["top"]

def hits_circle(obs, q, r, z0=0.0, z1=1.8, ignore=()):
    for o in obs:
        if o["name"] in ignore or o["top"] < z0 + 0.36 or o["bot"] > z1: continue
        if dist2d(o, q) < r: return o["name"]
    return None

def footprint_pts(pos, yaw_deg, L, W, step=0.5):
    """sample points on a vehicle footprint rectangle (perimeter + centre line)."""
    yaw = math.radians(yaw_deg); out = []
    nx, ny = max(2, int(W/step)+1), max(2, int(L/step)+1)
    for i in range(nx):
        for j in range(ny):
            if 0 < i < nx-1 and 0 < j < ny-1 and i != nx//2: continue
            lx = -W/2 + W*i/(nx-1); ly = -L/2 + L*j/(ny-1)
            out.append([pos[0] + lx*math.cos(yaw) - ly*math.sin(yaw), pos[1] + lx*math.sin(yaw) + ly*math.cos(yaw)])
    return out

def seg_clear(obs, a, b, r, ignore=(), z1=1.8):
    n = max(2, int(math.dist(a, b)/0.1)+1)
    for k in range(n):
        u = k/(n-1); q = [a[0]+(b[0]-a[0])*u, a[1]+(b[1]-a[1])*u]
        h = hits_circle(obs, q, r, z1=z1, ignore=ignore)
        if h: return h
    return None

def _astar(obs, a, b, r, ignore, z1, cell):
    xs = [a[0], b[0]]; ys = [a[1], b[1]]; m = 12 + math.dist(a, b)*0.25
    x0, y0 = min(xs)-m, min(ys)-m; nx, ny = int((max(xs)+m-x0)/cell)+1, int((max(ys)+m-y0)/cell)+1
    if nx*ny > 400000:
        cell *= math.sqrt(nx*ny/400000); nx, ny = int((max(xs)+m-x0)/cell)+1, int((max(ys)+m-y0)/cell)+1
    near = [o for o in obs if o["name"] not in ignore and o["top"] >= 0.36 and o["bot"] <= z1]
    blocked = {}
    def free(i, j):
        k = (i, j)
        if k not in blocked:
            q = [x0+i*cell, y0+j*cell]; blocked[k] = hits_circle(near, q, r + 0.05, z1=z1) is None
        return blocked[k]
    s = (round((a[0]-x0)/cell), round((a[1]-y0)/cell)); g = (round((b[0]-x0)/cell), round((b[1]-y0)/cell))
    openl = [(0, s)]; came = {s: None}; cost = {s: 0}
    nb = [(1,0,1),(-1,0,1),(0,1,1),(0,-1,1),(1,1,1.414),(1,-1,1.414),(-1,1,1.414),(-1,-1,1.414)]
    while openl:
        _, c = heapq.heappop(openl)
        if c == g: break
        for di, dj, w in nb:
            n = (c[0]+di, c[1]+dj)
            if not (0 <= n[0] < nx and 0 <= n[1] < ny): continue
            if n != g and not free(*n): continue
            nc = cost[c] + w
            if n not in cost or nc < cost[n]:
                cost[n] = nc; came[n] = c; heapq.heappush(openl, (nc + math.dist(n, g), n))
    if g not in came: return None
    path = []; c = g
    while c is not None: path.append([x0+c[0]*cell, y0+c[1]*cell]); c = came[c]
    path = path[::-1]; path[0] = list(a); path[-1] = list(b)
    return path

def _pull(obs, pts, r, ignore, z1):
    out = [pts[0]]; i = 0
    while i < len(pts)-1:
        j = len(pts)-1
        while j > i+1 and seg_clear(obs, pts[i], pts[j], r, ignore, z1): j -= 1
        if j > i+1 or not seg_clear(obs, pts[i], pts[j], r, ignore, z1):
            # longest clear jump from i
            j2 = i+1
            for k in range(len(pts)-1, i, -1):
                if not seg_clear(obs, pts[i], pts[k], r, ignore, z1): j2 = k; break
            j = j2
        out.append(pts[j]); i = j
    return out

def round_corners(obs, pts, r, ignore, z1, rad=0.6, n=4):
    """replace sharp corners by short arcs (quadratic bezier) when clear -> continuous heading."""
    if len(pts) < 3: return pts
    out = [pts[0]]
    for k in range(1, len(pts)-1):
        a, b, c = out[-1], pts[k], pts[k+1]
        la, lc = math.dist(a, b), math.dist(b, c); rr = min(rad, la*0.45, lc*0.45)
        if rr < 0.05: out.append(b); continue
        p0 = [b[0]+(a[0]-b[0])*rr/la, b[1]+(a[1]-b[1])*rr/la]; p2 = [b[0]+(c[0]-b[0])*rr/lc, b[1]+(c[1]-b[1])*rr/lc]
        arc = [[(1-u)**2*p0[0]+2*(1-u)*u*b[0]+u*u*p2[0], (1-u)**2*p0[1]+2*(1-u)*u*b[1]+u*u*p2[1]] for u in [i/n for i in range(n+1)]]
        if all(hits_circle(obs, q, r, z1=z1, ignore=ignore) is None for q in arc): out.extend(arc)
        else: out.append(b)
    out.append(pts[-1]); return out

def plan(obs, path, r, z1=1.8, cell=0.2, log=None, tag=""):
    """path: [start, wp1, ...] 2D. Returns collision-free polyline (or the original + a log entry if impossible)."""
    # obstacles that contain the start or end (sitting at a chair, parked inside a garage) are ignored for this move
    ig = set()
    for o in obs:
        if o["top"] >= 0.36 and o["bot"] <= z1 and (dist2d(o, path[0]) < r or dist2d(o, path[-1]) < r):
            if o["top"] < 1.3: ig.add(o["name"])           # seat / table the mover starts or ends at
            elif log is not None: log.append(f"{tag}: 起点或终点在实体 {o['name']} 内部（A 级：搭景或走位错误，必须修）")
    out = [list(path[0])]; changed = False
    for a, b in zip(path[:-1], path[1:]):
        h = seg_clear(obs, a, b, r, ig, z1)
        if not h: out.append(list(b)); continue
        sub = _astar(obs, a, b, r, ig, z1, cell)
        if not sub:
            if log is not None: log.append(f"{tag}: 路径穿过 {h}，且无法绕行（需改 blocking）")
            out.append(list(b)); continue
        sub = _pull(obs, sub, r, ig, z1); out.extend(sub[1:]); changed = True
        if log is not None: log.append(f"{tag}: 直线穿过 {h} → 自动绕行 {len(sub)-2} 个转点")
    if changed: out = round_corners(obs, out, r, ig, z1)
    return out

def sweep_entities(SC, timing, every=1):
    """v4 QA: per-frame intersection sweep of every animated actor / vehicle against static set geometry,
    vehicles against vehicles. Returns list of dicts {shot, t, ent, hit, kind}."""
    out = []; fps = timing["fps"]
    for s in timing["shots"]:
        q = s["seq"]; ents = SC.seqs[q]; obs = SC.obstacles(q)
        allp = collide_all = solid_prims(SC.sets, SC.loc.get(q), zlo=-1e9, zhi=1e9)
        for k in range(0, s["frames"], every):
            t = s["start"] + k/fps
            for n, e in ents.items():
                if e["kind"] == "vehicle":
                    p, y, _ = SC.vehicle_state(q, n, t)
                    p2 = SC.vehicle_state(q, n, t + 0.05)[0]
                    if math.dist(p, p2) < 1e-4 and k > 0: continue          # parked: checked once
                    L, W, Hh = SC.sets["vehicles"][n]["size"]
                    for fp in footprint_pts(p, y, L, W):
                        h = hits_circle(obs, fp, 0.0, z0=p[2], z1=p[2] + Hh)
                        if h: out.append(dict(shot=s["id"], t=round(t, 2), ent=n, hit=h, kind="vehicle-set")); break
                elif e["kind"] == "actor":
                    att = e["attach"].at(t)
                    if att and att[0] == "veh": continue
                    st = SC.actor_state(q, n, t); moving = e["gait"].at(t) is not None
                    r = 0.18*st["H"]/1.75
                    # still actors may touch furniture they sit at/lean on; walls/tall furniture always count
                    o_ = [o for o in obs if (moving and not o.get("seat")) or o["top"] > 1.5]
                    h = hits_circle(o_, st["root"][:2], r, z0=st["root"][2], z1=st["root"][2] + st["H"])
                    if h: out.append(dict(shot=s["id"], t=round(t, 2), ent=n, hit=h, kind="actor-set"))
    return out

def summarize(hits):
    agg = {}
    for h in hits:
        k = (h["shot"], h["ent"], h["hit"]); a = agg.setdefault(k, [h["t"], h["t"], 0]); a[1] = h["t"]; a[2] += 1
    return [dict(shot=k[0], ent=k[1], hit=k[2], t0=v[0], t1=v[1], frames=v[2]) for k, v in agg.items()]
