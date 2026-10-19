#!/usr/bin/env python3
"""Read-only continuity audit from sampled world-space cameras and actor roots.

This tool is intentionally separate from G10. It tests the *current* A-to-B
line at each sample and compares adjacent shots in the order supplied by a
sidecar rules file. It never changes a camera, shot list, or project file.
"""
import argparse
import json
import math
from pathlib import Path
import sys


def _xyz(value):
    return (isinstance(value, (list, tuple)) and len(value) == 3 and
            all(isinstance(v, (int, float)) and math.isfinite(v) for v in value))


def validate_rules(rules, evidence=None):
    """Return schema/reference errors. Missing per-frame data is not an error;
    it is reported as insufficient evidence by ``audit``.
    """
    errors = []
    if not isinstance(rules, dict) or not isinstance(rules.get("groups"), list):
        return ["rules must be an object with a groups array"]
    evidence_shots = evidence.get("shots", {}) if isinstance(evidence, dict) else None
    if evidence is not None and not isinstance(evidence_shots, dict):
        errors.append("evidence.shots must be an object")
        evidence_shots = {}
    group_ids = set()
    for gi, group in enumerate(rules["groups"]):
        label = f"groups[{gi}]"
        if not isinstance(group, dict):
            errors.append(f"{label} must be an object")
            continue
        gid = group.get("id")
        if not isinstance(gid, str) or not gid.strip():
            errors.append(f"{label}.id must be a non-empty string")
        elif gid in group_ids:
            errors.append(f"duplicate group id: {gid}")
        else:
            group_ids.add(gid)
        actors = group.get("actors")
        shots = group.get("shots")
        crosses = group.get("axis_cross_shots", [])
        if not isinstance(actors, list) or len(actors) != 2 or not all(isinstance(x, str) and x for x in actors):
            errors.append(f"{label}.actors must contain exactly two non-empty actor ids")
        elif actors[0] == actors[1]:
            errors.append(f"{label}.actors must identify two different actors")
        elif len(set(actors)) != len(actors):
            errors.append(f"duplicate actor id in {label}.actors")
        if not isinstance(shots, list) or not all(isinstance(x, str) and x for x in shots):
            errors.append(f"{label}.shots must be an ordered array of shot ids")
            shots = []
        if len(set(shots)) != len(shots):
            errors.append(f"duplicate shot id in {label}.shots")
        if not isinstance(crosses, list) or not all(isinstance(x, str) for x in crosses):
            errors.append(f"{label}.axis_cross_shots must be an array of shot ids")
            crosses = []
        if len(set(crosses)) != len(crosses):
            errors.append(f"duplicate shot id in {label}.axis_cross_shots")
        for sid in crosses:
            if sid not in shots:
                errors.append(f"axis_cross_shots id {sid} is not listed in {label}.shots")
        if evidence is not None:
            for sid in shots:
                if sid not in evidence_shots:
                    errors.append(f"unknown shot id in evidence: {sid} ({gid or label})")
    return errors


def _sample_result(sample, actors, near_axis_m):
    if not isinstance(sample, dict):
        return {"status": "insufficient", "reason": "sample is not an object"}
    camera = sample.get("camera")
    points = sample.get("actors")
    if not _xyz(camera):
        return {"frame": sample.get("frame"), "status": "insufficient", "reason": "missing or invalid camera xyz"}
    if not isinstance(points, dict) or any(a not in points for a in actors):
        missing = [a for a in actors if not isinstance(points, dict) or a not in points]
        return {"frame": sample.get("frame"), "status": "insufficient", "reason": "missing actor roots", "missing_actors": missing}
    a, b = points[actors[0]], points[actors[1]]
    if not _xyz(a) or not _xyz(b):
        return {"frame": sample.get("frame"), "status": "insufficient", "reason": "invalid actor root xyz"}
    dx, dy = b[0] - a[0], b[1] - a[1]
    axis_len = math.hypot(dx, dy)
    if axis_len <= 1e-9:
        return {"frame": sample.get("frame"), "status": "insufficient", "reason": "degenerate actor line"}
    cx, cy = camera[0] - a[0], camera[1] - a[1]
    cross = dx * cy - dy * cx
    signed_distance = cross / axis_len
    status = "near_axis" if abs(signed_distance) <= near_axis_m else "side"
    return {
        "frame": sample.get("frame"), "camera": list(camera),
        "actor_a": list(a), "actor_b": list(b),
        "cross_xy": round(cross, 6),
        "signed_distance_m": round(signed_distance, 6),
        "side": (1 if signed_distance > 0 else -1) if status == "side" else None,
        "status": status,
    }


