"""previs-pro Blender builder (headless bpy, or paste into BlenderMCP execute_blender_code).
blender -b --factory-startup --python previs_blender.py -- PROJECT OUT MODE [--res 1280x720] [--shots SH01,SH02] [--samples 8]
MODE: check   = build + bake + camera solve + frame-aim/occlusion/speed checks (+ automatic distance/azimuth fixes) -> OUT/qa_report.json
      contact = check + render first/mid/last stills per shot -> OUT/stills/
      final   = check + render every frame per shot -> OUT/frames/<SHOT>/####.png
Everything (sets, actors, props, doors, vehicles, cameras) is generated from the project JSON; nothing is placed by hand.
"""
import bpy, mathutils, sys, os, json, math, time, copy
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mathutils import Vector, Euler, Matrix
from bpy_extras.object_utils import world_to_camera_view
import motion, cammoves, camera_contract, proxy_hands, story_events, proxy_geometry
from motion import rig_dims

argv = sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else []
P, OUT, MODE = argv[0], argv[1], argv[2]
opt = {argv[i][2:]: argv[i+1] for i in range(3, len(argv)-1) if argv[i].startswith("--")}
RES = [int(x) for x in opt.get("res", "1280x720").split("x")]
ONLY = set(opt["shots"].split(",")) if "shots" in opt else None
os.makedirs(OUT, exist_ok=True)
_progress_started = time.monotonic()
_progress_stage = None
_progress_stage_started = _progress_started
_progress_last_write = -math.inf
_progress_render_context = None

def progress(stage, current, total, unit="items", detail="", force=False, status="running"):
    """阶段内进度；只观察执行状态，不参与运动、构图或验收判定。"""
    global _progress_stage, _progress_stage_started, _progress_last_write
    now = time.monotonic()
    changed = stage != _progress_stage
    if changed:
        _progress_stage = stage
        _progress_stage_started = now
    # 烘焙/渲染可能逐帧调用，但磁盘与终端最多每5秒更新一次；阶段切换和完成立即写。
    if not (force or changed or current == total or now - _progress_last_write >= 5.0):
        return
    payload = dict(stage=stage, current=current, total=total, unit=unit, scope="stage",
                   mode=MODE, detail=detail, status=status,
                   elapsed_s=round(now - _progress_started, 2),
                   stage_elapsed_s=round(now - _progress_stage_started, 2),
                   updated_at=time.time())
    target = os.path.join(OUT, "progress.json")
    # 原子替换，防止外部观看窗口读到半份JSON。
    try:
        with open(target + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False)
        os.replace(target + ".tmp", target)
    except OSError as exc:
        print("PROGRESS warning:", exc, file=sys.stderr, flush=True)
    _progress_last_write = now
    print(f"PROGRESS [{stage}] {current}/{total} {unit} (stage only) {detail}", flush=True)

def _render_progress_update(scene, *args):
    """Blender渲染回调仅报告实际处理的帧号，不插帧、不改渲染参数。"""
    if _progress_render_context is None:
        return
    ctx = _progress_render_context
    current = ctx["current"]
    if ctx.get("first_frame") is not None:
        current += max(0, min(ctx["frames"], scene.frame_current - ctx["first_frame"] + 1))
    progress(ctx["stage"], current, ctx["total"], ctx["unit"],
             f'{ctx["detail"]}; frame {scene.frame_current}')

def render_with_progress(stage, current, total, unit, detail, first_frame=None, frames=0, **kwargs):
    """原渲染调用不变；临时上下文让回调知道当前是哪一阶段、哪一镜。"""
    global _progress_render_context
    _progress_render_context = dict(stage=stage, current=current, total=total, unit=unit,
                                    detail=detail, first_frame=first_frame, frames=frames)
    progress(stage, current, total, unit, detail, force=True)
    try:
        return bpy.ops.render.render(**kwargs)
    finally:
        _progress_render_context = None

progress("build", 0, 4, "groups", "load project and compile motion")
J = lambda n: json.load(open(os.path.join(P, n)))
sets, blk, director, dpl, timing = J("sets.json"), J("blocking.json"), J("director.json"), J("dp.json"), J("timing.json")
DP = {d["id"]: d for d in dpl["shots"]}; DIR = {s["id"]: s for s in director["shots"]}
_agent_path = os.path.join(P, "agent_contract.json")
CAPTURE_CAMERA_TRACE = bool(json.load(open(_agent_path, encoding="utf-8-sig")).get("capture_camera_trace")) if os.path.isfile(_agent_path) else False
CAM_RAW = {}
for _d in DP.values():
    _errors = camera_contract.validate(_d)
    if _errors: raise ValueError(str(_d.get("id")) + ": " + "; ".join(_errors))
import kits, crowd as crowdmod           # v7 (ideas from scenario-labs scenario-blender-blockout, MIT; see skill/NOTICE)
KIT_SUMMARY = kits.expand(sets); LEGEND = kits.identity(sets, director)
FPS = timing["fps"]
starts = {s["id"]: (s["seq"], s["start"]) for s in timing["shots"]}
SC = motion.Scene(sets, blk, starts)
SC.talk = [(s["seq"], l["char"], s["start"] + l["at"], s["start"] + l["at"] + l["dur"]) for s in timing["shots"] for l in s["lines"]]   # v5 speaking life

# ------------------------------------------------------------------ scene setup
bpy.ops.wm.read_factory_settings(use_empty=True)
scn = bpy.context.scene
bpy.app.handlers.render_post.append(_render_progress_update)
scn.render.fps = FPS; scn.render.resolution_x, scn.render.resolution_y = RES; scn.render.resolution_percentage = 100
if opt.get("engine","eevee") == "workbench":
    scn.render.engine = "BLENDER_WORKBENCH"; sh = scn.display.shading
    sh.light = "STUDIO"; sh.color_type = "MATERIAL"; sh.show_shadows = True; sh.show_cavity = True
    scn.display.render_aa = "8"
    scn.view_settings.exposure = float(opt.get("exposure", sets.get("previs_exposure", 0.6)))   # v4: readability over mood in greybox
else:
    scn.render.engine = "BLENDER_EEVEE"
try: scn.eevee.taa_render_samples = int(opt.get("samples", 8))
except Exception: pass
scn.view_settings.view_transform = "Standard"
world = bpy.data.worlds.new("W"); scn.world = world; world.use_nodes = True
MATS = {}
def mat(hexc, emit=0.0):
    key = (hexc, emit)
    if key in MATS: return MATS[key]
    h = hexc.lstrip("#"); c = tuple(int(h[i:i+2], 16)/255 for i in (0, 2, 4))
    c = tuple(x**2.2 for x in c)
    m = bpy.data.materials.new(hexc); m.use_nodes = True; b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*c, 1); b.inputs["Roughness"].default_value = 0.75
    if emit:
        b.inputs["Emission Color"].default_value = (*c, 1); b.inputs["Emission Strength"].default_value = emit
    m.diffuse_color = (*c, 1); MATS[key] = m; return m

def mat_alpha(hexc, alpha, name=None):
    """v6 translucent material (water, foam, spray) for Workbench (diffuse alpha) and EEVEE (principled alpha, blended)."""
    m = mat(hexc).copy(); m.name = name or f"{hexc}_a{alpha}"
    b = m.node_tree.nodes["Principled BSDF"]; b.inputs["Alpha"].default_value = alpha; b.inputs["Roughness"].default_value = 0.25
    c = m.diffuse_color; m.diffuse_color = (c[0], c[1], c[2], alpha)
    for attr, val in (("surface_render_method", "BLENDED"), ("blend_method", "BLEND")):
        try: setattr(m, attr, val)
        except Exception: pass
    try: m.use_backface_culling = False
    except Exception: pass
    return m
TRANSP = set()        # v6: names of non-solid, see-through objects (water surface, swash sheet, foam, crests, VFX props)
def mesh_obj(name, verts, faces, m, parent=None):
    me = bpy.data.meshes.new(name); me.from_pydata([tuple(v) for v in verts], [], [tuple(f) for f in faces]); me.update()
    o = bpy.data.objects.new(name, me); scn.collection.objects.link(o); o.data.materials.append(m)
    if parent: o.parent = parent
    return o
def box(name, center, size, color, parent=None, emit=0.0, rot=None):
    bpy.ops.mesh.primitive_cube_add(size=1, location=center)
    o = bpy.context.object; o.name = name; o.scale = size
    if rot: o.rotation_euler = [math.radians(r) for r in rot]
    o.data.materials.append(mat(color, emit))
    if parent: o.parent = parent
    return o
def cyl(name, center, r, h, color, parent=None, axis="z", emit=0.0, verts=16):
    bpy.ops.mesh.primitive_cylinder_add(vertices=verts, radius=r, depth=h, location=center)
    o = bpy.context.object; o.name = name
    if axis == "x": o.rotation_euler = (0, math.pi/2, 0)
    if axis == "y": o.rotation_euler = (math.pi/2, 0, 0)
    o.data.materials.append(mat(color, emit))
    if parent: o.parent = parent
    return o
def sph(name, center, r, color, parent=None):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=8, radius=r, location=center)
    o = bpy.context.object; o.name = name; o.data.materials.append(mat(color))
    if parent: o.parent = parent
    return o
def empty(name, loc=(0,0,0), parent=None):
    o = bpy.data.objects.new(name, None); scn.collection.objects.link(o); o.location = loc
    if parent: o.parent = parent
    o.empty_display_size = 0.05; return o

# sets
WILD = set()          # 'wild walls': set pieces the camera may remove per shot (like a real studio set)
for lid, L in sets["locations"].items():
    for i, p in enumerate(L["prims"]):
        n = f'{lid}_{p.get("name", "p%d" % i)}'
        if p["type"] == "box": o = box(n, p["center"], p["size"], p.get("color", "#8a8a8a"), emit=p.get("emit", 0), rot=p.get("rot"))
        elif p["type"] == "cyl": o = cyl(n, p["center"], p["r"], p["h"], p.get("color", "#8a8a8a"), axis=p.get("axis", "z"), emit=p.get("emit", 0))
        if p.get("wild"): WILD.add(o.name)
        # v6.1 environment life layer: a naked flame is never still (candle / fire / torch prims, or "flicker": true):
        # scale + sway noise keyed every frame (Workbench ignores lights, so the flame body itself carries it)
        if p.get("flicker", any(k in p.get("name", "").lower() for k in ("flame", "candle", "fire", "torch"))) and p.get("flicker") is not False:
            _ge = max(x["gend"] for x in timing["shots"]); _b = tuple(o.scale); _l = tuple(o.location)
            for _f in range(0, _ge + 1):
                _t = _f/FPS; _n = lambda sd, fr: sum(math.sin(2*math.pi*fr*m*_t + sd*m*1.3)/m for m in (1, 2.7, 5.3))/1.7
                o.scale = (_b[0]*(1 + 0.18*_n(1, 3.1)), _b[1]*(1 + 0.18*_n(2, 2.9)), _b[2]*(1 + 0.3*_n(3, 4.3)))
                o.location = (_l[0] + 0.004*_n(4, 1.7), _l[1] + 0.004*_n(5, 1.9), _l[2])
                o.keyframe_insert("scale", frame=_f); o.keyframe_insert("location", frame=_f)
    # v4.1 catch-all ground: a set only builds what the script names, so a camera looking past the last prim (a rider
    # POV at the end of a 30 m alley, 末班车 SH29) saw empty world colour. Every location gets a large plain ground
    # just below its lowest prim (render-only; not a collision solid). Opt out: sets.auto_ground = false.
    bx = [p for p in L["prims"] if p["type"] == "box"]
    if bx and sets.get("auto_ground", True):
        x0 = min(p["center"][0]-p["size"][0]/2 for p in bx); x1 = max(p["center"][0]+p["size"][0]/2 for p in bx)
        y0 = min(p["center"][1]-p["size"][1]/2 for p in bx); y1 = max(p["center"][1]+p["size"][1]/2 for p in bx)
        z0 = min(p["center"][2]-p["size"][2]/2 for p in bx)
        wl = L.get("water")
        if wl:
            # v6 (T10 r2): on a water location the dark street-ground default showed as a black band past the sand
            # and would sit inside the sea. Land-side only, coloured like the largest land prim.
            big = max(bx, key=lambda p: p["size"][0]*p["size"][1]); gc = L.get("ground_color", sets.get("ground_color", big.get("color", "#8a8a8a")))
            sh_ = wl.get("shore")
            if sh_:
                ax = 1 if sh_.get("axis", "y") == "y" else 0; ln = sh_.get("line", 0.0); ld_ = sh_.get("land", 1)
                lo = [x0-300, y0-300]; hi = [x1+300, y1+300]
                if ld_ > 0: lo[ax] = ln + 0.5
                else: hi[ax] = ln - 0.5
                box(f"{lid}_auto_ground", [(lo[0]+hi[0])/2, (lo[1]+hi[1])/2, z0-0.08], [hi[0]-lo[0], hi[1]-lo[1], 0.04], gc)
        else:
            box(f"{lid}_auto_ground", [(x0+x1)/2, (y0+y1)/2, z0-0.08], [x1-x0+600, y1-y0+600, 0.04], sets.get("ground_color", "#2a2c31"))
    for j, l in enumerate(L.get("lights", [])):
        ld = bpy.data.lights.new(f"{lid}_L{j}", l["type"].upper()); ld.energy = l["energy"]
        h = l.get("color", "#ffffff").lstrip("#"); ld.color = tuple(int(h[k:k+2], 16)/255 for k in (0, 2, 4))
        if l["type"] == "area": ld.size = l.get("size", 2)
        if l["type"] == "spot": ld.spot_size = math.radians(l.get("spot", 60))
        lo = bpy.data.objects.new(f"{lid}_L{j}", ld); scn.collection.objects.link(lo); lo.location = l.get("pos", [0, 0, 10])
        if "rot" in l: lo.rotation_euler = [math.radians(r) for r in l["rot"]]
bg = world.node_tree.nodes["Background"]; bg.inputs[1].default_value = sets.get("world_strength", 0.6)
wc = sets.get("world_color", "#1d2433").lstrip("#"); bg.inputs[0].default_value = (*[(int(wc[k:k+2], 16)/255)**2.2 for k in (0, 2, 4)], 1)
# v6: Workbench ignores world nodes and drew every sky as the factory grey (0.05). The render now uses the SAME world
# colour as EEVEE (world.color; Workbench's studio light stays camera-relative = always readable, no GPU needed),
# so contact sheets and the final render share one look. sets.sky_color overrides for day exteriors.
_sk = sets.get("sky_color", sets.get("world_color", "#1d2433")).lstrip("#")
world.color = tuple((int(_sk[k:k+2], 16)/255)**2.2 for k in (0, 2, 4))

progress("build", 1, 4, "groups", "sets and lights", force=True)
# ------------------------------------------------------------------ v6 water (location element; see motion.Water)
WATER = {}            # lid -> dict(objs..., W=motion.Water)
def _gn_swell(name, W, clock, drift=None):
    """geometry-nodes displacement = motion.Water.h(x, y, t) - level (two travelling sines x shore damping)."""
    nt = bpy.data.node_groups.new(name, "GeometryNodeTree")
    nt.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    nt.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    N, Lk = nt.nodes, nt.links
    gi = N.new("NodeGroupInput"); go = N.new("NodeGroupOutput"); sp = N.new("GeometryNodeSetPosition")
    pos = N.new("GeometryNodeInputPosition"); sx = N.new("ShaderNodeSeparateXYZ"); Lk.new(pos.outputs[0], sx.inputs[0])
    oi = N.new("GeometryNodeObjectInfo"); oi.inputs[0].default_value = clock
    st = N.new("ShaderNodeSeparateXYZ"); Lk.new(oi.outputs["Location"], st.inputs[0])
    def M(op, a, b=None):
        n = N.new("ShaderNodeMath"); n.operation = op
        for i, v in enumerate((a, b)):
            if v is None: continue
            if isinstance(v, (int, float)): n.inputs[i].default_value = float(v)
            else: Lk.new(v, n.inputs[i])
        return n.outputs[0]
    x, y, T = sx.outputs[0], sx.outputs[1], st.outputs[0]
    if drift:      # v6 surface flecks slide with the wind (world-fixed texture that reads motion; T10 final SH08)
        dxo, dyo = M("MULTIPLY", T, drift[0]), M("MULTIPLY", T, drift[1]); x, y = M("ADD", x, dxo), M("ADD", y, dyo)
    def wave(k, d, w, A, ph):
        arg = M("SUBTRACT", M("ADD", M("MULTIPLY", x, k*d[0]), M("MULTIPLY", y, k*d[1])), M("MULTIPLY", T, w))
        return M("MULTIPLY", M("SINE", M("ADD", arg, ph)), A)
    s_ = M("ADD", wave(W.k1, W.d1, W.w1, W.A, 0.0), wave(W.k2, W.d2, W.w2, W.A2, 1.3))
    if W.shore:
        coord = y if W.axis == 1 else x
        sd = M("MULTIPLY", M("SUBTRACT", coord, W.line), -W.land)            # seaward distance
        dmp = M("MINIMUM", M("MAXIMUM", M("ADD", M("MULTIPLY", sd, 0.75/8.0), 0.25), 0.25), 1.0)
        s_ = M("MULTIPLY", s_, dmp)
    cb = N.new("ShaderNodeCombineXYZ"); Lk.new(s_, cb.inputs[2])
    if drift: Lk.new(dxo, cb.inputs[0]); Lk.new(dyo, cb.inputs[1])
    Lk.new(gi.outputs[0], sp.inputs["Geometry"]); Lk.new(cb.outputs[0], sp.inputs["Offset"]); Lk.new(sp.outputs[0], go.inputs[0])
    return nt
