#!/usr/bin/env python3
"""Capture continuity evidence from an already-saved previs Blender file.

Run with Blender, opening the saved file first, for example:
  blender -b OUT/previs.blend --python capture_camera_evidence.py -- \\
    --project PROJECT --rules RULES.json --output camera_evidence.json --samples 5

The script reads CAM_<shot> world matrices at sampled global frames and pairs
them with same-time actor roots from motion.Scene. It never bakes, saves, or
modifies the .blend or project files.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import time


TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from review_continuity import validate_rules


PROJECT_INPUTS = ("director.json", "dp.json", "sets.json", "blocking.json", "timing.json")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def manifest_check(project, blend_path):
    """Best-effort comparison with pipeline manifest next to previs.blend."""
    manifest_path = blend_path.parent / "render_manifest.json"
    result = {"path": str(manifest_path), "status": "missing", "mismatches": [], "missing_project_inputs": []}
    if not manifest_path.is_file():
        return result
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        result.update(status="unreadable", error=str(exc))
        return result
    result["signature"] = manifest.get("signature")
    files = manifest.get("files", {})
    if not isinstance(files, dict):
        result.update(status="invalid", error="manifest.files is not an object")
        return result
    for name in PROJECT_INPUTS:
        expected = files.get("project/" + name)
        path = project / name
        if expected is None:
            result["missing_project_inputs"].append(name)
        elif not path.is_file():
            result["mismatches"].append({"file": name, "expected": expected, "actual": None})
        else:
            actual = sha256(path)
            if actual != expected:
                result["mismatches"].append({"file": name, "expected": expected, "actual": actual})
    if result["mismatches"]:
        result["status"] = "input_hash_mismatch"
    elif result["missing_project_inputs"]:
        result["status"] = "partial"
    else:
        result["status"] = "project_inputs_match"
    return result


def _arg_parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--project", required=True, type=Path)
    p.add_argument("--rules", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--samples", type=int, default=5, help="evenly spaced samples per shot; minimum 3 includes first/mid/last")
    return p


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
        # Blender forwards arguments following its explicit '--' separator.
        if "--" in argv:
            argv = argv[argv.index("--") + 1:]
    args = _arg_parser().parse_args(argv)
    if args.samples < 3:
        _arg_parser().error("--samples must be >= 3 to include first/middle/last")
    project = args.project.resolve()
    rules_path = args.rules.resolve()
    try:
        rules = json.loads(rules_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        _arg_parser().error(f"cannot read rules: {exc}")
    rule_errors = validate_rules(rules)
    if rule_errors:
        print(json.dumps({"errors": rule_errors}, ensure_ascii=False), file=sys.stderr)
        return 2

    # bpy is deliberately imported only in the Blender process, so the module
    # remains importable and the analyzer is unit-testable in ordinary Python.
    try:
        import bpy
        import motion
        import timing
    except ImportError as exc:
        print(f"This collector must run inside Blender: {exc}", file=sys.stderr)
        return 2

    blend_path = Path(bpy.data.filepath).resolve() if bpy.data.filepath else None
    if not blend_path or not blend_path.is_file():
        print("No saved .blend is open. Open OUT/previs.blend before running this script.", file=sys.stderr)
        return 2
    try:
        inputs = {name: json.loads((project / name).read_text(encoding="utf-8")) for name in PROJECT_INPUTS}
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Cannot read project inputs: {exc}", file=sys.stderr)
        return 2

    timing_data = inputs["timing.json"]
    fps = float(timing_data.get("fps", inputs["blocking.json"].get("fps", 24)))
    timed = timing_data.get("shots", [])
    by_id = {s.get("id"): s for s in timed if isinstance(s, dict) and s.get("id")}
    starts = {s["id"]: (s["seq"], float(s["start"])) for s in timed if s.get("id") and s.get("seq") is not None and s.get("start") is not None}
    scene = motion.Scene(inputs["sets.json"], inputs["blocking.json"], starts)
    blender_scene = bpy.context.scene
    original_frame = blender_scene.frame_current
    evidence_shots = {}
    capture_errors = []
    for group in rules["groups"]:
        actors = group["actors"]
        for sid in group["shots"]:
            if sid in evidence_shots:
                continue
            shot = by_id.get(sid)
            if shot is None:
                evidence_shots[sid] = {"samples": []}
                capture_errors.append(f"{sid}: missing from project timing.json")
                continue
            camera_obj = bpy.data.objects.get("CAM_" + sid)
            if camera_obj is None or camera_obj.type != "CAMERA":
                evidence_shots[sid] = {"samples": []}
                capture_errors.append(f"{sid}: CAM_{sid} not found in saved blend")
                continue
            frames = int(shot.get("frames", 0))
            if frames < 1:
                evidence_shots[sid] = {"samples": []}
                capture_errors.append(f"{sid}: timing frame count is missing")
                continue
            samples = []
            qid = shot["seq"]
            t0 = float(shot["start"])
            gstart = int(shot.get("gstart", 1))
            # round to deterministic frame indices while preserving both ends.
            offsets = sorted({int(round(i * (frames - 1) / (args.samples - 1))) for i in range(args.samples)})
            for offset in offsets:
                global_frame = gstart + offset
                seq_time = t0 + offset / fps
                blender_scene.frame_set(global_frame)
                bpy.context.view_layer.update()
                matrix = camera_obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world.copy()
                camera = [float(matrix.translation[i]) for i in range(3)]
                matrix_rows = [[float(matrix[r][c]) for c in range(4)] for r in range(4)]
                actor_points = {}
                missing = []
                for actor in actors:
                    actor_id = actor.split(".", 1)[0]
                    try:
                        actor_points[actor] = [float(v) for v in scene.actor_state(qid, actor_id, seq_time)["root"]]
                    except (KeyError, ValueError, TypeError, AttributeError):
                        missing.append(actor)
                if missing:
                    capture_errors.append(f"{sid} frame {global_frame}: missing actor roots {missing}")
                samples.append({
                    "frame": global_frame,
                    "seq_time": round(seq_time, 6),
                    "camera": camera,
                    "camera_matrix_world": matrix_rows,
                    "actors": actor_points,
                })
            evidence_shots[sid] = {"seq": qid, "samples": samples}
    blender_scene.frame_set(original_frame)

    project_hashes = {}
    for name in PROJECT_INPUTS:
        path = project / name
        if path.is_file():
            project_hashes[name] = sha256(path)
    evidence = {
        "schema": 1,
        "source": "saved_blend_CAM_SH world matrices + same-frame motion.Scene actor roots",
        "captured_at_unix": time.time(),
        "project": str(project),
        "blend_path": str(blend_path),
        "blend_sha256": sha256(blend_path),
        "rules_path": str(rules_path),
        "rules_sha256": sha256(rules_path),
        "project_input_sha256": project_hashes,
        "render_manifest_check": manifest_check(project, blend_path),
        "fps": fps,
        "samples_per_shot_requested": args.samples,
        "capture_errors": capture_errors,
        "shots": evidence_shots,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.output.with_suffix(args.output.suffix + ".tmp")
    tmp.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(args.output)
    print(json.dumps({"shots": len(evidence_shots), "samples": sum(len(x["samples"]) for x in evidence_shots.values()),
                      "capture_errors": len(capture_errors), "manifest": evidence["render_manifest_check"]["status"],
                      "output": str(args.output.resolve())}, ensure_ascii=False))
    return 0 if not capture_errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