def audit(rules, evidence, near_axis_m=0.15):
    """Audit sampled shots. The sign is cross(B-A, camera-A) in world XY.

    Returns a JSON-safe report; schema/reference errors are included in the
    report and also returned by ``validate_rules`` for CLI exit handling.
    """
    errors = validate_rules(rules, evidence)
    report = {
        "schema": 1,
        "method": "same-frame dynamic actor line; signed XY distance; adjacent cut comparison",
        "near_axis_threshold_m": near_axis_m,
        "errors": errors,
        "groups": [],
    }
    if errors:
        report["summary"] = {
            "shot_count": 0, "insufficient_shots": 0, "within_shot_crossings": 0,
            "declared_crossings_observed": 0, "undeclared_cut_side_changes": 0,
            "declared_cut_crossings": 0, "insufficient_transitions": 0,
        }
        return report
    for group in rules.get("groups", []) if isinstance(rules, dict) else []:
        if not isinstance(group, dict) or not isinstance(group.get("shots"), list) or not isinstance(group.get("actors"), list) or len(group["actors"]) != 2:
            continue
        actors = group["actors"]
        shot_reports = []
        cross_ids = set(group.get("axis_cross_shots", []))
        for sid in group["shots"]:
            raw = evidence.get("shots", {}).get(sid) if isinstance(evidence, dict) else None
            samples = raw.get("samples", []) if isinstance(raw, dict) else []
            if not isinstance(samples, list):
                samples = []
            evaluated = [_sample_result(sample, actors, near_axis_m) for sample in samples]
            definite = [x["side"] for x in evaluated if x.get("status") == "side"]
            flips = any(definite[i] != definite[i-1] for i in range(1, len(definite)))
            has_uncertainty = not evaluated or any(x.get("status") != "side" for x in evaluated)
            if not definite or has_uncertainty:
                status = "insufficient_evidence"
            elif flips and sid in cross_ids:
                status = "declared_crossing_observed"
            elif flips:
                status = "within_shot_crossing"
            elif sid in cross_ids:
                status = "declared_crossing_not_observed"
            else:
                status = "stable_side"
            shot_reports.append({
                "id": sid,
                "declared_axis_cross": sid in cross_ids,
                "status": status,
                "definite_side_samples": len(definite),
                "samples": evaluated,
                # A near-axis or absent boundary sample makes the cut relation
                # uncertain; do not borrow a side from deeper inside the shot.
                "side_at_start": evaluated[0].get("side") if evaluated and evaluated[0].get("status") == "side" else None,
                "side_at_end": evaluated[-1].get("side") if evaluated and evaluated[-1].get("status") == "side" else None,
            })
        transitions = []
        for left, right in zip(shot_reports, shot_reports[1:]):
            ls, rs = left["side_at_end"], right["side_at_start"]
            if ls is None or rs is None:
                tstatus = "insufficient_evidence"
            elif ls == rs:
                tstatus = "same_side"
            elif left["id"] in cross_ids or right["id"] in cross_ids:
                tstatus = "declared_axis_cross"
            else:
                tstatus = "side_change"
            transitions.append({"from": left["id"], "to": right["id"], "from_side": ls, "to_side": rs, "status": tstatus})
        report["groups"].append({
            "id": group.get("id"), "actors": actors, "shot_order": group["shots"],
            "shots": shot_reports, "transitions": transitions,
            "interpretation": "Diagnostic evidence only; declared crossings are reported, never auto-corrected.",
        })
    statuses = [s["status"] for g in report["groups"] for s in g["shots"]]
    transitions = [t["status"] for g in report["groups"] for t in g["transitions"]]
    report["summary"] = {
        "shot_count": len(statuses),
        "insufficient_shots": sum(x == "insufficient_evidence" for x in statuses),
        "within_shot_crossings": sum(x == "within_shot_crossing" for x in statuses),
        "declared_crossings_observed": sum(x == "declared_crossing_observed" for x in statuses),
        "undeclared_cut_side_changes": sum(x == "side_change" for x in transitions),
        "declared_cut_crossings": sum(x == "declared_axis_cross" for x in transitions),
        "insufficient_transitions": sum(x == "insufficient_evidence" for x in transitions),
    }
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path, help="project directory (recorded as report context; never modified)")
    parser.add_argument("--rules", required=True, type=Path, help="continuity sidecar JSON")
    parser.add_argument("--evidence", required=True, type=Path, help="sampled camera/actor-root JSON")
    parser.add_argument("--output", required=True, type=Path, help="report JSON path")
    parser.add_argument("--near-axis-m", type=float, default=0.15)
    args = parser.parse_args(argv)
    if args.near_axis_m < 0:
        parser.error("--near-axis-m must be >= 0")
    try:
        rules = json.loads(args.rules.read_text(encoding="utf-8"))
        evidence = json.loads(args.evidence.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    report = audit(rules, evidence, args.near_axis_m)
    report["project"] = str(args.project.resolve())
    report["rules_path"] = str(args.rules.resolve())
    report["evidence_path"] = str(args.evidence.resolve())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.output.with_suffix(args.output.suffix + ".tmp")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(args.output)
    print(json.dumps(report["summary"], ensure_ascii=False))
    if report["errors"]:
        print("Input errors written to", args.output, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
