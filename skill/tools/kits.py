"""v7 set-dressing kit + identity colours (ideas adapted from scenario-labs/skills `scenario-blender-blockout`, MIT,
(c) 2026 Scenario Inc. -- see skill/NOTICE). Pure python: kit prims in sets.json are EXPANDED into plain box / cyl
prims before anything else reads the set, so collision (collide.py), occlusion and camera checks see them for free.

Kit prim types (in locations.*.prims), all with "pos": [x, y] (ground at z=0 unless "z"), "facing": degrees
(front = local +y rotated by facing), "tier": "rough" | "shaped" (default shaped):
  building {size:[w,d,h], floors, color, roof:"flat"|"gable"}     stall {width, depth, color, awning}
  tree {height, kind:"broadleaf"|"conifer"}    lamp {height}    rock {size}
  parked_vehicle {kind:"car"|"van", color}   (marked front: headlights + grille; dark red rear)
"""
import math

PALETTE = ["#cc0d0d", "#0d2ed9", "#0d991f", "#e6b80a", "#8012c7", "#0abfcc"]   # red blue green yellow purple cyan
EXTRA_GREY = "#8c8c8c"
REAR_RED = "#5a1010"
NEUTRAL = ["#6b6b6b", "#7a756e", "#5f6670", "#857c70"]

def _rot(dx, dy, f):
    a = math.radians(f); return dx*math.cos(a) - dy*math.sin(a), dx*math.sin(a) + dy*math.cos(a)

def _mk(out, name, base, f, kind, off, size_or_r, color, z0=0.0, **kw):
    x, y = _rot(off[0], off[1], f); cx, cy = base[0] + x, base[1] + y
    if kind == "box":
        p = dict(type="box", name=name, center=[round(cx, 3), round(cy, 3), round(z0 + off[2], 3)], size=list(size_or_r), color=color, rot=[0, 0, f])
    else:
        r, h = size_or_r; p = dict(type="cyl", name=name, center=[round(cx, 3), round(cy, 3), round(z0 + off[2] + h/2, 3)], r=r, h=h, color=color)   # off z = base
    p.update(kw); p["kit"] = True; out.append(p); return p