def _gn_add_crest(nt, ctl, sig, Wr):
    """v6 (T10 r3): the crest is part of the SEA SURFACE (GN displacement) instead of a separate ridge mesh, whose flat
    submerged footprint read as a pale rectangle in wide shots. ctl: location = crest centre (z = hz-0.05),
    rotation z = ridge heading, scale z = H + 0.05 (scale z <= 0.05 -> no crest)."""
    N, Lk = nt.nodes, nt.links
    cb = next(n for n in N if n.bl_idname == "ShaderNodeCombineXYZ"); old = cb.inputs[2].links[0].from_socket
    sx = next(n for n in N if n.bl_idname == "ShaderNodeSeparateXYZ" and n.inputs[0].links and n.inputs[0].links[0].from_node.bl_idname == "GeometryNodeInputPosition")
    oi = N.new("GeometryNodeObjectInfo"); oi.inputs[0].default_value = ctl
    lo = N.new("ShaderNodeSeparateXYZ"); Lk.new(oi.outputs["Location"], lo.inputs[0])
    ro = N.new("ShaderNodeSeparateXYZ"); Lk.new(oi.outputs["Rotation"], ro.inputs[0])
    sc = N.new("ShaderNodeSeparateXYZ"); Lk.new(oi.outputs["Scale"], sc.inputs[0])
    def M(op, a, b=None):
        n = N.new("ShaderNodeMath"); n.operation = op
        for i, v in enumerate((a, b)):
            if v is None: continue
            if isinstance(v, (int, float)): n.inputs[i].default_value = float(v)
            else: Lk.new(v, n.inputs[i])
        return n.outputs[0]
    dx = M("SUBTRACT", sx.outputs[0], lo.outputs[0]); dy = M("SUBTRACT", sx.outputs[1], lo.outputs[1])
    c_, s_ = M("COSINE", ro.outputs[2]), M("SINE", ro.outputs[2])
    lx = M("ADD", M("MULTIPLY", c_, dx), M("MULTIPLY", s_, dy)); ly = M("SUBTRACT", M("MULTIPLY", c_, dy), M("MULTIPLY", s_, dx))
    g = M("EXPONENT", M("MULTIPLY", M("MULTIPLY", ly, ly), -0.5/(sig*sig)))
    tt = M("MINIMUM", M("MAXIMUM", M("MULTIPLY", M("SUBTRACT", M("ABSOLUTE", lx), Wr/2), 0.5), 0.0), 1.0)
    cs = M("COSINE", M("MULTIPLY", tt, math.pi/2)); tp = M("MULTIPLY", cs, cs)
    H = M("MAXIMUM", M("SUBTRACT", sc.outputs[2], 0.05), 0.0)
    Lk.new(M("ADD", old, M("MULTIPLY", M("MULTIPLY", g, tp), H)), cb.inputs[2])
def _grid(name, x0, y0, x1, y1, z, step, m):
    nx = max(2, int(math.ceil((x1-x0)/step))+1); ny = max(2, int(math.ceil((y1-y0)/step))+1)
    vs = [(x0 + (x1-x0)*i/(nx-1), y0 + (y1-y0)*j/(ny-1), z) for j in range(ny) for i in range(nx)]
    fs = [(j*nx+i, j*nx+i+1, (j+1)*nx+i+1, (j+1)*nx+i) for j in range(ny-1) for i in range(nx-1)]
    return mesh_obj(name, vs, fs, m)
for lid, L in sets["locations"].items():
    ws = L.get("water")
    if not ws: continue
    W = motion.Water(ws); ar = ws.get("area", [-200, -200, 200, 200]); x0, y0, x1, y1 = ar
    if W.shore:            # the sea stops at the shoreline; the land side belongs to the set prims (sand)
        if W.axis == 1:
            if W.land > 0: y1 = min(y1, W.line)
            else: y0 = max(y0, W.line)
        else:
            if W.land > 0: x1 = min(x1, W.line)
            else: x0 = max(x0, W.line)
    # dense (displaced) grid only where the action is: bbox of every entity of this location's sequences +/- 45 m
    xs, ys = [], []
    for q_ in blk["sequences"]:
        if q_.get("location") != lid: continue
        ents_ = SC.seqs[q_["id"]]; T_ = max(1.0, SC.seq_duration(q_["id"]) + 4)
        for k_ in range(0, int(T_*2) + 1):
            t_ = k_/2
            for n_, e_ in ents_.items():
                try:
                    pp = SC.actor_state(q_["id"], n_, t_)["root"] if e_["kind"] == "actor" else SC.vehicle_state(q_["id"], n_, t_)[0] if e_["kind"] == "vehicle" else None
                except Exception: pp = None
                if pp: xs.append(pp[0]); ys.append(pp[1])
    if not xs: xs, ys = [(x0+x1)/2], [(y0+y1)/2]
    m_ = ws.get("detail_margin", 45.0)
    gx0, gx1 = max(x0, min(xs)-m_), min(x1, max(xs)+m_); gy0, gy1 = max(y0, min(ys)-m_), min(y1, max(ys)+m_)
    step = max(0.5, max(gx1-gx0, gy1-gy0)/260.0)
    clock = empty(f"{lid}_water_clock")
    deep = mat_alpha(ws.get("color", "#2f6f8f"), ws.get("alpha", 0.82), f"{lid}_water_mat")
    sea = _grid(f"{lid}_water", gx0, gy0, gx1, gy1, W.level, step, deep)
    mod = sea.modifiers.new("swell", "NODES"); mod.node_group = _gn_swell(f"{lid}_swell", W, clock)
    TRANSP.add(sea.name)
    # v6 (T10 final, framediff): a following camera over a flat-shaded sea saw 112 identical frames (SH08 VLS).
    # Sparse lighter ripple flecks ride the swell and drift slowly (along the shore, never onto the sand), so open
    # water always shows motion and parallax. sets water.flecks: false to disable.
    flk = None
    if ws.get("flecks", True):
        import random as _rnd
        rg = _rnd.Random(7); fv, ff = [], []
        dens = ws.get("fleck_density", 0.06); nfl = int((gx1-gx0)*(gy1-gy0)*dens)
        dd_ = (1, 0) if (W.shore and W.axis == 1) else ((0, 1) if W.shore else (W.d1[0], W.d1[1]))
        sp_ = ws.get("fleck_drift", 0.35)
        for k_ in range(min(nfl, 60000)):
            cx, cy = rg.uniform(gx0, gx1), rg.uniform(gy0, gy1)
            if W.shore and -W.land*((cy if W.axis == 1 else cx) - W.line) < 25: continue
            L_, w_, a_ = rg.uniform(0.6, 1.4), rg.uniform(0.15, 0.35), rg.uniform(-0.4, 0.4) + math.atan2(dd_[1], dd_[0])
            ca, sa = math.cos(a_), math.sin(a_); b0 = len(fv)
            for (u_, v_) in ((-L_/2, -w_/2), (L_/2, -w_/2), (L_/2, w_/2), (-L_/2, w_/2)):
                fv.append((cx + u_*ca - v_*sa, cy + u_*sa + v_*ca, W.level + 0.012))
            ff.append((b0, b0+1, b0+2, b0+3))
        if ff:
            flk = mesh_obj(f"{lid}_flecks", fv, ff, mat(ws.get("fleck_color", "#5690ab")))
            mf = flk.modifiers.new("swell", "NODES"); mf.node_group = _gn_swell(f"{lid}_swell_flecks", W, clock, drift=(dd_[0]*sp_, dd_[1]*sp_))
            TRANSP.add(flk.name)
    amp = W.A + W.A2
    far = _grid(f"{lid}_water_far", x0, y0, x1, y1, W.level - amp - 0.04, max(x1-x0, y1-y0)/4, deep); TRANSP.add(far.name)
    # seabed: wet sand under the shallows (so shallow water reads lighter / translucent and feet in it stay visible)
    bed_c = ws.get("bed_color", "#8f7f5e")
    if W.shore:
        dmax = ws.get("bed_depth", 1.6); run = ws.get("bed_run", 18.0)
        if W.axis == 1:
            ya, yb = W.line, W.line - W.land*run
            bv = [(x0, ya, W.beach_z - 0.02), (x1, ya, W.beach_z - 0.02), (x1, yb, W.level - dmax), (x0, yb, W.level - dmax)]
        else:
            xa, xb = W.line, W.line - W.land*run
            bv = [(xa, y0, W.beach_z - 0.02), (xa, y1, W.beach_z - 0.02), (xb, y1, W.level - dmax), (xb, y0, W.level - dmax)]
        mesh_obj(f"{lid}_seabed", bv, [(0, 1, 2, 3)], mat(bed_c))
        # swash sheet (shallow film on the sand) + foam front with an irregular edge; keyed per frame from water_run()
        shc = mat_alpha(ws.get("shallow_color", "#86c9d2"), ws.get("shallow_alpha", 0.55), f"{lid}_swash_mat")
        foam = mat_alpha(ws.get("foam_color", "#f4f8fa"), 0.92, f"{lid}_foam_mat")
        lo_, hi_ = (x0, x1) if W.axis == 1 else (y0, y1)
        n_ = int((hi_-lo_)/0.5) + 1; vs_, fs_ = [], []
        for i in range(n_):
            a_ = lo_ + i*0.5; edge = 0.12*math.sin(a_*1.3) + 0.08*math.sin(a_*0.47 + 1.0)
            for k_, (dd, zz) in enumerate(((-0.25 + edge, 0.0), (edge, 0.025), (0.22 + edge, 0.0))):
                vs_.append((a_, dd, zz) if W.axis == 1 else (dd, a_, zz))
        for i in range(n_-1):
            for k_ in range(2):
                f_ = (i*3+k_, i*3+k_+1, (i+1)*3+k_+1, (i+1)*3+k_)
                # v6 (T10 r2): normals must face up after the optional mirror, else Workbench draws the foam dark grey
                fs_.append(f_[::-1] if (W.axis == 1) != (W.land < 0) else f_)
        sheet = mesh_obj(f"{lid}_swash", [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)], [(0, 1, 2, 3)], shc)
        fo = mesh_obj(f"{lid}_foam", vs_, fs_, foam)
        if W.land < 0:     # flip the foam strip so its 'front' faces landward
            if W.axis == 1: fo.scale = (1, -1, 1)
            else: fo.scale = (-1, 1, 1)
        TRANSP.update({sheet.name, fo.name})
        WATER[lid] = dict(W=W, clock=clock, sheet=sheet, foam=fo, span=(lo_, hi_), objs=[sea, far, sheet, fo] + ([flk] if flk else []))
    else:
        WATER[lid] = dict(W=W, clock=clock, objs=[sea, far] + ([flk] if flk else []))
    # crest ridges (one object per crest event of this location's sequences)
    WATER[lid]["crests"] = {}
    for q_ in blk["sequences"]:
        if q_.get("location") != lid: continue
        for cr in SC.seqs[q_["id"]].get("~water", {}).get("crests", []):
            na = 25; nc = 14; sig = cr["sig"]; Wc = cr["W"] + 4.0
            vs_, fs_ = [], []
            for i in range(na):
                al = -3*sig + 6*sig*i/(na-1)
                for j in range(nc):
                    ac = -Wc/2 + Wc*j/(nc-1); aac = abs(ac)
                    tp = 1.0 if aac < cr["W"]/2 else max(0.0, math.cos(min(math.pi/2, (aac - cr["W"]/2)/2.0*math.pi/2)))**2
                    vs_.append((ac, al, math.exp(-0.5*(al/sig)**2)*tp))     # unit height, scaled per frame
            for i in range(na-1):
                for j in range(nc-1): fs_.append((i*nc+j, i*nc+j+1, (i+1)*nc+j+1, (i+1)*nc+j))
            # opaque, water-coloured ridge (a translucent one showed its submerged skirt as a pale slab through the sea)
            # v6 (T10 r3): an opaque lit ridge showed its flat submerged footprint as a pale rectangle through the
            # translucent sea in high wide shots. The ridge now uses the SAME water material as the sea surface, so the
            # submerged part composites like more water and only the raised face + foam cap read.
            co = mesh_obj(f"{lid}_{q_['id']}_{cr['name']}", [], [], mat_alpha(ws.get("crest_color", ws.get("color", "#2f6f8f")), ws.get("alpha", 0.82), f"{lid}_{cr['name']}_mat"))
            _gn_add_crest(sea.modifiers["swell"].node_group, co, sig, cr["W"])
            cap = box(f"{lid}_{q_['id']}_{cr['name']}_cap", (0, 0, 0.98), (cr["W"]*0.9, sig*0.5, 0.06), ws.get("foam_color", "#f4f8fa"), co)
            TRANSP.update({co.name, cap.name})
            WATER[lid]["crests"][(q_["id"], cr["name"])] = (co, cr)

progress("build", 2, 4, "groups", "water geometry", force=True)
# actors — v4 proxy tiers (DIRECTOR proxy_level):
#   "box"       (default): one cuboid body in two segments (lower/upper, bends at the hip for sitting / leaning)
#               + head sphere + nose block (facing). NO limbs: walk/run/jump read from translation, facing and lean.
#   "box_hands" : + arms and hands, visible ONLY in shots that declare it (close-up hand action: grip, knock, hold).
# Stiff keyframed limbs are copied by the video model; performance detail is left to Seedance.
import collide
ACT = {}; ARM_OBJS = {}; CUSTOM_ACT={};CUSTOM_VEH={}
for an, A in sets["actors"].items():
    if A.get('proxy_geometry'):
        nodes=proxy_geometry.build(an,A['proxy_geometry'],A['color'],mat);CUSTOM_ACT[an]=nodes
        d=rig_dims(A['height']);d['head_r']=A['proxy_geometry']['head_diameter_m']/2
        ACT[an]=({'root':nodes['root']},d);ARM_OBJS[an]=[];continue
    d = rig_dims(A["height"]); s = d["s"]; c = A["color"]; c2 = A.get("color2", "#d9c3a5")
    root = empty(f"{an}_root"); pel = empty(f"{an}_pelvis", (0, 0, d["hip"]), root)
    J_ = {"root": root, "pelvis": pel}
    lower = empty(f"{an}_lower", (0, 0, 0), pel); J_["lower"] = lower
    box(f"{an}_legs", (0, 0, -d["hip"]*0.5), (0.32*s, 0.22*s, d["hip"]), A.get("color3", "#3a3f4a"), lower)
    spine = empty(f"{an}_spine", (0, 0, 0), pel); J_["spine"] = spine
    box(f"{an}_torso", (0, 0, d["torso"]*0.5), (0.36*s, 0.22*s, d["torso"]), c, spine)
    neck = empty(f"{an}_neck", (0, 0, d["torso"]), spine); J_["neck"] = neck
    # v7.1: the rig has a neck LENGTH (0.08*s between torso top and head-sphere bottom, used by motion.fk for eye /
    # head points) but no neck geometry -> the head floated ~7 cm above the body in EVERY pose (most visible in side
    # views with a walk lean). A neck block from inside the torso top to inside the head sphere closes the gap; it is
    # parented to the neck joint, so it follows lean / tilt / neck pitch. Head check: report["head_attach"] (G6).
    box(f"{an}_neckc", (0, 0, (d["neck"] + 0.01*s)/2), (0.12*s, 0.11*s, d["neck"] + 0.05*s), c2, neck)
    sph(f"{an}_head", (0, 0, d["neck"]+d["head_r"]), d["head_r"], c2, neck)
    box(f"{an}_nose", (0, d["head_r"]*0.95, d["neck"]+d["head_r"]), (0.05*s, 0.07*s, 0.05*s), c, neck)
    box(f"{an}_hair", (0, -0.02*s, d["neck"]+d["head_r"]*1.72), (0.2*s, 0.21*s, 0.07*s), A.get("hair", "#222222"), neck)
    arms = []
    for side, sx in (("L", -1), ("R", 1)):
        sh = empty(f"{an}_sh{side}", (sx*(d["sh_w"]-0.02*s), 0, d["torso"]-d["sh_drop"]), spine); sh.rotation_mode = "YXZ"; J_["sh"+side] = sh
        arms.append(cyl(f"{an}_ua{side}", (0, 0, -d["ua"]/2), 0.045*s, d["ua"], c, sh, verts=8))
        el = empty(f"{an}_el{side}", (0, 0, -d["ua"]), sh); J_["el"+side] = el
        arms.append(cyl(f"{an}_fa{side}", (0, 0, -d["fa"]/2), 0.04*s, d["fa"], c, el, verts=8))
        hp = proxy_hands.spec(A, side)
        if hp:
            off=hp['offset']
            arms.append(box(f"{an}_hand{side}", (off[0],off[1],-d['fa']+off[2]), hp['size'], c2, el))
        else:
            arms.append(sph(f"{an}_hand{side}", (0, 0, -d["fa"]), 0.05*s, c2, el))
    ARM_OBJS[an] = arms
    ACT[an] = (J_, d)
def proxy_of(sid, an):
    pl = DIR.get(sid, {}).get("proxy_level", "box")
    if isinstance(pl, dict): pl = pl.get(an, pl.get("default", "box"))
    return pl
progress("build", 3, 4, "groups", "actors", force=True)
# props / doors / vehicles
PROP = {}
for pn, p in sets.get("props", {}).items():
    if p.get('shape')=='ellipsoid':
        o=sph(pn,(0,0,0),.5,p['color']);o.scale=p['size']
    elif p.get("shape") == "cyl": o = cyl(pn, (0, 0, 0), p["size"][0]/2, p["size"][2], p["color"], emit=p.get("emit", 0))
    else: o = box(pn, (0, 0, 0), p["size"], p["color"], emit=p.get("emit", 0))
    o.rotation_mode = "XYZ"; PROP[pn] = o
    if p.get("vfx"):          # v6 spray / splash: see-through, never solid, never an occluder
        # v6 (T10 r1): a bevelled translucent box read as a grey slab hanging over the bow. A vfx prop is drawn as
        # a loose cluster of droplet blobs filling its size box (still see-through, still non-solid).
        import bmesh, random as _rnd
        rg = _rnd.Random(hash(pn) & 0xffff); bm = bmesh.new()
        for k in range(p.get("blobs", 14)):
            c = (rg.uniform(-0.38, 0.38), rg.uniform(-0.38, 0.38), rg.uniform(-0.35, 0.4)); r = rg.uniform(0.09, 0.2)
            bmesh.ops.create_icosphere(bm, subdivisions=1, radius=1.0, matrix=mathutils.Matrix.Translation(c) @ mathutils.Matrix.Diagonal((r, r*1.0, r*1.2, 1.0)))
        bm.to_mesh(o.data); bm.free()
        o.data.materials.clear(); o.data.materials.append(mat_alpha(p["color"], p.get("alpha", 0.75), pn + "_vfx")); TRANSP.add(o.name)
PROP_BASE = {pn: tuple(o.scale) for pn, o in PROP.items()}
DOOR = {}
for dn, dd in sets.get("doors", {}).items():
    hg = empty(dn, dd["hinge"]); hg.rotation_euler = (0, 0, math.radians(dd.get("closed_yaw", 0)))
    w = dd["width"]; box(dn + "_slab", (w/2, 0, dd["height"]/2), (w, dd.get('thickness',.05), dd["height"]), dd.get("color", "#7a5a3a"), hg)
    box(dn + "_knob", (w*0.88, dd.get('thickness',.05), dd.get('handle_height_m',min(1.0,dd['height']*.55))), dd.get('handle_size_m',[0.05, 0.06, 0.05]), "#d0c070", hg)
    DOOR[dn] = (hg, dd)
