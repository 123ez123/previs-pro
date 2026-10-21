"""Read-only JSON/capability checks before Blender; this is not render acceptance.

Usage: python preflight.py PROJECT [--output REPORT.json]
Exit 0: no ERROR (warnings still require human review); exit 1: ERROR found.
Only the optional report is written. Timing is solved in memory, never read from
an old timing.json. No Blender, TTS, or external process is started.
"""
import argparse
import json
import math
from pathlib import Path

import motion
import timing


INPUTS = ("director.json", "dp.json", "sets.json", "blocking.json")
KINDS = {"actor": "actors", "vehicle": "vehicles", "prop": "props", "door": "doors"}
OPS = {
    "place", "pose", "osc", "turn", "move", "jump", "ride", "attach", "throw",
    "drop", "topple", "fall", "shake", "door", "drive", "get_up", "lie_down",
    "board", "alight", "swash", "crest", "burst", "sfx", "mark", "path3d",
}
PARTS = set(motion.fk(1.75, [0, 0, 0], 0, motion.pose_vals("stand"))) - {"_R"}
VEHICLE_PARTS = {"front", "rear", "door", "bow", "stern", "center"}


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def vector(value, lengths=(2, 3)):
    return isinstance(value, list) and len(value) in lengths and all(number(v) for v in value)


def finite_tree(value):
    """JSON 解码器默认接受 NaN/Infinity；先拒绝它们，避免后续数值代码崩溃。"""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return math.isfinite(value)
    if isinstance(value, dict):
        return all(finite_tree(v) for v in value.values())
    if isinstance(value, list):
        return all(finite_tree(v) for v in value)
    return True