def expand_prim(p, idx):
    t = p["type"]; n = p.get("name", f"{t}{idx}"); b = p["pos"]; f = p.get("facing", 0.0); z = p.get("z", 0.0)
    shaped = p.get("tier", "shaped") != "rough"; o = []
    if t == "building":
        w, d, h = p.get("size", [8, 6, 9]); c = p.get("color", NEUTRAL[idx % len(NEUTRAL)])
        _mk(o, n + "_mass", b, f, "box", (0, 0, h/2), (w, d, h), c, z)
        if shaped:
            fl = p.get("floors", max(1, int(h/3)))
            for k in range(fl):                                  # window band per floor on the front face (non-solid)
                _mk(o, f"{n}_win{k}", b, f, "box", (0, d/2 + 0.03, 3.0*k + 1.7), (w*0.8, 0.06, 1.0), "#3c4a58", z, solid=False)
            _mk(o, n + "_door", b, f, "box", (0, d/2 + 0.04, 1.1), (1.2, 0.08, 2.2), "#3a2a20", z, solid=False)
            if p.get("roof") == "gable": _mk(o, n + "_roof", b, f, "box", (0, 0, h + 0.6), (w + 0.4, d*0.6, 1.2), "#5a3a30", z)
    elif t == "stall":
        w, d = p.get("width", 2.6), p.get("depth", 1.8); c = p.get("color", "#9a7b55")
        _mk(o, n + "_counter", b, f, "box", (0, d*0.25, 0.45), (w, d*0.5, 0.9), c, z)
        if shaped:
            for sx in (-1, 1):
                for sy in (-1, 1): _mk(o, f"{n}_post{sx}{sy}", b, f, "box", (sx*(w/2 - 0.05), sy*(d/2 - 0.05), 1.15), (0.08, 0.08, 2.3), "#4a3a2a", z)
            _mk(o, n + "_awning", b, f, "box", (0, 0, 2.35), (w + 0.3, d + 0.3, 0.08), p.get("awning", "#b8a070"), z)
            _mk(o, n + "_goods", b, f, "box", (0, d*0.25, 0.97), (w*0.85, d*0.4, 0.14), p.get("goods", "#a8925a"), z, solid=False)
    elif t == "tree":
        h = p.get("height", 5.0)
        _mk(o, n + "_trunk", b, f, "cyl", (0, 0, 0), (0.15*h/5, h*0.45), "#5a4030", z)
        if p.get("kind") == "conifer":
            for k in range(3 if shaped else 1): _mk(o, f"{n}_crown{k}", b, f, "cyl", (0, 0, h*(0.35 + 0.2*k)), (h*(0.28 - 0.07*k), h*0.28), "#2f5a35", z, solid=False)
        else:
            _mk(o, n + "_crown", b, f, "box", (0, 0, h*0.68), (h*0.5, h*0.5, h*0.45), "#3f6a3a", z, solid=False)
            if shaped: _mk(o, n + "_crown2", b, f, "box", (0.15*h, -0.1*h, h*0.82), (h*0.33, h*0.33, h*0.3), "#4a7a42", z, solid=False)
    elif t == "lamp":
        h = p.get("height", 4.5)
        _mk(o, n + "_pole", b, f, "cyl", (0, 0, 0), (0.06, h), "#3a3a3a", z)
        if shaped: _mk(o, n + "_arm", b, f, "box", (0, 0.35, h - 0.05), (0.06, 0.7, 0.06), "#3a3a3a", z, solid=False)
        _mk(o, n + "_head", b, f, "box", (0, 0.65 if shaped else 0, h - 0.15), (0.3, 0.4, 0.15), "#fff0c0", z, emit=p.get("emit", 3.0), solid=False)
    elif t == "rock":
        s = p.get("size", 1.0)
        _mk(o, n + "_r", b, f, "box", (0, 0, s*0.35), (s, s*0.8, s*0.7), "#6e6a62", z)
        if shaped: _mk(o, n + "_r2", b, f + 25, "box", (s*0.3, s*0.2, s*0.25), (s*0.6, s*0.5, s*0.5), "#7a766c", z)
    elif t == "parked_vehicle":
        L, W, H = (4.3, 1.8, 1.45) if p.get("kind", "car") == "car" else (5.0, 2.0, 2.2)
        c = p.get("color", "#7f8790")
        _mk(o, n + "_body", b, f, "box", (0, 0, 0.25 + H*0.3), (W, L, H*0.6), c, z)
        _mk(o, n + "_cabin", b, f, "box", (0, -L*0.08, 0.25 + H*0.75), (W*0.92, L*0.5, H*0.4), "#a9b6c2", z)
        for sx in (-1, 1):
            _mk(o, f"{n}_hl{sx}", b, f, "box", (sx*W*0.32, L/2 + 0.02, 0.6), (0.35, 0.06, 0.18), "#fff6d0", z, emit=2.0, solid=False)
            _mk(o, f"{n}_tl{sx}", b, f, "box", (sx*W*0.34, -L/2 - 0.02, 0.65), (0.32, 0.06, 0.2), REAR_RED, z, solid=False)
        _mk(o, n + "_grille", b, f, "box", (0, L/2 + 0.03, 0.55), (W*0.35, 0.06, 0.2), "#1a1a1a", z, solid=False)
    else:
        return [p]
    for q in o:
        if p.get("wild"): q["wild"] = True
    return o

KIT_TYPES = ("building", "stall", "tree", "lamp", "rock", "parked_vehicle")