VEH = {}
for vn, v in sets.get("vehicles", {}).items():
    if v.get('proxy_geometry'):
        nodes=proxy_geometry.build(vn,v['proxy_geometry'],v['color'],mat);CUSTOM_VEH[vn]=nodes;VEH[vn]=(nodes['root'],nodes['root'],v);continue
    L_, W_, H_ = v["size"]; r = empty(vn)
    body = empty(vn + "_body", (0, 0, 0), r)
    if v.get("type") == "bus":
        box(vn + "_hull", (0, 0, H_/2 + 0.35), (W_, L_, H_ - 0.3), v["color"], body)
        box(vn + "_win", (0, 0.2, H_*0.68 + 0.3), (W_ + 0.02, L_*0.86, H_*0.32), "#9fd0ff", body, emit=0.6)
        box(vn + "_door", (W_/2 + 0.01, L_*0.38, 1.25), (0.02, 1.1, 2.0), "#2b3a44", body)
        for k, (x, y) in enumerate([(-0.7, L_/2), (0.7, L_/2)]): box(f"{vn}_hl{k}", (x, y + 0.01, 0.9), (0.35, 0.05, 0.2), "#fff6d0", body, emit=8)
        for k, (x, y) in enumerate([(-0.9, -L_/2), (0.9, -L_/2)]): box(f"{vn}_tl{k}", (x, y - 0.01, 1.0), (0.3, 0.05, 0.25), "#ff2020", body, emit=6)
        for k, (x, y) in enumerate([(-W_/2, L_*0.33), (W_/2, L_*0.33), (-W_/2, -L_*0.3), (W_/2, -L_*0.3)]):
            cyl(f"{vn}_w{k}", (x, y, 0.5), 0.5, 0.3, "#111111", body, axis="x")
    elif v.get("type") == "scooter":
        box(vn + "_deck", (0, 0, 0.4), (0.35, 1.3, 0.25), v["color"], body)
        box(vn + "_seat", (0, -0.15, 0.68), (0.32, 0.7, 0.12), "#222222", body)
        box(vn + "_stem", (0, 0.55, 0.85), (0.08, 0.08, 0.8), "#444444", body, rot=(-15, 0, 0))
        box(vn + "_bar", (0, 0.65, 1.2), (0.7, 0.05, 0.05), "#444444", body)
        box(vn + "_lamp", (0, 0.72, 1.05), (0.18, 0.06, 0.12), "#fff6d0", body, emit=1.0)
        for k, y in enumerate([0.6, -0.55]): cyl(f"{vn}_w{k}", (0, y, 0.28), 0.28, 0.12, "#111111", body, axis="x")
    elif v.get("type") == "boat":
        # v6 boat: readable open hull (pointed raised bow, flat transom, V bottom, rocker), floor, thwarts, optional
        # outboard. Root = waterline at mid-hull; NO wheels. Interior is open (passengers sit IN it).
        dr = v.get("draft", 0.2); zk, zg = -dr, H_ - dr; N_ = 12; vs_, fs_ = [], []
        def wg_(u): return W_/2*(0.84 + 0.16*math.sin(math.pi/2*u/0.55)) if u <= 0.55 else max(0.015, W_/2*math.cos(math.pi/2*(u-0.55)/0.45)**0.85)
        for i in range(N_+1):
            u = i/N_; y = -L_/2 + L_*u; w_ = wg_(u); wb_ = 0.5*w_
            kz = zk + (0.4*H_*((u-0.6)/0.4)**2 if u > 0.6 else 0.0); gz = zg + (0.12*H_*((u-0.5)/0.5)**2 if u > 0.5 else 0.0)
            vs_ += [(-w_, y, gz), (-wb_, y, kz + 0.05), (0.0, y, kz), (wb_, y, kz + 0.05), (w_, y, gz)]
        for i in range(N_):
            for k in range(4): fs_.append((i*5+k, i*5+k+1, (i+1)*5+k+1, (i+1)*5+k))
        fs_.append((4, 3, 2, 1, 0))                                   # transom
        hull = mesh_obj(vn + "_hull", vs_, fs_, mat(v["color"]), body)
        try:
            sol = hull.modifiers.new("thick", "SOLIDIFY"); sol.thickness = 0.04; sol.offset = 1.0
        except Exception: pass
        fl = v.get("floor", 0.12); ic = v.get("interior_color", "#b08a5e")
        box(vn + "_floor", (0, -L_*0.05, zk + fl), (W_*0.62, L_*0.72, 0.03), ic, body)
        for k, sy in enumerate(v.get("seats", [0.0])):
            sy = sy[1] if isinstance(sy, (list, tuple)) else sy; u = (sy + L_/2)/L_
            box(f"{vn}_thwart{k}", (0, sy, zk + fl + 0.32), (2*wg_(u)*0.94, 0.24, 0.04), ic, body)
        box(vn + "_rail", (0, -L_*0.02, zg + 0.015), (0.04, 0.04, 0.04), v["color"], body)
        box(vn + "_bowmark", (0, L_/2 - 0.12, zg + 0.12*H_ + 0.03), (0.12, 0.22, 0.06), v.get("bow_color", "#f2f2f2"), body)   # v7 marked bow
        if v.get("outboard"):
            box(vn + "_motor", (0, -L_/2 - 0.2, zg + 0.12), (0.3, 0.34, 0.42), v.get("motor_color", "#2b2f36"), body)
            box(vn + "_shaft", (0, -L_/2 - 0.24, zk + 0.05), (0.08, 0.1, 0.75), v.get("motor_color", "#2b2f36"), body)
    else:
        # v7 car: lower body + cabin; FRONT marked in geometry (headlight blocks + dark grille), dark red rear blocks,
        # so a video model never drives it backwards. A cabin with occupants is see-through (alpha 0.22).
        box(vn + "_hull", (0, 0, 0.25 + H_*0.3), (W_, L_, H_*0.6), v["color"], body)
        occ = v.get("occupied", any(e.get("vehicle") == vn or e.get("on") == vn for q_ in blk.get("sequences", []) for t_ in q_.get("tracks", []) if t_.get("actor") for e in t_.get("events", [])))
        cab = box(vn + "_cabin", (0, -L_*0.08, 0.25 + H_*0.78), (W_*0.92, L_*0.5, H_*0.42), v.get("cabin_color", "#a9b6c2"), body)
        if occ or v.get("cabin_alpha"):
            cab.data.materials.clear(); cab.data.materials.append(mat_alpha(v.get("cabin_color", "#a9b6c2"), v.get("cabin_alpha", 0.22), vn + "_cabin_mat")); TRANSP.add(cab.name)
        for sx in (-1, 1):
            box(f"{vn}_hl{sx}", (sx*W_*0.32, L_/2 + 0.02, 0.6), (0.35, 0.06, 0.18), "#fff6d0", body, emit=2.0)
            box(f"{vn}_tl{sx}", (sx*W_*0.34, -L_/2 - 0.02, 0.65), (0.32, 0.06, 0.2), kits.REAR_RED, body)
        box(vn + "_grille", (0, L_/2 + 0.03, 0.5), (W_*0.35, 0.06, 0.2), "#1a1a1a", body)
        for k, (x, y) in enumerate([(-W_/2, L_*0.33), (W_/2, L_*0.33), (-W_/2, -L_*0.33), (W_/2, -L_*0.33)]):
            cyl(f"{vn}_w{k}", (x, y, 0.3), 0.3, 0.2, "#111111", body, axis="x")
    if v.get("light_cone"):
        ld = bpy.data.lights.new(vn + "_beam", "SPOT"); ld.energy = v["light_cone"]; ld.spot_size = math.radians(55); ld.color = (1, 0.95, 0.8)
        lo = bpy.data.objects.new(vn + "_beam", ld); scn.collection.objects.link(lo); lo.parent = body; lo.location = (0, L_/2 + 0.2, 1.0); lo.rotation_euler = (math.radians(-80), 0, 0)
        lo.rotation_euler = (math.radians(95), 0, math.radians(180)); lo.rotation_euler = (math.radians(-95), 0, 0)
    VEH[vn] = (r, body, v)
# v6 boat wake: two Kelvin-angle foam arms + a short prop-wash strip trailing the stern, laid on the water at the
# boat's PAST positions (world-fixed, so a following camera sees the sea slide by). Non-solid, see-through.
WAKE = {}
for vn, v in sets.get("vehicles", {}).items():
    if v.get("type") != "boat" or v.get("wake") is False: continue
    wm = mat_alpha(v.get("wake_color", "#eaf3f6"), 0.8, vn + "_wake_mat"); segs = []
    for k in range(24):
        for side in (-1, 0, 1):
            if side == 0 and k > 7: continue
            o = mesh_obj(f"{vn}_wake_{k}_{side}", [(-0.5, -0.5, 0), (0.5, -0.5, 0), (0.5, 0.5, 0), (-0.5, 0.5, 0)], [(0, 1, 2, 3)], wm)
            TRANSP.add(o.name); segs.append((k, side, o))
    WAKE[vn] = segs

progress("build", 4, 4, "groups", "props, doors, vehicles and wakes", force=True)
# ------------------------------------------------------------------ bake every frame
def key_actor(an, st, f):
    if an in CUSTOM_ACT:
        pv=st['pose'];proxy_geometry.key(CUSTOM_ACT[an],sets['actors'][an]['proxy_geometry'],st['root'],st['yaw'],-pv.get('tilt',0),pv.get('roll',0),st['time_sec'],f);return
    J_, d = ACT[an]; r = J_["root"]
    r.location = st["root"]; r.rotation_euler = (0, 0, math.radians(st["yaw"])); r.keyframe_insert("location", frame=f); r.keyframe_insert("rotation_euler", frame=f)
    pv = st["pose"]; s = d["s"]
    J_["pelvis"].location = (0, 0, d["hip"] + pv["z"]*s); J_["pelvis"].keyframe_insert("location", frame=f)
    J_["pelvis"].rotation_mode = "YXZ"           # v6: R = Rz*Rx(-tilt)*Ry(roll) == motion.fk (body pivots at the pelvis)
    J_["pelvis"].rotation_euler = (-math.radians(pv.get("tilt", 0.0)), math.radians(pv.get("roll", 0.0)), 0); J_["pelvis"].keyframe_insert("rotation_euler", frame=f)
    J_["spine"].rotation_euler = (-math.radians(pv["spine"]), 0, 0); J_["spine"].keyframe_insert("rotation_euler", frame=f)
    J_["neck"].rotation_euler = (-math.radians(pv["neck"]), 0, 0); J_["neck"].keyframe_insert("rotation_euler", frame=f)
    hip = (pv["hipL"] + pv["hipR"])/2              # lower segment folds forward at the hip (sit / crouch / ride)
    J_["lower"].rotation_euler = (math.radians(min(95, hip)), 0, 0); J_["lower"].keyframe_insert("rotation_euler", frame=f)
    for side, sx in (("L", -1), ("R", 1)):
        J_["sh"+side].rotation_euler = (math.radians(pv["sh"+side]), -sx*math.radians(pv["sho"+side]), 0)
        J_["el"+side].rotation_euler = (math.radians(pv["el"+side]), 0, 0)
        for j in ("sh", "el"): J_[j+side].keyframe_insert("rotation_euler", frame=f)

PARK = (0, 0, -500)   # entities not in the active sequence are parked far below
def seq_of_frame():
    m = {}
    for s in timing["shots"]:
        for f in range(s["gstart"], s["gend"]+1): m[f] = (s["seq"], s["start"] + (f - s["gstart"])/FPS, s["id"])
    return m
FR = seq_of_frame()
FRAMES = sorted(FR)
if ONLY:
    keep = set()
    for s in timing["shots"]:
        if s["id"] in ONLY: keep.update(range(s["gstart"], s["gend"]+1))
    FRAMES = [f for f in FRAMES if f in keep]
progress("bake", 0, len(FRAMES), "frames", "key motion from project JSON", force=True)
for _bake_index, f in enumerate(FRAMES):
    q, t, sid = FR[f]; ents = SC.seqs[q]
    for an in ACT:
        if an in ents and ents[an]["kind"] == "actor": key_actor(an, SC.actor_state(q, an, t), f)
        else:
            r = ACT[an][0]["root"]; r.location = PARK; r.keyframe_insert("location", frame=f)
    for pn, o in PROP.items():
        if pn in ents:
            o.location = SC.where(q, ents, pn, t); o.rotation_euler = SC.prop_rot(q, ents, pn, t)
            sc_ = SC.prop_scale(q, ents, pn, t); o.scale = tuple(b*max(sc_, 1e-4) for b in PROP_BASE[pn])
            if sc_ <= 1e-4: o.location = PARK
        else: o.location = PARK; o.scale = PROP_BASE[pn]
        o.keyframe_insert("location", frame=f); o.keyframe_insert("rotation_euler", frame=f); o.keyframe_insert("scale", frame=f)
    for lid, WD in WATER.items():          # v6 water: clock for the GN swell, swash sheet / foam front, crest ridges
        here = SC.loc.get(q) == lid
        WD["clock"].location = (t if here else 0.0, 0, 0); WD["clock"].keyframe_insert("location", frame=f)
        for o in WD["objs"]:
            if o.name.endswith("_swash") or o.name.endswith("_foam"): continue
            o.location = (0, 0, 0) if here else PARK; o.keyframe_insert("location", frame=f)
        if "sheet" in WD:
            W = WD["W"]; r = SC.water_run(q, t) if here else 0.0; lo_, hi_ = WD["span"]; z_ = W.beach_z + 0.012
            a_, b_ = W.line - W.land*0.6, W.line + W.land*r
            if W.axis == 1: WD["sheet"].location = (lo_, min(a_, b_), z_); WD["sheet"].scale = (hi_-lo_, abs(b_-a_), 1); WD["foam"].location = (0, b_, z_ + 0.004)
            else: WD["sheet"].location = (min(a_, b_), lo_, z_); WD["sheet"].scale = (abs(b_-a_), hi_-lo_, 1); WD["foam"].location = (b_, 0, z_ + 0.004)
            if not here: WD["sheet"].location = PARK; WD["foam"].location = PARK
            for o in (WD["sheet"], WD["foam"]): o.keyframe_insert("location", frame=f)
            WD["sheet"].keyframe_insert("scale", frame=f)
        for (cq, cn), (co, cr) in WD["crests"].items():
            if here and cq == q and cr["t0"] <= t <= cr["t1"]:
                (cx, cy), dc, Hc = SC.crest_state(q, cr, t)
                SC._nocrest = True
                try: hz = SC.water_h(q, cx, cy, t)
                finally: SC._nocrest = False
                co.location = (cx, cy, hz - 0.05); co.rotation_euler = (0, 0, math.atan2(-dc[0], dc[1])); co.scale = (1, 1, max(1e-3, Hc + 0.05))
            else: co.location = PARK; co.scale = (1, 1, 1e-3)
            co.keyframe_insert("location", frame=f); co.keyframe_insert("rotation_euler", frame=f); co.keyframe_insert("scale", frame=f)
    for dn, (hg, dd) in DOOR.items():
        a = ents[dn]["ang"].at(t) if dn in ents else 0.0
        hg.rotation_euler = (0, 0, math.radians(dd.get("closed_yaw", 0) + a*dd.get("dir", 1))); hg.keyframe_insert("rotation_euler", frame=f)
    for vn, segs in WAKE.items():
        L_, W_ = sets["vehicles"][vn]["size"][:2]; cache_ = {}
        def _vs(ta, vn=vn, cache_=cache_):
            if ta not in cache_: cache_[ta] = SC.vehicle_state(q, vn, ta)
            return cache_[ta]
        for k, side, o in segs:
            a = (k + 1)*0.25; ta = t - a; ok = vn in ents and ta >= 0
            if ok:
                p1, y1 = _vs(ta)[:2]; p0 = _vs(ta - 0.1)[0]; vv = math.dist(p1[:2], p0[:2])/0.1
                ok = vv > 0.8
            if ok:
                yr = math.radians(y1); fx, fy = -math.sin(yr), math.cos(yr); rx, ry = fy, -fx
                sx_ = p1[0] - fx*L_/2; sy_ = p1[1] - fy*L_/2
                lat = side*(W_*0.4 + 0.34*vv*a)
                px_, py_ = sx_ + rx*lat, sy_ + ry*lat
                hz = SC.water_h(q, px_, py_, t) if SC.water(q) else 0.0
                o.location = (px_, py_, hz + 0.02); o.rotation_euler = (0, 0, yr + (side*0.33 if side else 0.0))
                o.scale = ((0.22 + 0.06*a) if side else W_*0.45*(1 + 0.25*a), max(0.3, vv*0.27), 1)
            else: o.location = PARK; o.scale = (1, 1, 1)
            o.keyframe_insert("location", frame=f); o.keyframe_insert("rotation_euler", frame=f); o.keyframe_insert("scale", frame=f)
    for vn, (r, body, v) in VEH.items():
        if vn in CUSTOM_VEH:
            p,y,pi,ro=SC.vehicle_full(q,vn,t) if vn in ents else (PARK,0,0,0)
            proxy_geometry.key(CUSTOM_VEH[vn],v['proxy_geometry'],p,y,pi,ro,t,f);continue
        if vn in ents:
            p, y, pitch, roll = SC.vehicle_full(q, vn, t); r.location = p; r.rotation_euler = (0, 0, math.radians(y)); body.rotation_euler = (math.radians(pitch), math.radians(roll), 0)
        else: r.location = PARK
        r.keyframe_insert("location", frame=f); r.keyframe_insert("rotation_euler", frame=f); body.keyframe_insert("rotation_euler", frame=f)
    progress("bake", _bake_index + 1, len(FRAMES), "frames", f"frame {f}; {sid}")
# constant interpolation is not needed: one key per frame.

# ------------------------------------------------------------------ cameras
CAMS = {}
FILLS = {}
MFLAGS = {}
MOTIVATED = {}; CAMRES = {}; CAMPUSH = {}; DP_SUBJ_MOVES = {}
def impacts_for(sid):
    q = DIR[sid]["seq"]; out = []
    for name in DP[sid].get("shake_on", []):
        k = q + ":" + name
        if k in SC.markers: out.append(SC.markers[k])
    return out