class Checker:
    def __init__(self, project):
        self.project = Path(project).expanduser().resolve()
        self.issues = []
        self.data = {}
        self.events = []

    def issue(self, severity, code, path, message, **evidence):
        item = dict(severity=severity, code=code, path=path, message=message)
        if evidence:
            item["evidence"] = evidence
        self.issues.append(item)

    def error(self, code, path, message, **evidence):
        self.issue("ERROR", code, path, message, **evidence)

    def array(self, obj, key, path):
        value = obj.get(key)
        if not isinstance(value, list):
            self.error("STRUCTURE", path + "." + key, "必须是数组。")
            return []
        return value

    def ids(self, rows, path):
        found = {}
        for i, row in enumerate(rows):
            loc = f"{path}[{i}]"
            if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"]:
                self.error("STRUCTURE", loc, "条目必须是对象，并有非空字符串 id。")
                continue
            if row["id"] in found:
                self.error("DUPLICATE_ID", loc + ".id", "id 重复。", id=row["id"])
            found[row["id"]] = row
        return found

    def load(self):
        for filename in INPUTS:
            try:
                value = json.loads((self.project / filename).read_text(encoding="utf-8"))
                if not isinstance(value, dict):
                    raise ValueError("JSON 顶层必须是对象")
                if not finite_tree(value):
                    raise ValueError("JSON 含 NaN、Infinity 或溢出的非有限数值")
                self.data[filename] = value
            except (OSError, ValueError) as exc:
                self.error("INPUT_READ", filename, str(exc))
        return len(self.data) == len(INPUTS)

    def reference(self, ref, qid, path):
        qid = qid if isinstance(qid, str) else None
        if isinstance(ref, list):
            if not vector(ref, (3,)):
                self.error("POINT_REFERENCE", path, "坐标主体必须有三个有限数值。")
            return
        if not isinstance(ref, str) or not ref:
            self.error("POINT_REFERENCE", path, "主体/目标必须是实体引用或三维坐标。")
            return
        if ref.startswith("water:"):
            location = self.sequences.get(qid, {}).get("location")
            if not self.catalogs["locations"].get(location, {}).get("water"):
                self.error("WATER_REQUIRED", path, "水目标所在连续段没有 water 场景数据。")
            return
        kind, name = "actor", ref
        for prefix, candidate in (("prop:", "prop"), ("veh:", "vehicle"), ("door:", "door")):
            if ref.startswith(prefix):
                kind, name = candidate, ref[len(prefix):]
                break
        # motion.point 只有演员和车辆引用支持 .part，prop/door 使用完整名字。
        name, _, part = name.partition(".") if kind in ("actor", "vehicle") else (name, "", "")
        if name not in self.catalogs[KINDS[kind]]:
            self.error("UNKNOWN_REFERENCE", path, "引用未在 sets.json 中定义。", kind=kind, entity=name)
        elif kind != "door" and self.active.get(qid, {}).get(name) != kind:
            self.error("INACTIVE_REFERENCE", path, "该实体在对应连续段没有轨道。", seq=qid, entity=name)
        custom_parts=set(self.catalogs[KINDS[kind]].get(name,{}).get('proxy_geometry',{}).get('anchors',{})) if kind in ['actor','vehicle'] else set()
        if part and part not in ((PARTS if kind == "actor" else VEHICLE_PARTS)|custom_parts):
            self.error("UNKNOWN_PART", path, "当前 motion.point 不支持这个部位名。", part=part)

    def structure(self):
        sets, blk = self.data["sets.json"], self.data["blocking.json"]
        self.catalogs = {}
        for key in ("actors", "vehicles", "props", "doors", "locations"):
            value = sets.get(key, {})
            if not isinstance(value, dict):
                self.error("STRUCTURE", "sets.json." + key, "必须是对象。")
                value = {}
            self.catalogs[key] = value
            for name, spec in value.items():
                if not isinstance(spec, dict):
                    self.error("STRUCTURE", f"sets.json.{key}.{name}", "实体配置必须是对象。")
        if any(i["severity"] == "ERROR" for i in self.issues):
            return
        for name, spec in self.catalogs["actors"].items():
            if not number(spec.get("height")) or spec["height"] <= 0:
                self.error("ACTOR_HEIGHT", f"sets.json.actors.{name}.height", "身高必须是正有限数。")
        for name, spec in self.catalogs["vehicles"].items():
            if not vector(spec.get("size"), (3,)) or any(v <= 0 for v in spec["size"]):
                self.error("VEHICLE_SIZE", f"sets.json.vehicles.{name}.size", "载具 size 必须是三个正有限数。")
        self.sequences = self.ids(self.array(blk, "sequences", "blocking.json"), "blocking.json.sequences")
        director = self.data["director.json"]
        self.shots = self.ids(self.array(director, "shots", "director.json"), "director.json.shots")
        if not self.shots:
            self.error("NO_SHOTS", "director.json.shots", "至少需要一个镜头。")
        self.active = {}
        for qid, seq in self.sequences.items():
            qp = f"blocking.json.sequences[{qid}]"
            if not isinstance(seq.get("location"), str) or seq["location"] not in self.catalogs["locations"]:
                self.error("UNKNOWN_LOCATION", qp + ".location", "地点没有在 sets.locations 定义。")
            active = self.active.setdefault(qid, {})
            for ti, tr in enumerate(self.array(seq, "tracks", qp)):
                tp = f"{qp}.tracks[{ti}]"
                if not isinstance(tr, dict):
                    self.error("STRUCTURE", tp, "轨道必须是对象。")
                    continue
                kinds = [k for k in (*KINDS, "water") if k in tr]
                if len(kinds) != 1 or not isinstance(tr.get(kinds[0]), str):
                    self.error("TRACK_ENTITY", tp, "轨道必须且只能声明一个 actor/vehicle/prop/door/water 字符串。")
                    continue
                kind, name = kinds[0], tr[kinds[0]]
                if name in active and active[name] != kind:
                    self.error("ENTITY_KIND_COLLISION", tp, "同一连续段不能让不同类型实体共用名字。", entity=name)
                active[name] = kind
                if kind != "water" and name not in self.catalogs[KINDS[kind]]:
                    self.error("UNKNOWN_REFERENCE", tp, "轨道实体未在 sets.json 中定义。", kind=kind, entity=name)
                if kind == "water" and not self.catalogs["locations"].get(seq.get("location") if isinstance(seq.get("location"), str) else None, {}).get("water"):
                    self.error("WATER_REQUIRED", tp, "水轨需要地点 water 数据。")
                for ei, ev in enumerate(self.array(tr, "events", tp)):
                    ep = f"{tp}.events[{ei}]"
                    if not isinstance(ev, dict):
                        self.error("STRUCTURE", ep, "事件必须是对象。")
                        continue
                    self.events.append((qid, kind, name, ev, ep))
        for sid, shot in self.shots.items():
            sp = f"director.json.shots[{sid}]"
            if not isinstance(shot.get("seq"), str) or shot["seq"] not in self.sequences:
                self.error("UNKNOWN_SEQUENCE", sp + ".seq", "镜头的 seq 未定义。")
            if "subject" in shot:
                begin = len(self.issues)
                self.reference(shot["subject"], shot.get("seq"), sp + ".subject")
                # Blender 真正求值的是 dp.subject；导演可用 point:clock 等概念名，
                # 再由 DP 落成坐标。因此导演概念引用问题只提示复核，不冒充执行失败。
                for issue in self.issues[begin:]:
                    issue["severity"] = "WARNING"
                    issue["code"] = "DIRECTOR_" + issue["code"]
                    issue["message"] += " 导演 subject 是意图描述；实际执行以 dp.subject 为准，请人工核对。"
            for i, line in enumerate(self.array(shot, "dialogue", sp) if "dialogue" in shot else []):
                if not isinstance(line, dict) or not isinstance(line.get("char"), str) or line["char"] not in self.catalogs["actors"] or not isinstance(line.get("line"), str):
                    self.error("DIALOGUE_REFERENCE", f"{sp}.dialogue[{i}]", "台词需要已定义 char 和字符串 line。")
        dps = self.ids(self.array(self.data["dp.json"], "shots", "dp.json"), "dp.json.shots")
        for sid in self.shots.keys() - dps.keys():
            self.error("MISSING_DP", "dp.json.shots", "镜头缺少 DP 配置。", shot=sid)
        for sid, dp in dps.items():
            path = f"dp.json.shots[{sid}]"
            if sid not in self.shots:
                self.error("UNKNOWN_SHOT", path, "DP 镜头在 director.json 中不存在。")
                continue
            qid = self.shots[sid].get("seq")
            self.reference(dp.get("subject"), qid, path + ".subject")
            for ref in self.array(dp, "also_in_frame", path) if "also_in_frame" in dp else []:
                self.reference(ref, qid, path + ".also_in_frame")
            for key, kind in (("pov_of", "actor"), ("over", "actor"), ("vehicle", "vehicle")):
                if key in dp:
                    self.reference(("veh:" if kind == "vehicle" else "") + str(dp[key]), qid, path + "." + key)
            required = {"pov": "pov_of", "ots": "over", "vehicle_mount": "vehicle", "fixed": "pos"}.get(dp.get("placement"))
            if required and required not in dp:
                self.error("DP_REQUIRED", path, "这种 placement 缺少必需字段。", field=required)
        for item in self.events:
            self.event_structure(*item)

    def event_structure(self, qid, kind, name, ev, path):
        op = ev.get("op")
        if not isinstance(op, str) or op not in OPS:
            self.error("UNKNOWN_OPERATION", path + ".op", "motion 不支持该事件 op。", op=op)
            return
        if "show_in" in ev:
            shot = self.shots.get(ev["show_in"]) if isinstance(ev["show_in"], str) else None
            if not shot or shot.get("seq") != qid:
                self.error("SHOW_IN_REFERENCE", path + ".show_in", "show_in 必须指向同一连续段中的镜头。")
        if op in ("ride", "board", "drive", "move", "pose", "osc", "turn", "alight", "get_up", "lie_down"):
            expected = "vehicle" if op == "drive" else "actor" if op != "turn" else None
            if expected and kind != expected:
                self.error("OPERATION_KIND", path, "事件所在轨道类型与实现不符。", op=op, expected=expected, actual=kind)
        required = {"turn": ("yaw",), "pose": ("pose",), "osc": ("joint", "amp", "freq", "dur"),
                    "ride": ("vehicle",), "board": ("vehicle",), "drive": ("path",),
                    "throw": ("to",), "drop": ("to",), "door": ("to",), "sfx": ("name",), "mark": ("name",)}
        for key in required.get(op, ()):
            if key not in ev:
                self.error("EVENT_REQUIRED", path, "事件缺少必需字段。", op=op, field=key)
        if op == "move" and not ("path" in ev or "to" in ev):
            self.error("EVENT_REQUIRED", path, "move 必须有 path 或 to。")
        if op=='path3d':
            try:__import__('spatial_paths').Path3D(ev)
            except (ValueError,TypeError,KeyError) as exc:self.error('PATH3D',path,str(exc))
        if op == "attach" and not ("actor" in ev or "vehicle" in ev):
            self.error("EVENT_REQUIRED", path, "attach 必须指定 actor 或 vehicle。")
        for key in ("actor", "vehicle"):
            if key in ev:
                ref = ("veh:" if key == "vehicle" else "") + str(ev[key])
                if key == "actor":
                    ref += "." + str(ev.get("part", "hand_R"))
                self.reference(ref, qid, path + "." + key)
        for key in ("target", "at", "reach_to"):
            if key in ev and not (key == "at" and op != "burst"):
                refs = ev[key] if key == "reach_to" and isinstance(ev[key], list) and ev[key] and isinstance(ev[key][0], str) else [ev[key]]
                for ref in refs:
                    self.reference(ref, qid, path + "." + key)
        if op in ("move", "drive"):
            points = ev.get("path", [ev.get("to")])
            if not isinstance(points, list) or not points or any(not vector(p) for p in points):
                self.error("PATH_POINTS", path, "路径需要非空二维/三维有限坐标数组。")
            elif any(len(p) == 3 for p in points):
                self.issue("WARNING", "PATH_Z_IGNORED", path, "当前 move/drive 只读取 XY；提供的路径 Z 被忽略，不能表示升阶或坡面高度。", operation=op, source="motion.py: Scene._event move/drive; Scene._gz")
        for key in ("pose", "via_pose", "land_pose"):
            value = ev.get(key)
            if value is not None and value is not False:
                if isinstance(value, dict):
                    unknown = sorted(set(value) - set(motion.JOINTS))
                    if unknown:
                        self.issue("WARNING", "POSE_JOINT_IGNORED", path + "." + key, "这些姿态字段不在原生 JOINTS 中，会被忽略。", fields=unknown)
                elif not isinstance(value, str) or any(v.strip() not in motion.POSES for v in value.split("+")):
                    self.error("UNKNOWN_POSE", path + "." + key, "姿态名称不在原生 POSES 中。")
        if op == "osc" and ev.get("joint") not in motion.JOINTS:
            self.error("UNKNOWN_JOINT", path + ".joint", "osc joint 不在原生 JOINTS 中。")
        if op == "place" and "rot" in ev:
            self.issue("INFO", "PLACE_ROT_RADIANS", path + ".rot", "place.rot 使用弧度；attach.rot/topple.rot 使用角度。预检不猜测作者的单位意图。")

    def semantics(self):
        try:
            # 不使用已有 timing.json；复用原求解器且不调用其写文件入口。
            tm = timing.solve(str(self.project), fps=self.data["blocking.json"].get("fps", 24))
            starts = {s["id"]: (s["seq"], s["start"]) for s in tm["shots"]}
            scene = motion.Scene(self.data["sets.json"], self.data["blocking.json"], starts)
        except Exception as exc:
            self.error("MOTION_COMPILE", "blocking.json", "原 timing/motion 在内存求解失败。", exception=type(exc).__name__, detail=str(exc))
            return
        for qid, kind, name, ev, path in self.events:
            if kind != "actor" or ev["op"] not in ("turn", "move"):
                continue
            try:
                compiled = [e for e in scene.events if e["seq"] == qid and e["ent"] == name and e["op"] == ev["op"] and e["tref"] == ev.get("t", 0)]
                if len(compiled) != 1:
                    self.issue("WARNING", "AMBIGUOUS_EVENT", path, "同实体同 op 同时间有多个事件，未作附着覆盖判定。")
                    continue
                event = compiled[0]
                t0, t1 = event["t0"], event["t1"]
                attach = scene.seqs[qid][name]["attach"]
                # Track 的值只在分段边界改变；检查全部区间，而非只抽首中末，避免漏掉中途下车。
                cuts = sorted({t0, t1, *(a for a, _, _ in attach.segs if t0 < a < t1)})
                samples = [(a + b) / 2 for a, b in zip(cuts, cuts[1:]) if b > a]
                if not samples:
                    samples = [t0]
                states = [attach.at(t) for t in samples]
                covered = [bool(s and s[0] == "veh") for s in states]
                if any(covered):
                    full = all(covered)
                    code = "RIDER_" + ev["op"].upper() + "_OVERRIDDEN" if full else "RIDER_ACTION_PARTLY_OVERRIDDEN"
                    if full:
                        component = "yaw" if ev["op"] == "turn" else "根部位置"
                        message = f"整个动作区间都附着车辆，actor_state 使用车辆的位置/航向，当前动作不能控制演员的{component}。"
                    else:
                        message = "动作部分区间仍附着车辆，该区间的位置/航向由车辆覆盖，需要人工复核。"
                    self.issue("ERROR" if full else "WARNING", code, path, message,
                               seq=qid, entity=name, t0=t0, t1=t1, vehicles=sorted({s[1] for s in states if s and s[0] == "veh"}), source="motion.py: Scene.actor_state")
            except Exception as exc:
                self.error("SEMANTIC_EVALUATION", path, "原 motion 语义读取失败。", exception=type(exc).__name__, detail=str(exc))

    def run(self):
        if self.load():
            try:
                self.structure()
                if not any(i["severity"] == "ERROR" for i in self.issues):
                    self.semantics()
            except Exception as exc:
                # 畸形 JSON 也必须得到可机器读取的失败报告，不能留下半份“通过”结果。
                self.error("STRUCTURE_VALIDATION", "project", "输入结构未能完成预检。", exception=type(exc).__name__, detail=str(exc))
        errors = sum(i["severity"] == "ERROR" for i in self.issues)
        warnings = sum(i["severity"] == "WARNING" for i in self.issues)
        return dict(schema_version=1, tool="preflight", project=str(self.project), passed=not errors,
                    error_count=errors, warning_count=warnings, info_count=sum(i["severity"] == "INFO" for i in self.issues),
                    status="ERROR" if errors else "REVIEW" if warnings else "OK", issues=self.issues,
                    preview_allowed=not errors, formal_delivery_review_required=True,
                    timing_basis="Original timing.solve in memory; pre-TTS dialogue duration may be estimated.",
                    limitations=["不是 accept.py 或视觉审片；未证明动作、穿模、镜头、音频和叙事全部正确。",
                                 "WARNING 不阻塞缺陷预览，正式交付前必须人工复核；尚无自动阶梯贴地、独立头部 yaw 能力。",
                                 "未依据剧本文字猜测角色是否拥抱、牵手或成功启动马达。"])


def check_project(project):
    return Checker(project).run()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    report = check_project(args.project)
    rendered = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if args.output:
        target = args.output.expanduser().resolve()
        reserved = {Path(args.project).expanduser().resolve() / f for f in (*INPUTS, "timing.json", "spec.json", "script.md", "audio/manifest.json")}
        if target in reserved:
            parser.error("--output 不能覆盖项目输入文件")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 1 if report["error_count"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