def expand(sets):
    """in place: kit prims -> box/cyl prims; returns {location: {kit_type: count}} for the hand-off sheet"""
    summ = {}
    for lid, L in sets.get("locations", {}).items():
        out = []
        for i, p in enumerate(L.get("prims", [])):
            if p.get("type") in KIT_TYPES:
                summ.setdefault(lid, {}).setdefault(p["type"], 0); summ[lid][p["type"]] += 1
                out += expand_prim(p, i)
            else: out.append(p)
        L["prims"] = out
    if not summ: return sets.get("_kit_summary", {})          # idempotent: already expanded
    sets["_kit_summary"] = summ
    return summ

def identity(sets, director=None):
    """v7 identity colours: every hero actor gets its own saturated colour (order: "hero": true first, then order of
    first appearance in the director's shots, then sets order) unless sets.json gives "color"; "extra": true actors
    are mid-grey. Returns the legend [(hex, entity, role)] and writes sets["_legend"]."""
    acts = sets.get("actors", {})
    order = [a for a, A in acts.items() if A.get("hero")]
    if director:
        for s in director.get("shots", []):
            for a in [str(s.get("subject", "")).split(".")[0]] + [x.get("actor") for x in s.get("actions", [])] + [x.get("char") for x in s.get("dialogue", [])]:
                if a in acts and a not in order: order.append(a)
    order += [a for a in acts if a not in order]
    legend = []; k = 0
    for a in order:
        A = acts[a]
        if A.get("extra"): A.setdefault("color", EXTRA_GREY); legend.append((A["color"], a, "群演/背景（灰）")); continue
        if "color" not in A: A["color"] = PALETTE[k % len(PALETTE)]; A["_auto_color"] = True
        legend.append((A["color"], a, "主角" if k == 0 else "角色")); k += 1
    for v, V in sets.get("vehicles", {}).items():
        V.setdefault("color", "#7f8790"); legend.append((V["color"], v, "车辆/船（前部有车灯+格栅/船头标记，尾部暗红）"))
    sets["_legend"] = legend
    return legend

COLOR_WORDS = {"#cc0d0d": "红", "#0d2ed9": "蓝", "#0d991f": "绿", "#e6b80a": "黄", "#8012c7": "紫", "#0abfcc": "青", EXTRA_GREY: "灰"}
def color_word(hexc):
    if hexc.lower() in COLOR_WORDS: return COLOR_WORDS[hexc.lower()]
    import colorsys
    r, g, b = (int(hexc.lstrip("#")[i:i+2], 16)/255 for i in (0, 2, 4)); h, l, s_ = colorsys.rgb_to_hls(r, g, b)
    if s_ < 0.2: return "白" if l > 0.8 else "黑" if l < 0.15 else "灰"
    names = [(0.04, "红"), (0.11, "橙"), (0.19, "黄"), (0.45, "绿"), (0.55, "青"), (0.72, "蓝"), (0.85, "紫"), (1.01, "红")]
    return next(n for t, n in names if h < t)

def loose_prim_warnings(sets, loc, points, near=2.0):
    """QA: a small upright standalone prim (h 0.9-2.1 m, footprint <= 0.7 m) near where figures stand reads as an
    extra person in video models. points = [(x, y)] sampled actor positions."""
    w = []
    for p in sets["locations"].get(loc, {}).get("prims", []):
        if p.get("kit") or p.get("solid") is False: continue
        if p["type"] == "box": fx, fy, h = p["size"][0], p["size"][1], p["size"][2]
        elif p["type"] == "cyl": fx = fy = 2*p["r"]; h = p["h"]
        else: continue
        if 0.9 <= h <= 2.1 and max(fx, fy) <= 0.7:
            c = p["center"]; dmin = min((math.hypot(c[0]-x, c[1]-y) for x, y in points), default=99)
            if dmin < near: w.append(f"loose prim '{p.get('name')}' ({fx:.2f}x{fy:.2f}x{h:.2f} m) {dmin:.1f} m from a figure: may read as an extra person")
    return w