def solve_shot(sid, dp, write=True):
    s = next(x for x in timing["shots"] if x["id"] == sid); q = s["seq"]
    dp = dict(dp); dp["_impacts"] = impacts_for(sid); cache = {}; res = []
    dp["_t0"], dp["_dur"] = s["start"], s["dur"]
    try:
        a0 = SC.point(q, dp["subject"], s["start"]); a1 = SC.point(q, dp["subject"], s["start"] + s["dur"])
        dp["_subject_moves"] = math.dist(a0, a1) > 0.6; DP_SUBJ_MOVES[sid] = dp["_subject_moves"]
        sa = dp["subject"].split(".")[0] if isinstance(dp["subject"], str) and ":" not in dp["subject"] else None
        dp["_subject_rides"] = bool(sa and sa in SC.seqs[q] and SC.seqs[q][sa]["attach"].at(s["start"] + s["dur"]/2))
    except Exception: dp["_subject_moves"] = False
    for k in range(s["frames"]):
        t = s["start"] + k/FPS; u = k/max(1, s["frames"]-1)
        res.append(cammoves.solve_frame(SC, q, dp, t, u, cache))
    if CAPTURE_CAMERA_TRACE and sid not in CAM_RAW: CAM_RAW[sid] = copy.deepcopy(res)
    rides = dp.get("placement") == "vehicle_mount" or (dp.get("placement") == "pov" and SC.seqs[q][dp["pov_of"]]["attach"].at(s["start"] + s["dur"]/2) is not None)
    follows = rides or any(m["type"] == "follow" for m in dp.get("moves", []))
    if rides:
        for c in res: c["_rigid"] = True          # rigidly mounted lens: position is the vehicle's (already corner-rounded)
    res = cammoves.smooth_path(res, dp.get("smooth", 4.0), relative=follows)
    # v4 collision-aware camera: a frame whose lens is inside solid set geometry (wild walls already removed
    # for this shot excepted) is pulled toward the subject along the sight line until free ("boom-in"),
    # then the path is re-smoothed so the correction itself is continuous.
    if not dp.get("no_cam_push") and camera_contract.allowed(dp, "allow_collision_push"):
        hid = HIDDEN.get(sid, set())
        solid = [o for o in collide.solid_prims(sets, SC.loc.get(q), zlo=-1e9, zhi=1e9) if o["name"] not in hid and not o["p"].get("wild")]
        def bad_(p): return any(collide.inside3d(o, p, -0.12) for o in solid)
        def free_toward(p0, a0):
            for k in range(1, 40):
                pp = [p0[i] + (a0[i]-p0[i])*k/40 for i in range(3)]
                if not any(collide.inside3d(o, pp, -0.15) for o in solid): return pp
            return p0
        pushed = 0
        locked = all(math.dist(c["base_pos"], res[0]["base_pos"]) < 1e-6 for c in res)
        if locked:
            if any(bad_(c["base_pos"]) for c in res[:1]):
                np_ = free_toward(res[0]["base_pos"], res[len(res)//2]["base_aim"]); pushed = len(res)
                for c in res: c["base_pos"] = list(np_)
                for c in res:
                    r0 = cammoves.look_rot(c["base_pos"], c["base_aim"], c["roll"]); c["pos"] = [c["base_pos"][i]+c["dpos"][i] for i in range(3)]
                    c["rot"] = [r0[j]+c["drot"][j] for j in range(3)]
        else:
            # v4.1 smooth pull-in envelope: the push-out is a SCALAR fraction s(k) of the way from the lens to the
            # aim point. s is built as gaussian(dilate(s_req, R)) with the kernel truncated at R, which is provably
            # >= s_req at every frame AND C-infinity smooth, so the correction can never itself become a jolt/stall
            # (per-frame pushes + local re-smoothing used to leave 20-40 m/s^2 spikes: T1 SH03, 末班车 SH35/SH42).
            n_ = len(res)
            def req_frac(c):
                p0, a0 = c["base_pos"], c["base_aim"]
                if not bad_(p0): return 0.0
                for k in range(1, 80):
                    pp = [p0[i] + (a0[i]-p0[i])*k/80 for i in range(3)]
                    if not any(collide.inside3d(o, pp, -0.15) for o in solid): return min(0.95, k/80 + 0.02)
                return 0.0
            base0 = [(list(c["base_pos"]), list(c["base_aim"])) for c in res]
            sreq = [req_frac(c) for c in res]
            if any(sreq):
                for it in range(5):
                    R_ = max(6, min(36, n_//2)); sg = R_/2.5
                    dil = [max(sreq[max(0, i-R_):i+R_+1]) for i in range(n_)]
                    wk = [math.exp(-0.5*(k/sg)**2) for k in range(-R_, R_+1)]
                    S = []
                    for i in range(n_):
                        num = den = 0.0
                        for k, w in zip(range(-R_, R_+1), wk):
                            j = min(n_-1, max(0, i+k)); num += w*dil[j]; den += w
                        S.append(num/den)
                    for i, c in enumerate(res):
                        p0, a0 = base0[i]; c["base_pos"] = [p0[j] + (a0[j]-p0[j])*S[i] for j in range(3)]
                    still = [i for i, c in enumerate(res) if bad_(c["base_pos"])]
                    pushed = sum(1 for x in S if x > 1e-3)
                    if not still: break
                    for i in still: sreq[i] = min(0.95, S[i] + 0.06)
                for c in res:
                    r0 = cammoves.look_rot(c["base_pos"], c["base_aim"], c["roll"]); c["pos"] = [c["base_pos"][i]+c["dpos"][i] for i in range(3)]
                    c["rot"] = [r0[k]+c["drot"][k] for k in range(3)]
            for c in res:                            # final hard guarantee (no smoothing after this)
                if bad_(c["base_pos"]):
                    c["base_pos"] = free_toward(c["base_pos"], c["base_aim"])
                    r0 = cammoves.look_rot(c["base_pos"], c["base_aim"], c["roll"]); c["pos"] = [c["base_pos"][i]+c["dpos"][i] for i in range(3)]
                    c["rot"] = [r0[j]+c["drot"][j] for j in range(3)]
        if pushed: CAMPUSH[sid] = pushed
    sacc = 0.0
    if follows and not isinstance(dp["subject"], list):
        # v4: a follow camera may accelerate as hard as the subject it follows (a sprinter's 4.5 m/s^2 start is the story)
        s_ = next(x for x in timing["shots"] if x["id"] == sid); n_ = s_["frames"]
        pp = [SC.point(s_["seq"], dp["subject"], s_["start"] + k/FPS) for k in range(n_)]
        vv = [math.dist(pp[k], pp[k+1])*FPS for k in range(n_-1)]      # v6: 3D (a boarding hop is vertical subject motion too)
        vs = [sum(vv[max(0, k-2):k+3])/len(vv[max(0, k-2):k+3]) for k in range(len(vv))]
        sacc = max([abs(vs[k+1]-vs[k])*FPS for k in range(len(vs)-1)] or [0.0])
    hacc = 0.0
    if rides:
        vn_ = dp.get("vehicle")
        if not vn_ and dp.get("placement") == "pov":
            at_ = SC.seqs[q][dp["pov_of"]]["attach"].at(s["start"] + s["dur"]/2); vn_ = at_[1] if at_ and at_[0] == "veh" else None
        if vn_ and sets.get("vehicles", {}).get(vn_, {}).get("type") == "boat":
            vf = [SC.vehicle_full(q, vn_, s["start"] + k/FPS) for k in range(s["frames"])]
            om = [math.hypot(vf[k+1][2]-vf[k][2], vf[k+1][3]-vf[k][3], ((vf[k+1][1]-vf[k][1]+180) % 360 - 180))*FPS for k in range(len(vf)-1)]
            hacc = max([abs(om[k+1]-om[k])*FPS for k in range(len(om)-1)] or [0.0])
    MFLAGS[sid] = cammoves.motion_flags(res, FPS, any(m["type"] == "whip" for m in dp.get("moves", [])), rides or follows and dp.get("_subject_rides", False), subj_acc=sacc, hull_ang_acc=hacc)
    if follows and not isinstance(dp["subject"], list):
        # v4: a follow camera that settles because its subject stopped is a motivated hold, not a stall
        import re as _re
        s_ = next(x for x in timing["shots"] if x["id"] == sid); keep = []
        for fl in MFLAGS[sid]:
            m_ = _re.search(r"stall: .*?([\d.]+)-([\d.]+)s", fl)
            if m_:
                a_, b_ = float(m_.group(1)), float(m_.group(2)); n_ = 6
                ps = [SC.point(s_["seq"], dp["subject"], s_["start"] + a_ + (b_-a_)*k/n_) for k in range(n_+1)]
                v_ = sum(math.dist(ps[k][:2], ps[k+1][:2]) for k in range(n_))/max(1e-3, b_-a_)
                if v_ < 0.25:
                    MOTIVATED.setdefault(sid, []).append(f"{fl}（主体自身停住，速度 {v_:.2f} m/s → 有动机的停顿）"); continue
            keep.append(fl)
        MFLAGS[sid] = keep
    CAMRES[sid] = res
    return res
CAMPATH = {}
def key_camera(sid, res):
    s = next(x for x in timing["shots"] if x["id"] == sid)
    if sid in CAMS: cam = CAMS[sid]; cam.animation_data_clear(); cam.data.animation_data_clear()
    else:
        cd = bpy.data.cameras.new("CAM_" + sid); cd.sensor_fit = "HORIZONTAL"; cd.sensor_width = cammoves.SENSOR_W; cd.clip_start = 0.05; cd.clip_end = 2000
        cam = bpy.data.objects.new("CAM_" + sid, cd); scn.collection.objects.link(cam); CAMS[sid] = cam
        # v3: previs 'eye light' — a soft fill riding on the camera, active only in its own shot (readability > mood)
        fe = DP[sid].get("fill", sets.get("camera_fill", 25.0))
        if fe:
            ld = bpy.data.lights.new("FILL_" + sid, "AREA"); ld.energy = fe; ld.size = 1.5; ld.color = (1.0, 0.95, 0.9)
            lo = bpy.data.objects.new("FILL_" + sid, ld); scn.collection.objects.link(lo); lo.parent = cam; lo.location = (0.3, 0.4, 0)
            FILLS[sid] = lo
    if sid in FILLS and res:     # v3: inverse-square fill so near foreground objects do not blow out
        # v4.1: keyed PER FRAME (it used frame 0 only: 末班车 SH33 bus braking from 42 m to 0.9 m burned out to flat cyan)
        ld_ = FILLS[sid].data; ld_.animation_data_clear(); e0 = DP[sid].get("fill", sets.get("camera_fill", 25.0))
        for k_, c_ in enumerate(res):
            dd = math.dist(c_["pos"], c_["aim"]); ld_.energy = e0 * min(2.0, max(0.12, (dd/3.0)**2))
            if len(res) > 1: ld_.keyframe_insert("energy", frame=s["gstart"] + k_)
    CAMPATH[sid] = [list(c["pos"]) for c in res]
    for k, c in enumerate(res):
        f = s["gstart"] + k
        cam.location = c["pos"]; cam.rotation_euler = c["rot"]; cam.data.lens = c["lens"]
        cam.keyframe_insert("location", frame=f); cam.keyframe_insert("rotation_euler", frame=f); cam.data.keyframe_insert("lens", frame=f)
    return cam

# ------------------------------------------------------------------ checks (projection-based frame-aim, size, occlusion)
EXPECT_HEAD = {k: None for k in cammoves.FRAME_V}
def owner(o):
    while o.parent: o = o.parent
    return o.name.replace("_root", "")
HIDDEN = {}            # sid -> set of wild objects hidden for that shot
RIDERS = {}
for _q in blk["sequences"]:
    for _tr in _q["tracks"]:
        for _e in _tr.get("events", []):
            if _e.get("op") in ("ride", "board") and "actor" in _tr: RIDERS.setdefault(_e["vehicle"], set()).add(_tr["actor"])
SUBJ_EXTRA = set()     # v6: per checked frame: owners that belong to the subject (actor of an attached prop / props on the actor)
def ray_skip(dg, o, d, dist):
    """scene ray cast that passes through see-through VFX / water (TRANSP)."""
    o = o.copy()
    for _ in range(12):
        hit, loc, nrm, idx, obj, mtx = scn.ray_cast(dg, o, d, distance=max(0.001, dist))
        if hit and obj is not None and obj.name in TRANSP:
            adv = (loc - o).length + 0.01; o = loc + d*0.01; dist -= adv
            if dist <= 0.001: return False, None, None, None, None, None
            continue
        return hit, loc, nrm, idx, obj, mtx
    return False, None, None, None, None, None
def subj_owner_ok(subj, obj):
    o = owner(obj); n = obj.name
    if isinstance(subj, list): return False
    base = subj.split(":")[-1].split(".")[0]
    if o in SUBJ_EXTRA or n in SUBJ_EXTRA: return True
    if subj.startswith("veh:") and any(o == r or n.startswith(r + "_") for r in RIDERS.get(base, ())): return True   # v4: a rider is part of the vehicle subject
    return o == base or n.startswith(base + "_") or n == base or o.startswith(base)
def apply_hidden(sid):
    for k, lo in FILLS.items(): lo.hide_render = (k != sid)
    for an, objs in ARM_OBJS.items():
        show = proxy_of(sid, an) == "box_hands"
        for o in objs: o.hide_render = not show; o.hide_viewport = not show
    pv_ = DP_RUN.get(sid, DP.get(sid, {}))
    for an in ACT:                         # POV: the viewer's own head is not rendered (camera sits at its eyes)
        hide = pv_.get("placement") == "pov" and pv_.get("pov_of") == an
        for part in ("head", "nose", "hair", "neckc"):
            o = bpy.data.objects.get(f"{an}_{part}")
            if o:o.hide_render = hide; o.hide_viewport = hide
    for n in WILD:
        o = bpy.data.objects[n]; o.hide_render = n in HIDDEN.get(sid, set()); o.hide_viewport = o.hide_render
def check_shot(sid, cam):
    s = next(x for x in timing["shots"] if x["id"] == sid); dp = DP_RUN.get(sid, DP[sid]); q = s["seq"]
    rep = dict(id=sid, frames={}, issues=[], warnings=[])
    subj = dp["subject"]; is_actor = not (isinstance(subj, list) or ":" in subj)
    part = subj.split(".")[1] if is_actor and "." in subj else "head"
    size = dp.get("framing", "MS")
    apply_hidden(sid)
    for tag, k in (("first", 0), ("mid", s["frames"]//2), ("last", s["frames"]-1)):
        f = s["gstart"] + k; scn.frame_set(f); t = s["start"] + k/FPS
        stage_ = camera_contract.stage_at(dp, k/max(1, s["frames"]-1))
        subj = stage_.get("qa_subject", dp["subject"])
        is_actor = not (isinstance(subj, list) or ":" in subj)
        part = subj.split(".")[1] if is_actor and "." in subj else "head"
        size = stage_.get("framing", dp.get("framing", "MS"))
        dg = bpy.context.evaluated_depsgraph_get(); camw = cam.matrix_world.translation.copy()
        info = {}
        SUBJ_EXTRA.clear()
        if isinstance(subj, str):
            _sn = subj.split(":")[-1].split(".")[0]
            for _pn in PROP:
                if _pn in SC.seqs[q]:
                    _at = SC.seqs[q][_pn]["attach"].at(t)
                    if _at and _at[0] == "actor" and (_pn == _sn or _at[1] == _sn): SUBJ_EXTRA.update({_at[1], _pn})
        def proj(p): v = world_to_camera_view(scn, cam, Vector(p)); return (v.x, v.y, v.z)
        if is_actor and part in ("head", "head_top", "eye"):
            a = subj.split(".")[0]; st = SC.actor_state(q, a, t); pts = st["pts"]; d = ACT[a][1]
            up = cam.matrix_world.to_3x3() @ Vector((0, 1, 0))
            hcv = Vector(pts["head"]); hc = proj(hcv); top = proj(hcv + up*d["head_r"]); chin = proj(hcv - up*d["head_r"])
            feet = proj(pts["root"]); tgt = hcv
            hf = abs(top[1]-chin[1]); exp = 2*d["head_r"]/(cammoves.FRAME_V[size]*(st["H"]/1.75 if size in ("ECU","CU","MCU","MS","MLS","LS") else 1))
            if "subject_size" in dp: exp = 2*d["head_r"]/(dp["subject_size"]*2.2)
            info.update(head_xy=[round(hc[0], 3), round(hc[1], 3)], head_frac=round(hf, 3), expected=round(exp, 3))
            inside = 0.02 < hc[0] < 0.98 and 0.02 < hc[1] < 0.99 and hc[2] > 0
            if size == "ECU": inside = hc[2] > 0 and -0.3 < hc[0] < 1.3 and -0.3 < hc[1] < 1.3
            if not inside: rep["issues"].append(f"{tag}: subject head out of frame {info['head_xy']}")
            ratio = hf/exp if exp else 1; info["size_ratio"] = round(ratio, 2)
            if not dp.get("size_free") and (ratio < 0.7 or ratio > 1.45): rep["issues"].append(f"{tag}: framing size off ({size} expected head {exp:.2f}, got {hf:.2f})")
            if size in ("LS", "ELS", "VLS") and not (-0.02 <= feet[1] <= 1.02) and not dp.get("feet_free"): rep["warnings"].append(f"{tag}: feet cut in {size}")
            # v2 face visibility: is the camera looking at the face or the back of the head?
            # v6: when the face points mostly up / down (lying supine, looking at the floor) the horizontal projection
            # is noise (supine actor -> random 'back of head' flags): judge it in full 3D instead.
            f3_ = (Vector(pts["eye"]) - hcv); vert_face = f3_.length > 1e-4 and abs(f3_.normalized().z) > 0.6
            fwd = (Vector(pts["eye"]) - hcv); fwd.z = 0
            tocam = (camw - hcv); tocam.z = 0
            if vert_face:
                a3v = math.degrees(f3_.angle(camw - hcv)) if (camw - hcv).length > 1e-4 else 0; info["face_angle3d"] = round(a3v); info["face_vertical"] = True
                if size in ("ECU", "CU", "MCU") and a3v > 100 and not dp.get("back_ok") and dp.get("placement") != "ots":
                    rep["issues"].append(f"{tag}: face hidden in {size} (3D face angle {a3v:.0f}°, face {'up' if f3_.z > 0 else 'down'})")
            elif fwd.length > 1e-4 and tocam.length > 1e-4:
                ang = math.degrees(fwd.angle(tocam)); info["face_angle"] = round(ang)
                if size in ("ECU", "CU", "MCU") and ang > 105 and not dp.get("back_ok") and dp.get("placement") != "ots":
                    rep["issues"].append(f"{tag}: back of head in {size} (face angle {ang:.0f}°)")
            # v4: 3D face visibility (head pitched down + high camera = we only see hair)
            f3 = (Vector(pts["eye"]) - hcv); c3 = (camw - hcv)
            if f3.length > 1e-4 and c3.length > 1e-4 and not vert_face:
                a3 = math.degrees(f3.angle(c3)); info["face_angle3d"] = round(a3)
                if size in ("ECU", "CU") and a3 > 95 and not dp.get("back_ok") and dp.get("placement") != "ots" and not any("back of head" in i for i in rep["issues"]):
                    rep["issues"].append(f"{tag}: face hidden in {size} (3D face angle {a3:.0f}°)")
        else:
            p3 = SC.point(q, subj, t); tgt = Vector(p3); c = proj(p3); info["center_xy"] = [round(c[0], 3), round(c[1], 3)]
            if not (0.0 < c[0] < 1.0 and 0.0 < c[1] < 1.0 and c[2] > 0):
                # v4.1: a rider POV of the viewer's OWN vehicle looks down the road (cammoves) -> the bike itself may leave frame
                at_ = SC.seqs[q][dp["pov_of"]]["attach"].at(t) if dp.get("placement") == "pov" and dp.get("pov_of") in SC.seqs[q] else None
                if at_ and at_[0] == "veh" and isinstance(subj, str) and subj.startswith("veh:" + at_[1]) and not dp.get("pov_look_at_subject"):
                    rep["warnings"].append(f"{tag}: rider POV looks ahead; own vehicle {subj} below frame (ok)")
                    # readability (G12) of a rider POV is judged on what the rider watches: the road 6 m ahead (headlight pool)
                    vp_, vy_, _ = SC.vehicle_state(q, at_[1], t); yr_ = math.radians(vy_)
                    ra_ = proj([vp_[0] - math.sin(yr_)*6.0, vp_[1] + math.cos(yr_)*6.0, vp_[2] + 0.05])
                    info["subject_xy"] = info["center_xy"]; info["center_xy"] = [round(ra_[0], 3), round(ra_[1], 3)]
                else: rep["issues"].append(f"{tag}: subject {subj} out of frame {info['center_xy']}")
        # v4.1 QA: a POV that stares at the floor / its own vehicle reads as an abstract frame (no head to project,
        # so the framing checks above never fired: 末班车 SH29). Wide/medium POV pitched below -40 deg = issue.
        if dp.get("placement") == "pov" and size not in ("INSERT", "ECU", "CU"):
            fv = cam.matrix_world.to_3x3() @ Vector((0, 0, -1)); pit = math.degrees(math.asin(max(-1, min(1, fv.z))))
            info["pitch"] = round(pit, 1)
            if pit < -40: rep["issues"].append(f"{tag}: pov looks down at the floor/own vehicle (pitch {pit:.0f}°)")
        # v3 multi-ray occlusion (centre counts double) + camera-inside-geometry
        right = cam.matrix_world.to_3x3() @ Vector((1, 0, 0)); upv = cam.matrix_world.to_3x3() @ Vector((0, 1, 0))
        rad = ACT[subj.split('.')[0]][1]['head_r'] if is_actor else 0.4*dp.get("subject_size", 0.5)
        # A virtual group-composition point has no physical surface to occlude.
        # Named subjects, secondary projection and whole-path collision checks remain.
        samples = [] if isinstance(subj, list) else [(tgt, 2)] + [(tgt + right*rad*0.8*sx + upv*rad*0.8*sy, 1) for sx, sy in ((1, 0), (-1, 0), (0, 1), (0, -1))]
        blocked, total, occn = 0, 0, set()
        for k_, (pt, w) in enumerate(samples):
            dirv = (pt - camw); dist = dirv.length; dirv.normalize(); total += w
            hit, loc, nrm, idx, obj, mtx = ray_skip(dg, camw + dirv*0.03, dirv, max(0.01, dist-0.08))
            if hit and not subj_owner_ok(subj, obj) and not (dp.get("placement") == "pov" and owner(obj) == dp.get("pov_of")):
                if k_ == 0 and nrm.dot(dirv) > 0.2 and (loc - camw).length < 0.6*dist:
                    rep["issues"].append(f"{tag}: camera inside {obj.name}"); info["inside"] = obj.name; blocked = total = 1; occn = set(); break
                blocked += w; occn.add(obj.name)
        cov = blocked/max(1, total); info["occlusion"] = round(cov, 2)
        if cov >= 0.4 or info.get("inside"):
            # v4 spring arm: free distance from the subject toward the camera before the first static (set) hit
            dv = (camw - tgt); dl = dv.length; dv.normalize(); o_ = tgt + dv*0.05; free = dl
            while True:
                hit2, loc2, _, _, ob2, _ = ray_skip(dg, o_, dv, max(0.01, dl - (o_ - tgt).length))
                if not hit2: break
                top2 = max((ob2.matrix_world @ Vector(cn)).z for cn in ob2.bound_box)
                if ob2.parent is None and ob2.name not in WILD and ob2.type == "MESH" and top2 > tgt.z + 0.3:   # walls, not tables
                    free = (loc2 - tgt).length; break
                o_ = loc2 + dv*0.02
            info["arm_frac"] = round(free/max(dl, 1e-3), 3)
        if occn:
            info["occluder"] = sorted(occn)
            if cov >= 0.4 and not dp.get("allow_occlusion"): rep["issues"].append(f"{tag}: subject occluded {cov:.0%} by {' '.join(sorted(occn))}")
        # v3 size check for props / vehicles / doors from projected bounding boxes
        if not is_actor and isinstance(subj, str) and "subject_size" in dp:
            objs = []
            nm = subj.split(":")[1].split(".")[0]
            if subj.startswith("prop:") and nm in PROP: objs = [PROP[nm]]
            if subj.startswith("veh:") and nm in VEH: objs = [o for o in VEH[nm][0].children_recursive if o.type == "MESH"]
            if subj.startswith("door:") and nm in DOOR: objs = [o for o in DOOR[nm][0].children if o.type == "MESH"]
            xs, ys = [], []
            for o in objs:
                for cn in o.bound_box:
                    v = world_to_camera_view(scn, cam, o.matrix_world @ Vector(cn))
                    if v.z > 0: xs.append(min(max(v.x, -0.5), 1.5)); ys.append(min(max(v.y, -0.5), 1.5))
            if xs:
                ext = max(max(ys)-min(ys), (max(xs)-min(xs))*16/9)   # extent in frame-height units
                ratio = ext/(1/2.2); info["size_ratio"] = round(ratio, 2)
                if not dp.get("size_free") and (ratio < 0.4 or ratio > 2.5): rep["issues"].append(f"{tag}: framing size off (subject extent {ext:.2f} of frame, expected ~0.45)")
        for extra in dp.get("also_in_frame", []):
            pe = proj(SC.point(q, extra, t))
            if not (0 < pe[0] < 1 and 0 < pe[1] < 1 and pe[2] > 0): rep["issues"].append(f"{tag}: secondary {extra} out of frame")
        info["cam"] = [round(x, 2) for x in camw]; info["lens"] = round(cam.data.lens, 1)
        rep["frames"][tag] = info
    # v4: per-frame camera intersection sweep (static set incl. floors, vehicles, actor bodies) + smoothness
    hid = HIDDEN.get(sid, set()); allp = [o for o in collide.solid_prims(sets, SC.loc.get(q), zlo=-1e9, zhi=1e9) if o["name"] not in hid]
    ents = SC.seqs[q]; bad = {}
    for k, c in enumerate(CAMRES.get(sid, [])):
        t = s["start"] + k/FPS; p = c["pos"]; hit = None
        for o in allp:
            if collide.inside3d(o, p, 0.02): hit = o["name"]; break
        if not hit:
            for vn, e in ents.items():
                own = None
                if dp.get("placement") == "pov":
                    at_ = SC.seqs[q][dp["pov_of"]]["attach"].at(t); own = at_[1] if at_ and at_[0] == "veh" else None
                if dp.get("placement") == "vehicle_mount": own = dp.get("vehicle")
                if e["kind"] == "vehicle" and vn != own:
                    vp, vy, _ = SC.vehicle_state(q, vn, t); L_, W_, H_ = sets["vehicles"][vn]["size"]
                    o = dict(name=vn, p=dict(type="box", center=[vp[0], vp[1], vp[2]+H_/2], size=[W_, L_, H_], rot=[0, 0, vy]), bot=vp[2], top=vp[2]+H_)
                    if sets["vehicles"][vn].get("type") == "boat":     # v6: open hull -> only below the floor is solid
                        _dr = sets["vehicles"][vn].get("draft", 0.2); _fl = sets["vehicles"][vn].get("floor", 0.12)
                        o = dict(name=vn, p=dict(type="box", center=[vp[0], vp[1], vp[2]-_dr+_fl/2], size=[W_*0.9, L_*0.9, _fl], rot=[0, 0, vy]), bot=vp[2]-_dr, top=vp[2]-_dr+_fl)
                    if collide.inside3d(o, p, 0.0): hit = vn; break
                    o2 = dict(o, p=dict(o["p"], size=[W_+1.6, L_+1.6, H_+0.8]), top=o["top"]+0.4)
                    p2_ = SC.vehicle_state(q, vn, t+0.1)[0]
                    if math.dist(vp, p2_) > 0.1 and collide.inside3d(o2, p, 0.0): hit = vn + "_near(<0.8m)"; break
                if e["kind"] == "actor" and not (dp.get("placement") == "pov" and dp.get("pov_of") == vn):
                    st = SC.actor_state(q, vn, t); hr = rig_dims(st["H"])["head_r"]
                    if math.dist(p, st["pts"]["head"]) < hr + 0.04 or (math.hypot(p[0]-st["pts"]["pelvis"][0], p[1]-st["pts"]["pelvis"][1]) < 0.16*st["H"]/1.75 and st["root"][2] < p[2] < st["pts"]["neck"][2]):
                        hit = vn + "_body"; break
        if not hit and SC.water(q) is not None:      # v6: lens below the (undulating) water surface
            W_ = SC.water(q); ar_ = W_.spec.get("area", [-1e9, -1e9, 1e9, 1e9])
            if ar_[0] <= p[0] <= ar_[2] and ar_[1] <= p[1] <= ar_[3] and (not W_.shore or W_.land_dist(p) < 0):
                if p[2] < SC.water_h(q, p[0], p[1], t) + 0.03: hit = "water_surface"
        if hit: bad.setdefault(hit, []).append(k)
    for h, ks in bad.items():
        if h == "water_surface": rep["issues"].append(f"sweep: camera under water ({len(ks)} frames, f{ks[0]}-f{ks[-1]})"); continue
        rep["issues"].append(f"sweep: camera inside {h} ({len(ks)} frames, f{ks[0]}-f{ks[-1]})")
    rep["cam_intersections"] = {h: len(ks) for h, ks in bad.items()}
    rep["cam_pushed_frames"] = CAMPUSH.get(sid, 0)
    # v4 axis side (G10): which side of the scene's dialogue axis the camera sits on at mid-shot
    ax = AXIS.get(q)
    subj_a = subj.split(".")[0] if is_actor else None
    if ax and dp.get("placement") != "pov" and subj_a in ax and size not in ("INSERT",) and all(a in SC.seqs[q] for a in ax):
        tm = AXIS_T.get(q, s["start"] + s["dur"]/2); A_ = SC.actor_state(q, ax[0], tm)["root"]; B_ = SC.actor_state(q, ax[1], tm)["root"]
        cm = CAMRES[sid][len(CAMRES[sid])//2]["pos"]
        cr = (B_[0]-A_[0])*(cm[1]-A_[1]) - (B_[1]-A_[1])*(cm[0]-A_[0])
        rep["axis_side"] = 1 if cr > 0 else -1
    for m in MFLAGS.get(sid, []):
        if not dp.get("motion_declared"): rep["issues"].append("smooth: " + m)
    # v5 G13 per-frame motion continuity (sampled on the SAME functions that are baked, every frame of the shot):
    # image-relevant motion per frame = camera translation/rotation + displacement of every actor point / vehicle /
    # prop / door that is inside the camera frustum. Frozen run = >= 6 consecutive frames (0.25 s) below threshold;
    # on-twos = motion alternating moving/still for >= 6 frames. Declared `static_reason` + nothing visible may hold.
    g = g13_series(sid, s, q)
    rep["g13"] = dict(frozen_runs=g["runs"], twos=g["twos"], min_motion=g["min"])
    if g["runs"] and not dp.get("static_reason"):
        rep["issues"].append(f"motion: frozen {len(g['runs'])} run(s), longest {max(r[1] for r in g['runs'])} frames @f{g['runs'][0][0]}")
    if g["twos"]: rep["issues"].append(f"motion: on-twos/irregular update @f{g['twos'][0]} ({len(g['twos'])} windows)")
    rep["cam_motion_flags"] = MFLAGS.get(sid, [])
    # v6.1: allow_occlusion permits a partly hidden subject (door crack, foreground) - not one that is never seen:
    # >= 95 % blocked at first, mid AND last = the lens is staring at the occluder (a static frame for the whole shot)
    fr_ = rep.get("frames", {})
    if dp.get("allow_occlusion") and fr_ and all(fr_.get(k, {}).get("occlusion", 0) >= 0.95 for k in ("first", "mid", "last")):
        occ_ = sorted({o for k in ("first", "mid", "last") for o in fr_[k].get("occluder", [])})
        rep["issues"].append(f"last: subject never visible (allow_occlusion, occluded all shot) by {' '.join(occ_)}")
    fh = [i for i in rep["issues"] if "face hidden" in i]
    if len(fh) == 1:     # v4: one sampled frame (e.g. the start of a turn-to-camera reveal) is a warning, not a failure
        rep["issues"].remove(fh[0]); rep["warnings"].append(fh[0])
    if "camera_contract" in dp:
        cr_ = camera_contract.evaluate(dp, CAMRES[sid], FPS, SC, q, s["start"])
        rep["camera_execution"] = cr_
        rep["issues"].extend("camera contract: " + e for e in cr_["errors"])
    return rep

def g13_series(sid, s, q):
    res = CAMRES[sid]; ents = SC.seqs[q]; n = len(res)
    def vis(c, p):
        f = [c["aim"][i]-c["pos"][i] for i in range(3)]; L = math.sqrt(sum(x*x for x in f)) or 1; f = [x/L for x in f]
        d = [p[i]-c["pos"][i] for i in range(3)]; z = sum(d[i]*f[i] for i in range(3))
        if z <= 0.05: return False
        hf = math.atan(cammoves.SENSOR_W/2/max(1.0, c["lens"])); h = math.hypot(*d)
        ang = math.acos(max(-1, min(1, z/h))) if h > 1e-6 else 0
        return ang < hf*1.15
    def pts_at(t):
        out = []
        for nm, e in ents.items():
            try:
                if e["kind"] == "actor":
                    st = SC.actor_state(q, nm, t); out += [("a:" + nm + k, st["pts"][k]) for k in ("head", "eye", "pelvis") if k in st["pts"]]
                elif e["kind"] == "vehicle": out.append(("v:" + nm, SC.vehicle_state(q, nm, t)[0]))
                elif nm in PROP: out.append(("p:" + nm, SC.where(q, ents, nm, t)))
                elif nm in DOOR: out.append(("d:" + nm, [e["ang"].at(t)*0.015, 0, 0]))    # 1 deg ~ 1.5 cm at the door edge
            except Exception: pass
        return dict(out)
    prev = pts_at(s["start"]); mot = []
    for k in range(1, n):
        t = s["start"] + k/FPS; cur = pts_at(t); c0, c1 = res[k-1], res[k]
        m = max(math.dist(c0["pos"], c1["pos"])/0.0002, max(abs(c0["rot"][j]-c1["rot"][j]) for j in range(3))/math.radians(0.004))
        for key, p in cur.items():
            if key in prev and (vis(c1, p) or key.startswith("d:")): m = max(m, math.dist(prev[key], p)/0.0002)
        mot.append(m); prev = cur
    still = [x < 1.0 for x in mot]; runs = []; k = 0
    while k < len(still):
        if still[k]:
            k2 = k
            while k2 < len(still) and still[k2]: k2 += 1
            if k2 - k >= 6: runs.append((k, k2 - k))
            k = k2
        else: k += 1
    twos = [k for k in range(0, len(still) - 6) if all(still[k+j] != still[k+j+1] for j in range(5))]
    return dict(runs=runs, twos=twos[:20], min=round(min(mot or [0]), 2))
CONSTRAINED = ("fixed", "ots", "vehicle_mount", "pov")
def occluders(rep):
    import re
    out = set()
    for i in rep["issues"]:
        m = re.search(r"occluded (?:\d+% )?by (.+)$", i) or re.search(r"camera inside (\S+)", i)
        if m: out.update(m.group(1).split())
    return out
def _legacy_autofix(sid, rep, dp):
    """v2 skill-owned correction policy (no human tuning). Returns (new_dp, changes) or (None, [])."""
    nd = dict(dp); changed = []
    if any("camera under water" in i for i in rep["issues"]) and nd.get("_dry", 0) < 4:
        # v6: lens dipped below the swell -> raise it (free cameras by elevation, fixed / mounted ones by height)
        nd["_dry"] = nd.get("_dry", 0) + 1; pl_ = nd.get("placement", "front")
        if pl_ == "fixed": nd["pos"] = [nd["pos"][0], nd["pos"][1], nd["pos"][2] + 0.35]; changed.append("camera under water -> fixed pos +0.35 m")
        elif pl_ == "vehicle_mount": m = nd.get("mount", [0, -6, 2]); nd["mount"] = [m[0], m[1], m[2] + 0.35]; changed.append("camera under water -> mount +0.35 m")
        elif pl_ not in CONSTRAINED:
            e0 = nd.get("elev", cammoves.ELEV.get(nd.get("height", "eye"), 0) if isinstance(nd.get("height", "eye"), str) else 0)
            nd["elev"] = e0 + 6; changed.append(f"camera under water -> elev {nd['elev']}")
        if changed: return nd, changed
    occ = {o for o in occluders(rep) if o != "under"}
    wild = {o for o in occ if o in WILD}
    if wild:
        HIDDEN.setdefault(sid, set()).update(wild); changed.append("hide wild " + ",".join(sorted(wild)))
        return nd, changed            # re-check after removing wild walls first
    if occ:
        fr = [f.get("arm_frac") for f in rep["frames"].values() if f.get("arm_frac") is not None and f["arm_frac"] < 0.95]
        if fr and min(fr)*0.8 >= 0.45 and nd.get("placement", "front") not in CONSTRAINED and nd.get("_arm", 0) < 2:
            # v4 spring arm (game-camera rule): pull the camera in front of the first wall between it and the subject,
            # shortening the lens by the same factor so the framing size is kept
            k = max(0.2, min(fr)*0.8); nd["_arm"] = nd.get("_arm", 0) + 1
            nd["distance_mul"] = round(nd.get("distance_mul", 1.0)*k, 3); nd["lens_mm"] = round(max(12, nd.get("lens_mm", 35)*k), 1)
            changed.append(f"spring arm: camera pulled in front of the wall (distance x{k:.2f}, lens {nd['lens_mm']}mm)"); return nd, changed
        if nd.get("placement", "front") not in CONSTRAINED:
            # search the nearest clean azimuth/elevation instead of blind increments
            tried = nd.setdefault("_tried", [])
            for daz, de in ((20, 0), (-20, 0), (40, 0), (-40, 0), (0, 15), (70, 0), (-70, 0), (100, 0), (-100, 0), (30, 25), (-30, 25), (140, 0), (-140, 0)):
                if (daz, de) in tried: continue
                tried.append((daz, de)); base = DP[sid]
                nd["azimuth"] = base.get("azimuth", 0) + daz
                if de: nd["elev"] = cammoves.ELEV.get(base.get("height", "eye"), 0) + de if isinstance(base.get("height", "eye"), str) else de
                changed.append(f"search az{daz:+d} el{de:+d}"); break
        elif nd.get("placement") == "fixed":
            # v4: orbit the fixed position around the subject's mid-shot position (same distance, same or higher
            # height) instead of sliding it toward the subject (which used to drop the tripod into the vehicle's path)
            s_ = next(x for x in timing["shots"] if x["id"] == sid); base = DP[sid]["pos"]
            tgt = SC.point(s_["seq"], nd["subject"], s_["start"] + s_["dur"]/2)
            tried = nd.setdefault("_tried", [])
            for daz, dz in ((25, 0), (-25, 0), (50, 0), (-50, 0), (0, 1.5), (80, 0), (-80, 0), (25, 2.5), (-25, 2.5)):
                if (daz, dz) in tried: continue
                tried.append((daz, dz)); a = math.radians(daz); dx, dy = base[0]-tgt[0], base[1]-tgt[1]
                nd["pos"] = [tgt[0] + dx*math.cos(a) - dy*math.sin(a), tgt[1] + dx*math.sin(a) + dy*math.cos(a), base[2] + dz]
                changed.append(f"fixed cam orbit {daz:+d}° dz{dz:+.1f} around subject"); break
        elif nd.get("placement") == "ots":
            nd["ots_back"] = max(0.25, nd.get("ots_back", 0.45) - 0.15); changed.append("ots tighter to shoulder")
        else:
            m = nd.get("mount", [0, -6, 2]); nd["mount"] = [m[0], m[1], m[2] + 0.5]; changed.append("mount +0.5 m up")
    if any("face hidden" in i for i in rep["issues"]) and nd.get("placement", "front") not in CONSTRAINED and not nd.get("_lowered"):
        nd["_lowered"] = True; nd["elev"] = -10; changed.append("face hidden from above -> camera 10° below eye line")
        return nd, changed
    if any("back of head" in i for i in rep["issues"]) and nd.get("placement", "front") not in CONSTRAINED and nd.get("facing_at") is None:
        nd["facing_at"] = 0.5; changed.append("azimuth relative to facing at mid-shot (actor turned)")
        return nd, changed
    if any(i.startswith("smooth: camera jolt: 摇摄") or "急停" in i for i in rep["issues"]) and DP_SUBJ_MOVES.get(sid) and nd.get("placement", "front") not in CONSTRAINED \
            and nd.get("distance_mul", 1.0) < 3.0 and nd.get("_far", 0) < 2:
        # a locked/panning camera too close to a fast subject: only distance (and a longer lens) lowers the pan rate
        nd["distance_mul"] = round(nd.get("distance_mul", 1.0)*1.6, 3); nd["lens_mm"] = round(nd.get("lens_mm", 35)*1.6, 1); nd["_far"] = nd.get("_far", 0) + 1
        changed.append(f"pan too fast for a close camera -> distance x1.6 + lens {nd['lens_mm']}mm"); return nd, changed
    if any(i.startswith("smooth:") for i in rep["issues"]) and nd.get("smooth", 4.0) >= 14 and rep.get("cam_pushed_frames", 0) > 0 \
            and nd.get("placement", "front") not in CONSTRAINED:
        # v4: the jolt comes from pushing the lens out of set geometry (e.g. a crane through a shelter roof):
        # smoothing cannot remove it -> move the whole set-up to a clear azimuth instead
        tried = nd.setdefault("_tried", [])
        for daz in (25, -25, 50, -50, 80, -80):
            if (daz, 0) in tried: continue
            tried.append((daz, 0)); nd["azimuth"] = DP[sid].get("azimuth", 0) + daz
            changed.append(f"lens pushed out of geometry {rep['cam_pushed_frames']} frames -> clear azimuth {daz:+d}"); return nd, changed
    if any(i.startswith("smooth:") for i in rep["issues"]) and nd.get("smooth", 4.0) < 14:
        nd["smooth"] = round(min(14, nd.get("smooth", 4.0)*1.8), 1); changed.append(f"camera path smoothing sigma -> {nd['smooth']} frames")
    if any(i.startswith("motion: frozen") for i in rep["issues"]) and not nd.get("static_reason") and nd.get("drift", 0.04) < 0.16:
        nd["drift"] = round(nd.get("drift", 0.04)*2, 3); changed.append(f"frozen frames -> living-camera drift {nd['drift']}")
    sizes = [f.get("size_ratio") for f in rep["frames"].values() if f.get("size_ratio")]
    if any("framing size off" in i for i in rep["issues"]) and sizes and (not occ or sum(1 for i in rep["issues"] if "occluded" in i) <= 1) and not any("inside" in i for i in rep["issues"]):
        r = sorted(sizes)[len(sizes)//2]
        if nd.get("placement", "front") in CONSTRAINED:
            nd["lens_mm"] = round(min(300, max(12, nd.get("lens_mm", 35)/r)), 1); changed.append(f"lens -> {nd['lens_mm']}mm (position constrained)")
        else:
            nd["distance_mul"] = round(nd.get("distance_mul", 1.0)*r, 3); changed.append(f"distance_mul -> {nd['distance_mul']}")
    if any("out of frame" in i and "secondary" not in i for i in rep["issues"]):
        if nd.get("screen_x", 0.5) != 0.5: nd["screen_x"] = 0.5; changed.append("screen_x -> 0.5")
        if nd.get("lag"): nd["lag"] = 0; changed.append("lag -> 0")
    if any("secondary" in i for i in rep["issues"]) and not nd.get("_widened"):
        nd["_widened"] = True
        if nd.get("placement", "front") in CONSTRAINED: nd["lens_mm"] = round(nd.get("lens_mm", 35)/1.4, 1); changed.append("lens /1.4 for secondary")
        else: nd["distance_mul"] = round(nd.get("distance_mul", 1.0)*1.4, 3); changed.append("widen 1.4 for secondary")
        nd["size_free"] = True
    return (nd, changed) if changed else (None, [])

CONTRACT_REJECTIONS = {}

def autofix(sid, rep, dp):
    if "camera_contract" not in dp:
        return _legacy_autofix(sid, rep, dp)
    hidden_before = set(HIDDEN.get(sid, set()))
    def restore(value): HIDDEN[sid] = set(value)
    nd, changes, denied = camera_contract.propose(dp, lambda value: _legacy_autofix(sid, rep, value), hidden_before, restore)
    if not camera_contract.allowed(dp, "allow_hide_wild") and set(HIDDEN.get(sid, set())) != hidden_before:
        restore(hidden_before)
        denied = dict(fields=["hidden_wild"], proposal=changes)
        nd, changes = None, []
    if denied: CONTRACT_REJECTIONS.setdefault(sid, []).append(denied)
    return nd, changes

def issue_score(rep):
    return sum(5 if i.startswith("sweep:") else 4 if i.startswith("motion:") else 3 if ("inside" in i or "occluded" in i or "out of frame" in i) and "secondary" not in i else 1 for i in rep["issues"])
AXIS = {}
for sc_ in director.get("scenes", []):
    if sc_.get("axis"):
        for q_ in sc_.get("seqs", []) or {x["seq"] for x in director["shots"] if x.get("beat") in {b["beat"] for b in sc_.get("emotional_curve", [])}}:
            AXIS[q_] = sc_["axis"]
AXIS_T = {}
for x in timing["shots"]:
    if x["lines"] and x["seq"] not in AXIS_T: AXIS_T[x["seq"]] = x["start"] + x["lines"][0]["at"]
DP_RUN = {}
report = {"shots": [], "speed": []}
shot_ids = [s["id"] for s in timing["shots"] if not ONLY or s["id"] in ONLY]
progress("camera_qa", 0, len(shot_ids), "shots", "solve cameras and check framing", force=True)
for _camera_index, sid in enumerate(shot_ids):
    dp = DP[sid]; hist = []
    best = None
    for it in range(14 if not DP[sid].get("no_autofix") else 1):
        progress("camera_qa", _camera_index, len(shot_ids), "shots", f"{sid}; candidate {it + 1}")
        DP_RUN[sid] = dp
        cam = key_camera(sid, solve_shot(sid, dp)); rep = check_shot(sid, cam)
        score = issue_score(rep)
        if best is None or score < best[0]: best = (score, dp, rep, list(HIDDEN.get(sid, [])))
        if not rep["issues"] or it == 13: break
        nd, ch = autofix(sid, rep, dp)
        if not nd: break
        hist.append(dict(iter=it, issues=rep["issues"], fix=ch)); dp = nd
    if best and rep["issues"] and best[0] < issue_score(rep):
        dp, rep = best[1], best[2]; HIDDEN[sid] = set(best[3]); DP_RUN[sid] = dp; cam = key_camera(sid, solve_shot(sid, dp)); rep = check_shot(sid, cam)
        hist.append(dict(iter="best", issues=rep["issues"], fix=["revert to best-scoring candidate"]))
    rep["autofix"] = hist; rep["final_dp_overrides"] = {k: dp[k] for k in dp if dp.get(k) != DP[sid].get(k) and not k.startswith("_")}
    rep["hidden_wild"] = sorted(HIDDEN.get(sid, []))
    report["shots"].append(rep)
    print("CHECK", sid, "issues:", rep["issues"], "fixes:", [h["fix"] for h in hist], flush=True)
    progress("camera_qa", _camera_index + 1, len(shot_ids), "shots", sid, force=True)
progress("scene_qa", 0, 5, "groups", "speed measurements", force=True)
# speed measurement from baked objects (finite differences on evaluated positions)
for sl in SC.speed_log:
    seq_shots = [s for s in timing["shots"] if s["seq"] == sl["seq"]]
    meas = []
    for s in seq_shots:
        for k in range(s["frames"]-1):
            t = s["start"] + k/FPS
            if sl["t0"] <= t and t + 1/FPS <= sl["t1"] + 1e-6:     # v6: never difference across into the NEXT event (board hop)
                ents = SC.seqs[sl["seq"]]
                if sl["kind"] == "door_mean_deg_s": continue
                if ents[sl["ent"]]["kind"] == "actor":
                    a = SC.actor_state(sl["seq"], sl["ent"], t)["root"]; b = SC.actor_state(sl["seq"], sl["ent"], t+1/FPS)["root"]
                elif ents[sl["ent"]]["kind"] == "vehicle":
                    a = SC.vehicle_state(sl["seq"], sl["ent"], t)[0]; b = SC.vehicle_state(sl["seq"], sl["ent"], t+1/FPS)[0]
                else:
                    a = SC.where(sl["seq"], ents, sl["ent"], t); b = SC.where(sl["seq"], ents, sl["ent"], t+1/FPS)
                meas.append(math.dist(a, b)*FPS)
    on_screen = bool(meas)
    pk = max(meas) if meas else None
    ent = dict(sl); ent["measured_peak"] = round(pk, 2) if pk else None; ent["on_screen"] = on_screen
    vb = motion.VERBS.get(sl.get("verb") or "", {}); ent["table_nominal"] = vb.get("v") or vb.get("omega")
    if sl["kind"] == "door_mean_deg_s": ent["measured_peak"] = round(sl["expected"], 1); ent["on_screen"] = True
    report["speed"].append(ent)
report["markers"] = SC.markers; report["sfx"] = SC.sfx
progress("scene_qa", 1, 5, "groups", "speed measurements complete", force=True)
# v3: vehicle-vs-actor collision sweep (a moving vehicle passing within 1.2 m of a standing actor)
coll = []
for s in timing["shots"]:
    q = s["seq"]; ents = SC.seqs[q]
    vehs = [n for n, e in ents.items() if e["kind"] == "vehicle"]; acts = [n for n, e in ents.items() if e["kind"] == "actor"]
    for k in range(0, s["frames"], 3):
        t = s["start"] + k/FPS
        for vn in vehs:
            p0 = SC.vehicle_state(q, vn, t)[0]; p1 = SC.vehicle_state(q, vn, t + 0.1)[0]
            v = math.dist(p0, p1)*10
            if v < 0.8: continue
            L_, W_, _ = sets["vehicles"][vn]["size"]; yaw = math.radians(SC.vehicle_state(q, vn, t)[1])
            for an in acts:
                att = ents[an]["attach"].at(t)
                if att and att[0] == "veh": continue
                r = SC.actor_state(q, an, t)["root"]; dx, dy = r[0]-p0[0], r[1]-p0[1]
                # The old ground-vehicle check compared XY only. Flying carriers need vertical separation
                # and actual meshes near intentional boarding/catch contact.
                if p0[2]+sets['vehicles'][vn]['size'][2] < r[2] or r[2]+sets['actors'][an]['height'] < p0[2]:continue
                if vn in CUSTOM_VEH:
                    scn.frame_set(s['gstart']+k);bpy.context.view_layer.update()
                    from mathutils.bvhtree import BVHTree
                    def _mesh_tree(objects):
                        vv=[];pp=[]
                        for ob in objects:
                            if ob.type!='MESH':continue
                            start=len(vv);vv.extend(ob.matrix_world@v.co for v in ob.data.vertices);pp.extend(tuple(start+i for i in f.vertices) for f in ob.data.polygons)
                        return BVHTree.FromPolygons(vv,pp)
                    carrier=_mesh_tree(CUSTOM_VEH[vn]['root'].children_recursive)
                    actor=_mesh_tree(ACT[an][0]['root'].children_recursive)
                    if not carrier.overlap(actor):continue
                lx = dx*math.cos(-yaw) - dy*math.sin(-yaw); ly = dx*math.sin(-yaw) + dy*math.cos(-yaw)
                if abs(lx) < W_/2 + 0.4 and abs(ly) < L_/2 + 0.4:
                    coll.append(f"{s['id']} t={t:.2f}: {vn} ({v:.1f} m/s) 碰到 {an}"); break
report["collisions"] = sorted(set(coll))[:40]
# v4: every animated actor / vehicle vs static set geometry, per frame (fail = must fix) + planner log
report["entity_intersections"] = collide.summarize(collide.sweep_entities(SC, timing))
report["path_reroutes"] = SC.reroutes
report["motivated_holds"] = MOTIVATED
aw = []
win = {s["id"]: (s["seq"], s["start"], s["start"] + s["dur"]) for s in timing["shots"]}
for ev in SC.events:
    if ev.get("show_in") and ev["show_in"] in win:
        q, a, z = win[ev["show_in"]]
        ok = a <= ev["t0"] and ev["t1"] <= z
        if ev.get("cut_on_action"): ok = a - 0.6 <= ev["t0"] and a < ev["t1"] <= z      # v4: cut on action (starts in the previous shot, lands here)
        aw.append(f'{ev["show_in"]} {ev["ent"]}.{ev["op"]} [{ev["t0"]:.2f},{ev["t1"]:.2f}] in [{a:.2f},{z:.2f}] ' + ("OK" if ok else "OUTSIDE"))
report["action_window"] = aw + timing.get("notes", [])
progress("scene_qa", 2, 5, "groups", "collisions and intersections complete", force=True)
# v6 water / boat / transition report (consumed by accept.py spec checks and QA)
wr = []
for q_ in blk["sequences"]:
    qid_ = q_["id"]; ents_ = SC.seqs[qid_]
    for sw in ents_.get("~water", {}).get("swashes", []):
        r_ = SC.water_run(qid_, sw["ta"]); R_ = sw["R"]()
        wr.append(dict(seq=qid_, t=round(sw["ta"], 2), front=round(r_, 2), required=round(R_, 2), reaches=r_ >= R_ - 0.02))
report["water_reach"] = wr
vf = {}
for s_ in timing["shots"]:
    q_ = s_["seq"]
    for vn, e_ in SC.seqs[q_].items():
        if e_["kind"] != "vehicle" or sets["vehicles"][vn].get("type") != "boat": continue
        d_ = vf.setdefault(vn, dict(z=[], pitch=[], roll=[]))
        for k in range(0, s_["frames"], 2):
            p_, y_, pi_, ro_ = SC.vehicle_full(q_, vn, s_["start"] + k/FPS); d_["z"].append(p_[2]); d_["pitch"].append(pi_); d_["roll"].append(ro_)
report["vehicle_float"] = {vn: dict(z_range=round(max(d_["z"])-min(d_["z"]), 3), pitch_range=round(max(d_["pitch"])-min(d_["pitch"]), 2),
                                    roll_range=round(max(d_["roll"])-min(d_["roll"]), 2), wheels=0, type="boat") for vn, d_ in vf.items() if d_["z"]}
tp = []
for q_ in blk["sequences"]:
    qid_ = q_["id"]; ents_ = SC.seqs[qid_]; sh_ = [s_ for s_ in timing["shots"] if s_["seq"] == qid_]
    if not sh_: continue
    ta_, tb_ = min(s_["start"] for s_ in sh_), max(s_["start"] + s_["dur"] for s_ in sh_)
    places = {}
    for tr_ in q_["tracks"]:
        if "actor" in tr_:
            for ev_ in tr_["events"]:
                if ev_.get("op") == "place":
                    try: places.setdefault(tr_["actor"], []).append(SC.T(q_, ev_.get("t", 0)))
                    except Exception: pass
    for an, e_ in ents_.items():
        if e_["kind"] != "actor": continue
        prev = None; worst = (0.0, None)
        for k in range(int((tb_ - ta_)*FPS) + 1):
            t_ = ta_ + k/FPS; r_ = SC.actor_state(qid_, an, t_)["root"]; at_ = e_["attach"].at(t_)
            if prev is not None:
                d_ = math.dist(prev[0], r_)
                if at_ and at_[0] == "veh" and prev[1] and prev[1][:2] == at_[:2]:     # riding: measure relative to the seat
                    s1 = SC.veh_point(qid_, ents_, at_[1], at_[2], t_); s0 = SC.veh_point(qid_, ents_, at_[1], at_[2], t_ - 1/FPS)
                    d_ = math.dist([r_[i_]-s1[i_] for i_ in range(3)], [prev[0][i_]-s0[i_] for i_ in range(3)])
                if any(abs(t_ - tp_) < 1.5/FPS for tp_ in places.get(an, [])): d_ = 0.0     # explicit place = authored cut
                if d_ > worst[0]: worst = (d_, round(t_, 2))
            prev = (r_, at_)
        tp.append(dict(seq=qid_, actor=an, max_step=round(worst[0], 3), at=worst[1], teleport=worst[0] > 0.35))
report["root_steps"] = tp
progress("scene_qa", 3, 5, "groups", "water, boats and transitions complete", force=True)
# ------------------------------------------------------------------ v7 crowd / traffic (built BEFORE the G13 proxy check: the crowd is life-layer motion
# that the near-dup check should see; sightlines use the solved camera paths, CAMPATH is refreshed by any re-key)
_NF = max(x["gend"] for x in timing["shots"]) + 1
_F2S = {}
for _s in timing["shots"]:
    for _f in range(_s["gstart"], _s["gend"] + 1): _F2S[_f] = _s
def _seq_ents(q):
    return [a for a in sets["actors"] if a in SC.seqs[q]], [v for v in sets.get("vehicles", {}) if v in SC.seqs[q]]
_HCACHE = {}
def _heroes_at(f, loc):
    s_ = _F2S.get(f)
    if not s_ or SC.loc.get(s_["seq"]) != loc: return []
    if f in _HCACHE: return _HCACHE[f]
    q = s_["seq"]; t = s_["start"] + (f - s_["gstart"])/FPS; acts, vehs = _seq_ents(q); out = []
    for a in acts:
        try: p_ = SC.point(q, a + ".head", t); out.append((p_[0], p_[1], 0.35))
        except Exception: pass
    for v in vehs:
        try: p_ = SC.point(q, "veh:" + v, t); out.append((p_[0], p_[1], max(sets["vehicles"][v]["size"][:2])/2 + 0.3))
        except Exception: pass
    _HCACHE[f] = out; return out
def _sight_at(f, loc):
    s_ = _F2S.get(f)
    if not s_ or SC.loc.get(s_["seq"]) != loc or s_["id"] not in CAMPATH: return []
    k = f - s_["gstart"]; cp = CAMPATH[s_["id"]]; c = cp[min(k, len(cp)-1)]; t = s_["start"] + k/FPS
    out = []
    for subj in [DP_RUN.get(s_["id"], DP[s_["id"]])["subject"]] + list(DP[s_["id"]].get("also_in_frame", [])):
        try: sp_ = SC.point(s_["seq"], subj, t); out.append(((c[0], c[1]), (sp_[0], sp_[1])))
        except Exception: pass
    return out
EXTRAS = []; TRAFFIC = []
for lid, L in sets["locations"].items():
    if not (L.get("crowd") or L.get("traffic")): continue
    TRAFFIC_L = crowdmod.traffic_tracks(L.get("traffic"), _NF, FPS, lambda f, lid=lid: _heroes_at(f, lid))
    lanes = [(sp["lane"], 1.3) for sp in L.get("traffic", [])]
    def _h2(f, lid=lid, TL=TRAFFIC_L):
        out = list(_heroes_at(f, lid))
        for tr in TL:
            if f in tr["frames"]: x, y, _ = tr["frames"][f]; out.append((x, y, tr["L"]/2 + 0.3))
        return out
    solid_ = collide.solid_prims(sets, lid)
    EX_L = crowdmod.crowd_tracks(L.get("crowd"), solid_, _NF, FPS, _h2, lambda f, lid=lid: _sight_at(f, lid), lanes)
    for ex in EX_L:
        ex["loc"] = lid
        if not ex["placed"]: continue
        hh = ex["h"]; r0 = empty(f"{lid}_{ex['name']}")
        box(f"{lid}_{ex['name']}_body", (0, 0, hh*0.42), (0.4, 0.26, hh*0.84), kits.EXTRA_GREY, r0)
        sph(f"{lid}_{ex['name']}_head", (0, 0, hh*0.84 + 0.12), 0.12, "#a6a6a6", r0)
        for f, (x, y, yaw) in enumerate(ex["frames"]):
            r0.location = (x, y, 0.012*math.sin(2*math.pi*1.8*f/FPS + hash(ex["name"]) % 7)); r0.rotation_euler = (0, 0, math.radians(yaw))
            r0.keyframe_insert("location", frame=f); r0.keyframe_insert("rotation_euler", frame=f)
    for tr in TRAFFIC_L:
        tr["loc"] = lid
        if not tr["placed"]: continue
        r0 = empty(f"{lid}_{tr['name']}"); Lc, Wc = tr["L"], tr["W"]; parts = []
        parts.append(box(f"{lid}_{tr['name']}_body", (0, 0, 0.25 + 0.45), (Wc, Lc, 0.85), tr["color"], r0))
        parts.append(box(f"{lid}_{tr['name']}_cabin", (0, -Lc*0.08, 1.3), (Wc*0.9, Lc*0.5, 0.5), "#a9b6c2", r0))
        for sx in (-1, 1):
            parts.append(box(f"{lid}_{tr['name']}_hl{sx}", (sx*Wc*0.32, Lc/2 + 0.02, 0.6), (0.35, 0.06, 0.18), "#fff6d0", r0, emit=2.0))
            parts.append(box(f"{lid}_{tr['name']}_tl{sx}", (sx*Wc*0.34, -Lc/2 - 0.02, 0.65), (0.32, 0.06, 0.2), kits.REAR_RED, r0))
        parts.append(box(f"{lid}_{tr['name']}_grille", (0, Lc/2 + 0.03, 0.5), (Wc*0.35, 0.06, 0.2), "#1a1a1a", r0))
        for k, (x, y) in enumerate([(-Wc/2, Lc*0.33), (Wc/2, Lc*0.33), (-Wc/2, -Lc*0.33), (Wc/2, -Lc*0.33)]):
            parts.append(cyl(f"{lid}_{tr['name']}_w{k}", (x, y, 0.3), 0.3, 0.2, "#111111", r0, axis="x"))
        fk = sorted(tr["frames"])
        for f in range(_NF):
            on = f in tr["frames"]
            if on: x, y, yaw = tr["frames"][f]; r0.location = (x, y, 0); r0.rotation_euler = (0, 0, math.radians(yaw))
            else: r0.location = (0, 0, -50)                         # parked out of the world before/after its pass
            r0.keyframe_insert("location", frame=f); r0.keyframe_insert("rotation_euler", frame=f)
    EXTRAS += EX_L; TRAFFIC += TRAFFIC_L
progress("scene_qa", 4, 5, "groups", "crowd and traffic complete", force=True)
# ------------------------------------------------------------------ v7.1 head attachment check (G6)
# measured on the real mesh vertices per sampled frame, world matrices rebuilt through the parent chain (a part hidden
# for a POV shot is not re-evaluated by the depsgraph, its matrix_world is stale):
#   gap  = head-sphere bottom minus neck-block top, along the neck axis   -> detached if > 3 cm
#   root = neck-block bottom above the torso top, along the torso axis     -> detached if > 3 cm
#   sink = head-sphere bottom minus torso top, along the torso axis        -> sunk into the body if < -3 cm
def _mw(o): return (_mw(o.parent) if o.parent else Matrix.Identity(4)) @ o.matrix_parent_inverse @ o.matrix_basis if o.type == "MESH" else o.matrix_world
def _face(o, sign):
    M = _mw(o); up = (M.to_3x3() @ Vector((0, 0, 1))).normalized(); vs = [M @ v.co for v in o.data.vertices if v.co.z*sign > 0]
    return sum(vs, Vector())/len(vs), up
HEAD_ATTACH = {}
for s_ in timing["shots"]:
    acts_ = [a for a in sets["actors"] if a in SC.seqs[s_["seq"]]]
    if not acts_: continue
    for f in sorted(set(list(range(s_["gstart"], s_["gend"] + 1, 6)) + [s_["gend"]])):
        scn.frame_set(f)
        for an in acts_:
            if an in CUSTOM_ACT:
                from mathutils.bvhtree import BVHTree
                bpy.context.view_layer.update();nodes=CUSTOM_ACT[an];distances=[]
                for aa,bb in sets['actors'][an]['proxy_geometry'].get('attachment_links',[['torso','neckc'],['neckc','head']]):
                    oa,ob=nodes[aa],nodes[bb];va=[oa.matrix_world@v.co for v in oa.data.vertices];vb=[ob.matrix_world@v.co for v in ob.data.vertices]
                    ta=BVHTree.FromPolygons(va,[list(x.vertices) for x in oa.data.polygons]);tb=BVHTree.FromPolygons(vb,[list(x.vertices) for x in ob.data.polygons])
                    distances.append(0 if ta.overlap(tb) else min([tb.find_nearest(v)[3] for v in va]+[ta.find_nearest(v)[3] for v in vb]))
                sep=max(distances);h=HEAD_ATTACH.setdefault(an,dict(max_sep=0,min_sink=0,frames=0,fails=[],method='actual_mesh_component_links_not_human_neck_formula'));h['frames']+=1;h['max_sep']=max(h['max_sep'],sep)
                if sep>.03:h['fails'].append(dict(shot=s_['id'],frame=f,sep=sep,sink=0))
                continue
            ho = bpy.data.objects[f"{an}_head"]; M = _mw(ho); hv = [M @ v.co for v in ho.data.vertices]; hc = sum(hv, Vector())/len(hv); hr = max((v - hc).length for v in hv)
            tt, tup = _face(bpy.data.objects[f"{an}_torso"], 1); nt, nup = _face(bpy.data.objects[f"{an}_neckc"], 1); nb, _ = _face(bpy.data.objects[f"{an}_neckc"], -1)
            gap = ((hc - nup*hr) - nt).dot(nup)
            root = (nb - tt).dot(tup); sink = ((hc - tup*hr) - tt).dot(tup); sep = max(gap, root)
            h = HEAD_ATTACH.setdefault(an, dict(max_sep=-9.0, min_sink=9.0, frames=0, fails=[]))
            h["frames"] += 1; h["max_sep"] = round(max(h["max_sep"], sep), 4); h["min_sink"] = round(min(h["min_sink"], sink), 4)
            if (sep > 0.03 or sink < -0.03) and len(h["fails"]) < 10: h["fails"].append(dict(shot=s_["id"], frame=f, sep=round(sep, 3), sink=round(sink, 3)))
report["head_attach"] = HEAD_ATTACH
import review_scale
if review_scale.enabled(P):
    scale_geometry=review_scale.measure_blender(P,timing,set(shot_ids))
    with open(os.path.join(OUT,'scale_geometry.json'),'w',encoding='utf-8') as scale_file:json.dump(scale_geometry,scale_file,ensure_ascii=False,indent=2)
    report['physical_scale']=scale_geometry
for an, h in HEAD_ATTACH.items():
    for fl in h["fails"]:
        r_ = next(x for x in report["shots"] if x["id"] == fl["shot"])
        r_.setdefault("issues", []).append(f"proxy: head {'detached' if fl['sep'] > 0.03 else 'sunk into body'} ({an} f{fl['frame']} sep {fl['sep']} m, sink {fl['sink']} m)")
print("HEAD_ATTACH", {an: (h["frames"], h["max_sep"], h["min_sink"], len(h["fails"])) for an, h in HEAD_ATTACH.items()}, flush=True)
progress("scene_qa", 5, 5, "groups", "head attachment complete", force=True)
# ------------------------------------------------------------------ v6.1 rendered near-duplicate check (G13)
# The sampled G13 above only proves that SOMETHING moves; the viewer sees PIXELS. Every shot is rendered as a 320x180
# motion proxy (Workbench, same exposure), reduced to 160x90 luma, and measured exactly like work/framediff.py:
#   near-dup run = >= 8 consecutive frame pairs with mean |diff| < 0.15 (0..255)
#   mpdecimate estimate = frames a default ffmpeg mpdecimate would drop (vs the last kept frame; conservative on proxies)
# A failing shot gets CREEP (constant push + slow pan on top of its moves, any placement) at escalating levels and is
# re-solved, re-checked and re-measured. Frames are never frozen, duplicated or padded.
HOLD_FEELS = ("拖长到不适", "hold", "定格感")   # director explicitly asks for an uncomfortable held static frame
MEXP = {}           # v6.1 motion-readability exposure lift per shot (dark shots hide motion from the eye and from mpdecimate)
NEARDUP_THR, NEARDUP_RUN, MPDEC_MAX = 0.15, 6, 0.02      # proxy margins: accept fails runs >= 8 / mpdecimate > 3 %
def proxy_measure(sid):
    import numpy as np, glob as _g, shutil as _sh
    s = next(x for x in timing["shots"] if x["id"] == sid); scn.camera = CAMS[sid]; apply_hidden(sid)
    _loc = sets["locations"].get(SC.loc.get(s["seq"]), {}) if isinstance(SC.loc.get(s["seq"]), str) else {}
    scn.view_settings.exposure = float(opt.get("exposure", DP.get(sid, {}).get("exposure", AUTOEXP0.get(sid, _loc.get("exposure", sets.get("previs_exposure", 0.6)))))) + MEXP.get(sid, 0.0)
    od = os.path.join(OUT, "_proxy", sid); _sh.rmtree(od, ignore_errors=True); os.makedirs(od, exist_ok=True)
    rx, ry, ff = scn.render.resolution_x, scn.render.resolution_y, scn.render.image_settings.file_format
    scn.render.resolution_x, scn.render.resolution_y = 640, 360; scn.render.image_settings.file_format = "PNG"   # box-reduced to 320x180
    scn.frame_start, scn.frame_end = s["gstart"], s["gend"]; scn.render.filepath = os.path.join(od, ""); scn.render.use_overwrite = True
    _t0 = time.time()
    render_with_progress("motion_proxy", _proxy_index, len(shot_ids), "shots", sid, animation=True)
    _t1 = time.time()
    scn.render.resolution_x, scn.render.resolution_y = rx, ry; scn.render.image_settings.file_format = ff
    ims = []
    for f_ in sorted(_g.glob(os.path.join(od, "*.png"))):
        im = bpy.data.images.load(f_); w_, h_ = im.size; px = np.empty(w_*h_*4, np.float32); im.pixels.foreach_get(px); bpy.data.images.remove(im)
        a_ = px.reshape(h_, w_, 4)[..., :3]
        L_ = (0.299*a_[..., 0] + 0.587*a_[..., 1] + 0.114*a_[..., 2])*255
        ims.append(L_[:h_//2*2, :w_//2*2].reshape(h_//2, 2, w_//2, 2).mean(axis=(1, 3)))
    if opt.get("keep_proxy") != "1": _sh.rmtree(od, ignore_errors=True)
    def _b2(L_): h_, w_ = L_.shape; return L_[:h_//2*2, :w_//2*2].reshape(h_//2, 2, w_//2, 2).mean(axis=(1, 3))
    sm_ = [_b2(L_) for L_ in ims]                                   # 160x90 = framediff.py
    d = [float(np.abs(sm_[i+1]-sm_[i]).mean()) for i in range(len(sm_)-1)]
    runs = []; k = 0
    while k < len(d):
        if d[k] < NEARDUP_THR:
            k2 = k
            while k2 < len(d) and d[k2] < NEARDUP_THR: k2 += 1
            if k2 - k >= NEARDUP_RUN: runs.append((k, k2 - k))
            k = k2
        else: k += 1
    drop = 0; last = ims[0] if ims else None
    for im in ims[1:]:
        df = _b2(np.abs(im - last))           # mean |diff| per 8x8-full-res block (= SAD/64); mpdecimate hi 768/64, lo 320/64
        if df.max() > 12 or (df > 5).mean() > 0.33: last = im
        else: drop += 1
    print(f"PROXYT {sid} render {_t1-_t0:.1f}s measure {time.time()-_t1:.1f}s n={len(ims)}", flush=True)
    low = sorted(d[k] for r_ in runs for k in range(r_[0], r_[0]+r_[1])) or sorted(d)
    return dict(runs=runs, dup=sum(1 for x in d if x < NEARDUP_THR), drop=drop, n=len(ims), dmin=round(min(d or [0]), 3),
                dlow=float(low[len(low)//2]) if low else 1.0, luma=float(np.mean([L_.mean() for L_ in sm_])) if sm_ else 128.0)
def nonmotion_score(rep):
    """everything except the rendered near-dup result itself: creep must never buy motion with a framing/collision issue"""
    return sum(5 if i.startswith("sweep:") else 3 if ("inside" in i or "occluded" in i or "out of frame" in i) and "secondary" not in i else 1
               for i in rep["issues"] if not i.startswith("motion: near-duplicate") and not i.startswith("motion: mpdecimate"))
AUTOEXP0 = json.load(open(os.path.join(P, "exposure_auto.json"))) if os.path.exists(os.path.join(P, "exposure_auto.json")) else {}
# v6.1 CREEP (simple + safe). Trigger: a near-dup run >= 6 frames (margin under the accept limit of 8) or a shot
# mpdecimate estimate > 2 %. Camera kind by placement:
#   third-person: ARC around the aim point (orbit, background parallax) + slight rise; no push -> subject keeps its
#                 composed place AND size, so framing/axis are not touched;
#   pov / vehicle_mount / coordinate subject: slow PAN (+ small pull-back, the eye settling back).
# Sign +1 then -1; a variant that adds ANY framing / collision / axis issue is rejected (never traded for motion);
# if both signs are rejected the strength is halved once. Strength escalates by measured feedback (<= 3 levels).
# If the camera cannot do it without hurting framing, the shot keeps its life layers (actor breath/sway, boat
# bob, water flecks, rain, door/prop continuation) and is reported; a DP `static_reason` (director intends
# stillness) skips creep and is recorded as a declared still. Frames are never frozen, duplicated or padded.
CREEP0 = dict(push=0.0, orbit=3.0, rise=0.02, pan=0.0)
CREEP0_EYE = dict(push=-0.03, orbit=0.0, rise=0.0, pan=2.0)
CREEP_MAX = dict(orbit_dps=8.0, orbit=60.0, rise=0.1, pan_dps=5.0, push=0.12)
def creep_next(prev, pr, dur, eye):
    if prev is None: return dict(CREEP0_EYE if eye else CREEP0)
    g = min(4.0, max(1.6, 0.3/max(pr["dlow"], 0.02))) if pr["runs"] else 2.5     # mpdecimate-only shots: fixed x2.5 steps
    return dict(push=-min(CREEP_MAX["push"], abs(prev["push"])*g), orbit=min(CREEP_MAX["orbit_dps"]*dur, CREEP_MAX["orbit"], prev["orbit"]*g),
                rise=min(CREEP_MAX["rise"], prev["rise"]*g), pan=min(CREEP_MAX["pan_dps"]*dur, prev["pan"]*g))
def _apply(sid, nd, rep_old):
    DP_RUN[sid] = nd; cam = key_camera(sid, solve_shot(sid, nd)); r2 = check_shot(sid, cam)
    for k_ in ("autofix", "hidden_wild"): r2[k_] = rep_old.get(k_)
    r2["final_dp_overrides"] = {k: nd[k] for k in nd if nd.get(k) != DP[sid].get(k) and not k.startswith("_")}
    return r2
NEARDUP_FAIL = 8
def _bad(pr): return sum(r_[1] for r_ in pr["runs"]) + max(0, pr["drop"] - int(MPDEC_MAX*pr["n"]))
def _signed(c, sg): return dict(push=round(c["push"], 3), orbit=round(c["orbit"]*sg, 2), rise=round(c["rise"], 3), pan=round(c["pan"]*sg, 2))
if MODE in ("contact", "final") and opt.get("motion_proxy", "1") != "0":
    progress("motion_proxy", 0, len(shot_ids), "shots", "rendered motion checks", force=True)
    for _proxy_index, sid in enumerate(shot_ids):
        rep = next(r_ for r_ in report["shots"] if r_["id"] == sid); hist = []
        pr = proxy_measure(sid); pr0 = dict(pr)
        d0 = DP_RUN[sid]; base = nonmotion_score(rep); good = (d0, rep, pr)
        eye = d0.get("placement") in ("pov", "vehicle_mount") or not isinstance(d0.get("subject"), str)
        declared = bool(d0.get("static_reason"))            # DP-declared stillness: no creep at all
        _cm = DIR.get(sid, {}).get("camera_motion", {}); _cm = _cm.get("type") if isinstance(_cm, dict) else _cm
        hold = d0.get("static_reason") or (f"director: camera {_cm} + duration_feel {DIR[sid]['duration_feel']}"
                                           if _cm in ("static", "lock_off") and DIR.get(sid, {}).get("duration_feel") in HOLD_FEELS else None)
        cur = None; sgn = None; dur_ = next(x for x in timing["shots"] if x["id"] == sid)["dur"]
        for lvl in range(4 if not declared and camera_contract.allowed(d0, "allow_auto_creep") else 0):
            if not _bad(good[2]): break
            nxt = creep_next(cur, good[2] if cur else pr, dur_, eye)
            if cur and all(abs(abs(nxt[k]) - abs(cur[k])) < 1e-6 for k in nxt): break      # at the cap
            ok = None
            # candidate order: third-person arc (+/-), then slow push-in (+ the rise), then the same at half strength;
            # pov/eye: pan (+/-), then half. The first candidate that adds no issue is taken.
            def _push_in(c): return dict(c, orbit=0.0, push=round(min(0.15, max(0.03, 0.008*c["orbit"])), 3))
            vlist = []
            for scale in (1.0, 0.5):
                c_ = {k: v*scale for k, v in nxt.items()}
                vlist += [(c_, sg) for sg in ((1, -1) if sgn is None else (sgn, -sgn))]
                if not eye: vlist.append((_push_in(c_), 1))
            for c_, sg in vlist:
                if True:
                    nd = dict(d0); nd["creep"] = _signed(c_, sg); r2 = _apply(sid, nd, rep)
                    if r2.get("axis_side") == rep.get("axis_side") and nonmotion_score(r2) <= base and len(r2["issues"]) - sum(1 for i in r2["issues"] if i.startswith("motion:")) <= len(rep["issues"]) - sum(1 for i in rep["issues"] if i.startswith("motion:")):
                        ok = (nd, r2, sg); break
                    _new = [i for i in r2["issues"] if i not in rep["issues"] and not i.startswith("motion:")] + (["axis side flips"] if r2.get("axis_side") != rep.get("axis_side") else [])
                    hist.append(dict(level=lvl + 1, rejected=nd["creep"], reason=_new[:3] or "worse issue score"))
            if not ok: hist.append(dict(level=lvl + 1, stop="camera creep would hurt framing -> life layers only")); break
            nd, r2, sgn = ok; cur = nxt; p2 = proxy_measure(sid)
            hist.append(dict(level=lvl + 1, creep=nd["creep"], after=dict(runs=p2["runs"], drop=p2["drop"], dlow=round(p2["dlow"], 3))))
            if _bad(p2) <= _bad(good[2]): good = (nd, r2, p2)
        nd, r2, pr = good
        if hist and DP_RUN[sid] is not nd: r2 = _apply(sid, nd, rep)        # re-key the best accepted variant
        # dark shot still failing: a greybox is about readability, so lift its exposure (+0.5 / +1.0 EV); image
        # differences scale with brightness. Never used on bright shots; recorded in g13_render.exposure_lift.
        if _bad(pr) and pr["luma"] < 90 and "exposure" not in opt and "exposure" not in DP.get(sid, {}) and not declared and camera_contract.allowed(d0, "allow_exposure_lift"):
            best_ev = 0.0
            for ev_ in (0.5, 1.0):
                MEXP[sid] = ev_; p2 = proxy_measure(sid)
                hist.append(dict(exposure_lift=ev_, after=dict(runs=p2["runs"], drop=p2["drop"], luma=round(p2["luma"], 1))))
                if _bad(p2) < _bad(pr): pr = p2; best_ev = ev_
                if not _bad(pr): break
            MEXP[sid] = best_ev
            if not best_ev: MEXP.pop(sid, None)
        report["shots"][report["shots"].index(rep)] = r2; rep = r2
        fail_runs = [r_ for r_ in pr["runs"] if r_[1] >= NEARDUP_FAIL]
        rep["g13_render"] = dict(near_dup_runs=pr["runs"], near_dup_frames=pr["dup"], mpdec_drop=pr["drop"], frames=pr["n"], min_diff=pr["dmin"],
                                 first=dict(runs=pr0["runs"], drop=pr0["drop"]), creep=hist,
                                 declared_still=hold if (hold and (declared or _bad(pr))) else None,
                                 exposure_lift=MEXP.get(sid, 0.0))
        if fail_runs and not rep["g13_render"]["declared_still"]:
            rep["issues"].append(f"motion: near-duplicate frames (rendered) {len(fail_runs)} run(s), longest {max(r[1] for r in fail_runs)} @f{fail_runs[0][0]}")
        elif fail_runs: rep["warnings"].append(f"declared still ({rep['g13_render']['declared_still']}): near-duplicate run(s) {fail_runs}")
        if pr["drop"] > MPDEC_MAX*pr["n"]: rep["warnings"].append(f"mpdecimate estimate drops {pr['drop']}/{pr['n']} frames in this shot (film total is gated)")
        print("PROXY", sid, rep["g13_render"]["first"], "->", dict(runs=pr["runs"], drop=pr["drop"], n=pr["n"]), "creep", hist, flush=True)
        progress("motion_proxy", _proxy_index + 1, len(shot_ids), "shots", sid, force=True)
    _g = [r_["g13_render"] for r_ in report["shots"] if "g13_render" in r_]
    _n = sum(g_["frames"] for g_ in _g); _d = sum(g_["mpdec_drop"] for g_ in _g)
    _nm = sum(g_["frames"] for g_ in _g if not g_["declared_still"]); _dm = sum(g_["mpdec_drop"] for g_ in _g if not g_["declared_still"])
    # gated ratio = shots that are meant to move; declared holds are listed with their own numbers
    report["g13_film"] = dict(frames=_nm, mpdec_drop=_dm, drop_ratio=round(_dm/max(1, _nm), 4), raw=dict(frames=_n, mpdec_drop=_d, drop_ratio=round(_d/max(1, _n), 4)),
                              declared_holds={r_["id"]: dict(reason=r_["g13_render"]["declared_still"], drop=r_["g13_render"]["mpdec_drop"], frames=r_["g13_render"]["frames"])
                                              for r_ in report["shots"] if (r_.get("g13_render") or {}).get("declared_still")})
    print("PROXY film mpdecimate estimate", report["g13_film"], flush=True)
# ------------------------------------------------------------------ v7 report: crowd / legend / motion words
report["crowd"] = [dict(name=e["name"], loc=e["loc"], placed=e["placed"], height=round(e["h"], 2)) for e in EXTRAS]
report["traffic"] = [dict(name=t["name"], loc=t["loc"], placed=t["placed"], start_s=t["start"],
                          on_screen_frames=[min(t["frames"]), max(t["frames"])] if t["frames"] else None) for t in TRAFFIC]
report["legend"] = [dict(color=c, entity=e, role=r) for c, e, r in LEGEND]
report["kit_summary"] = KIT_SUMMARY
# motion state in words per shot (hand-off sheet) + loose-prim warnings
def _word(v, veh=False):
    if veh: return "停住" if v < 0.3 else "缓慢爬行" if v < 3 else "正常行驶" if v < 10 else "高速行驶"
    return "静止（只有呼吸/微动）" if v < 0.08 else "缓慢移动" if v < 0.6 else "步行" if v < 1.9 else "快走/小跑" if v < 3.5 else "奔跑/冲刺"
_pts = {}
for r_ in report["shots"]:
    s_ = next(x for x in timing["shots"] if x["id"] == r_["id"]); q = s_["seq"]; acts, vehs = _seq_ents(q); mw = {}
    for nm, ref, veh in [(a, a + ".head", False) for a in acts] + [(v, "veh:" + v, True) for v in vehs]:
        try:
            ps = [SC.point(q, ref, s_["start"] + s_["dur"]*k/8) for k in range(9)]
            sp = sum(math.dist(ps[k][:2], ps[k+1][:2]) for k in range(8))/max(1e-6, s_["dur"]); mw[nm] = _word(sp, veh)
            if not veh: _pts.setdefault(SC.loc.get(q), []).extend((p_[0], p_[1]) for p_ in ps)
        except Exception: pass
    ne = sum(1 for e in EXTRAS if e["placed"] and e["loc"] == SC.loc.get(q)); nt = [t["name"] for t in TRAFFIC if t["placed"] and any(s_["gstart"] <= f <= s_["gend"] for f in t["frames"])]
    if ne: mw["群演"] = f"{ne} 个灰色群演匀速滑行（不迈步）"
    for t_ in nt: mw[t_] = "路过车辆，匀速行驶（在场景中，不一定入画）"
    r_["motion_words"] = mw
report["v7_warnings"] = [w for lid in sets["locations"] for w in kits.loose_prim_warnings(sets, lid, _pts.get(lid, []))]
print("V7 crowd placed", sum(e["placed"] for e in EXTRAS), "/", len(EXTRAS), "traffic", [(t["name"], t["placed"], t["start"]) for t in TRAFFIC], "warnings", report["v7_warnings"], flush=True)
for r_ in report["shots"]:
    if "camera_contract" in DP[r_["id"]]:
        r_["camera_contract_rejections"] = CONTRACT_REJECTIONS.get(r_["id"], [])
if story_events.enabled(P):
    import story_event_geometry
    event_geometry=story_event_geometry.capture(P,scn,timing,CAMS,apply_hidden,shot_ids)
    json.dump(event_geometry,open(os.path.join(OUT,'story_event_geometry.json'),'w'),ensure_ascii=False,indent=2)
    event_report,_=story_events.review(P,'measured',event_geometry)
    report['story_events']=event_report
json.dump(report, open(os.path.join(OUT, "qa_report.json"), "w"), ensure_ascii=False, indent=1, default=str)
if CAPTURE_CAMERA_TRACE:
    json.dump(dict(scope="initial_solver_to_final_adapter_observation", requested_raw=CAM_RAW, final_adapter=CAMRES, final_dp=DP_RUN), open(os.path.join(OUT, "adapter_trace.json"), "w"), ensure_ascii=False)

# ------------------------------------------------------------------ render
AUTOEXP = json.load(open(os.path.join(P, "exposure_auto.json"))) if os.path.exists(os.path.join(P, "exposure_auto.json")) else {}
if MODE in ("contact", "final"):
    _render_done = 0
    _render_total = sum(s["frames"] for s in timing["shots"] if s["id"] in shot_ids) if MODE == "final" else len(shot_ids)
    _render_unit = "frames" if MODE == "final" else "shots"
    progress("render", 0, _render_total, _render_unit, MODE, force=True)
    for sid in shot_ids:
        s = next(x for x in timing["shots"] if x["id"] == sid); scn.camera = CAMS[sid]; apply_hidden(sid)
        # v4: per-location / per-shot greybox exposure (night exteriors need more than the film default to stay readable)
        _loc = sets["locations"].get(SC.loc.get(s["seq"]), {}) if isinstance(SC.loc.get(s["seq"]), str) else {}
        scn.view_settings.exposure = float(opt.get("exposure", DP.get(sid, {}).get("exposure", AUTOEXP.get(sid, _loc.get("exposure", sets.get("previs_exposure", 0.6)))))) + MEXP.get(sid, 0.0)
        if MODE == "contact":
            od = os.path.join(OUT, "stills"); os.makedirs(od, exist_ok=True)
            for _try in range(3):
                for tag, k in (("a", 0), ("b", s["frames"]//2), ("c", s["frames"]-1)):
                    scn.frame_set(s["gstart"] + k); scn.render.filepath = os.path.join(od, f"{sid}_{tag}.png")
                    render_with_progress("render", _render_done, _render_total, _render_unit,
                                         f"{sid}; still {tag}; exposure attempt {_try + 1}", write_still=True)
                # v4 LIGHTING self-check (same measure as acceptance G12): mean luma around the subject in the mid still;
                # below 0.14 the greybox exposure is raised +0.5 EV for this shot and the stills re-rendered (kept for final)
                try:
                    im_ = bpy.data.images.load(os.path.join(od, f"{sid}_b.png")); W_, H_ = im_.size; px_ = im_.pixels[:]
                    fm_ = next((r_ for r_ in report["shots"] if r_["id"] == sid), {}).get("frames", {}).get("mid", {})
                    xy_ = fm_.get("head_xy") or fm_.get("center_xy") or [0.5, 0.5]
                    cx_, cy_ = min(max(xy_[0], 0.05), 0.95)*W_, min(max(xy_[1], 0.05), 0.95)*H_
                    acc_, n_ = 0.0, 0
                    for yy in range(max(0, int(cy_-H_*0.12)), min(H_, int(cy_+H_*0.12)), 3):
                        for xx in range(max(0, int(cx_-W_*0.08)), min(W_, int(cx_+W_*0.08)), 3):
                            i_ = 4*(yy*W_ + xx); acc_ += 0.299*px_[i_] + 0.587*px_[i_+1] + 0.114*px_[i_+2]; n_ += 1
                    bpy.data.images.remove(im_); lu_ = acc_/max(1, n_)
                except Exception: lu_ = 1.0
                if lu_ >= 0.14 or "exposure" in opt or "exposure" in DP.get(sid, {}): break
                AUTOEXP[sid] = round(scn.view_settings.exposure - MEXP.get(sid, 0.0) + 0.5, 2); scn.view_settings.exposure = AUTOEXP[sid] + MEXP.get(sid, 0.0)
            json.dump(AUTOEXP, open(os.path.join(P, "exposure_auto.json"), "w"))
        else:
            od = os.path.join(OUT, "frames", sid); os.makedirs(od, exist_ok=True)
            scn.frame_start, scn.frame_end = s["gstart"], s["gend"]; scn.render.filepath = os.path.join(od, ""); scn.render.use_overwrite = False; scn.render.use_placeholder = False
            scn.render.image_settings.file_format = "JPEG"; scn.render.image_settings.quality = 92
            render_with_progress("render", _render_done, _render_total, _render_unit, sid,
                                 first_frame=s["gstart"], frames=s["frames"], animation=True)
        # 续渲跳过的现有帧也算“已处理”，不冒充本次重新渲染的帧数。
        _render_done += s["frames"] if MODE == "final" else 1
        progress("render", _render_done, _render_total, _render_unit, sid, force=True)
if _render_progress_update in bpy.app.handlers.render_post:
    bpy.app.handlers.render_post.remove(_render_progress_update)
if opt.get("save"):
    progress("save", 0, 1, "files", "prepare review timeline", force=True)
    # 渲染循环会把时间范围留在最后一镜；保存前恢复全片范围，不能只显示最后一段。
    all_shots = sorted(timing["shots"], key=lambda s: s["gstart"])
    if all_shots:
        scn.frame_start = min(s["gstart"] for s in all_shots)
        scn.frame_end = max(s["gend"] for s in all_shots)
    available = [s for s in all_shots if s["id"] in CAMS]
    scn.timeline_markers.clear()
    for s in available:
        marker = scn.timeline_markers.new(s["id"], frame=s["gstart"])
        marker.camera = CAMS[s["id"]]
    if available:
        first = available[0]
        scn.frame_set(first["gstart"])
        scn.camera = CAMS[first["id"]]
        apply_hidden(first["id"])
        # 存在UI布局时保存相机视图；纯后台没有VIEW_3D区域时自然跳过。
        for screen in bpy.data.screens:
            for area in screen.areas:
                if area.type == "VIEW_3D":
                    space = area.spaces.active
                    if space.region_3d is not None:
                        space.camera = scn.camera
                        space.region_3d.view_perspective = "CAMERA"
                        space.lock_camera = False
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "previs.blend"))
    progress("save", 1, 1, "files", "previs.blend", force=True)
progress("done", 1, 1, "runs", MODE, force=True, status="complete")
print("DONE", MODE, flush=True)
