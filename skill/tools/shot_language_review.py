"""Read-only advisory review of dialogue focus and shot-language coverage.

Usage: python shot_language_review.py PROJECT --output PATH
This tool reports evidence and optional questions; it never edits project files.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

TOOL_VERSION = "1.0"
CLOSE_FRAMINGS = {"ECU", "XCU", "CU", "MCU", "CLOSE", "CLOSEUP", "CLOSE_UP"}
WIDE_FRAMINGS = {"ELS", "VLS", "LS", "MLS", "WS", "WIDE", "ESTABLISHING"}
STATIC_MOVE_TYPES = {"static", "pan", "tilt", "handheld"}
REACTION_TERMS = ("反应", "听者", "听见", "听到", "听完", "听着", "凝视", "看着", "观察对方", "目光落在")


def _read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8-sig") as f:
        value = json.load(f)
    if not isinstance(value, dict):
        raise ValueError(f"{path.name} must contain a JSON object")
    return value


def _id(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value:
        return None
    if value.startswith("prop:"):
        return None
    return value.split(".", 1)[0]


def _ids(value: Any) -> set[str]:
    if isinstance(value, str):
        item = _id(value)
        return {item} if item else set()
    if isinstance(value, (list, tuple)):
        out: set[str] = set()
        for item in value:
            out.update(_ids(item))
        return out
    if isinstance(value, dict):
        out: set[str] = set()
        for item in value.values():
            out.update(_ids(item))
        return out
    return set()


def _shot_duration(shot_id: str, director_shot: dict, timing_shots: dict[str, dict]) -> float | None:
    timed = timing_shots.get(shot_id, {})
    for key in ("dur", "duration"):
        value = timed.get(key)
        if isinstance(value, (int, float)) and value > 0:
            return float(value)
    value = director_shot.get("dur")
    return float(value) if isinstance(value, (int, float)) and value > 0 else None


def _timing_lines(project: Path) -> tuple[dict[str, dict], dict[str, dict], str | None]:
    path = project / "timing.json"
    if not path.exists():
        return {}, {}, None
    try:
        timing = _read_json(path)
    except Exception as exc:
        return {}, {}, f"timing.json unreadable: {type(exc).__name__}: {exc}"
    shots = {x.get("id"): x for x in timing.get("shots", []) if isinstance(x, dict) and x.get("id")}
    # Current timing output stores line timings inside each shot; older/alternate
    # files may also provide a top-level lines list. Prefer nested shot-local data.
    lines: dict[str, dict] = {}
    for shot in timing.get("shots", []):
        if not isinstance(shot, dict):
            continue
        for line in shot.get("lines", []) if isinstance(shot.get("lines"), list) else []:
            if isinstance(line, dict) and line.get("key"):
                lines[line["key"]] = line
    for line in timing.get("lines", []) if isinstance(timing.get("lines"), list) else []:
        if isinstance(line, dict) and line.get("key"):
            lines.setdefault(line["key"], line)
    return shots, lines, None


def _move_families(dp_shot: dict | None) -> list[str]:
    if not dp_shot:
        return ["unknown"]
    moves = dp_shot.get("moves")
    if isinstance(moves, str):
        moves = [{"type": moves}]
    if not isinstance(moves, list) or not moves:
        return ["no_explicit_move"]
    result = []
    for move in moves:
        if isinstance(move, str):
            kind = move
        elif isinstance(move, dict):
            kind = move.get("type", "unknown")
        else:
            kind = "unknown"
        kind = str(kind).strip().lower().replace("-", "_")
        if kind not in result:
            result.append(kind)
    return result or ["no_explicit_move"]


def _review_reason(director_shot: dict, dp_shot: dict | None) -> str | None:
    values = [director_shot.get("review_note"), director_shot.get("camera_motion", {}).get("hold_reason") if isinstance(director_shot.get("camera_motion"), dict) else None]
    if dp_shot:
        values.extend([dp_shot.get("review_note"), dp_shot.get("static_reason")])
        for move in dp_shot.get("moves", []) if isinstance(dp_shot.get("moves"), list) else []:
            if isinstance(move, dict) and move.get("hold_reason"):
                values.append(move["hold_reason"])
    notes = [str(v).strip() for v in values if isinstance(v, str) and v.strip()]
    return "; ".join(notes) if notes else None


def _intent_text(director_shot: dict) -> str:
    fields = ("audience_focus", "dramatic_intent", "why_this_shot", "subjective", "review_note")
    vals = []
    for key in fields:
        value = director_shot.get(key)
        if isinstance(value, str):
            vals.append(value)
        elif isinstance(value, dict):
            vals.extend(str(v) for v in value.values() if isinstance(v, str))
    return " ".join(vals)


def _is_reaction_intended(director_shot: dict) -> bool:
    text = _intent_text(director_shot)
    return any(word in text for word in REACTION_TERMS)


def _line_duration(project_line: dict, timing_line: dict | None) -> tuple[float | None, str]:
    if timing_line and isinstance(timing_line.get("dur"), (int, float)):
        return float(timing_line["dur"]), "timing.json"
    line = project_line.get("line", "")
    if isinstance(line, str) and line:
        return 0.18 * len(line) + 0.3, "estimated from timing.py character heuristic"
    return None, "unknown"


def _framing(dp_shot: dict | None, director_shot: dict) -> str:
    value = (dp_shot or {}).get("framing") or director_shot.get("shot_size") or "unknown"
    return str(value).strip().upper()


def _coverage_signature(dp_shot: dict | None, director_shot: dict) -> tuple:
    camera = dp_shot or {}
    moves = tuple(_move_families(camera))
    return (
        _framing(camera, director_shot),
        str(camera.get("height", director_shot.get("angle", "unknown"))).lower(),
        camera.get("world_azimuth", camera.get("azimuth", "unknown")),
        str(camera.get("placement", "unknown")).lower(),
        str(camera.get("over", "unknown")).lower(),
        str(camera.get("over_side", "unknown")).lower(),
        camera.get("lens_mm", camera.get("lens", "unknown")),
        moves,
    )


def _camera_profile(dp_shot: dict | None, director_shot: dict) -> dict:
    camera = dp_shot or {}
    # These values describe authored intent; metadata cannot prove actual visibility.
    return {
        "shot": director_shot.get("id"),
        "framing": _framing(camera, director_shot),
        "angle_height": camera.get("height", director_shot.get("angle", "unknown")),
        "world_azimuth": camera.get("world_azimuth", camera.get("azimuth")),
        "lens_mm": camera.get("lens_mm", camera.get("lens")),
        "placement": camera.get("placement"),
        "over": camera.get("over"),
        "over_side": camera.get("over_side"),
        "also_in_frame": camera.get("also_in_frame", []),
        "movement_families": _move_families(camera),
        "motivation": camera.get("motivation"),
    }


def _issue(code: str, severity: str, message: str, evidence: dict, suggestion: str | None = None) -> dict:
    result = {"code": code, "severity": severity, "message": message, "evidence": evidence}
    if suggestion:
        result["optional_director_question"] = suggestion
    return result


def review_project(project: str | Path) -> dict[str, Any]:
    """Analyze director/dp and optional timing JSON without modifying them."""
    project = Path(project).resolve()
    director = _read_json(project / "director.json")
    dp = _read_json(project / "dp.json")
    timing_shots, timing_lines, timing_note = _timing_lines(project)
    dshots = [s for s in director.get("shots", []) if isinstance(s, dict) and s.get("id")]
    pshots = {s.get("id"): s for s in dp.get("shots", []) if isinstance(s, dict) and s.get("id")}
    dshot_map = {s["id"]: s for s in dshots}
    issues: list[dict] = []
    exceptions: list[dict] = []

    # Dialogue speaker / visual subject review. A mismatch is a question, not a rule.
    dialogue_count = 0
    mismatch_count = 0
    long_listener_count = 0
    for shot in dshots:
        sid = shot["id"]
        camera = pshots.get(sid, {})
        subject_raw = camera.get("subject", shot.get("subject"))
        subject_ids = _ids(subject_raw)
        over_ids = _ids(camera.get("over"))
        also_ids = _ids(camera.get("also_in_frame", []))
        subjects = sorted(subject_ids)
        framing = _framing(camera, shot)
        audience = _intent_text(shot)
        intentional_reaction = _is_reaction_intended(shot)
        explicit_reason = _review_reason(shot, camera)
        for index, line in enumerate(shot.get("dialogue", []) if isinstance(shot.get("dialogue"), list) else []):
            if not isinstance(line, dict):
                continue
            speaker = str(line.get("char", "unknown"))
            dialogue_count += 1
            key = line.get("key") or f"{sid}_{index}"
            timed = timing_lines.get(key)
            dur, basis = _line_duration(line, timed)
            offscreen = bool(timed.get("offscreen", line.get("offscreen", False)) if timed else line.get("offscreen", False))
            speaker_match = speaker in subject_ids
            speaker_in_over = speaker in over_ids
            speaker_in_group = speaker in also_ids
            is_insert = framing in {"INSERT", "ECU_INSERT", "DETAIL"} or (isinstance(subject_raw, str) and subject_raw.startswith("prop:"))
            is_wide = framing in WIDE_FRAMINGS
            base_evidence = {
                "shot": sid, "speaker": speaker, "speaker_line": line.get("line"),
                "subject": subject_raw, "over": camera.get("over"), "framing": framing,
                "placement": camera.get("placement"), "offscreen": offscreen,
                "line_duration_sec": round(dur, 3) if dur is not None else None,
                "duration_basis": basis, "shot_duration_sec": _shot_duration(sid, shot, timing_shots),
            }
            # Reaction wording and an offscreen flag alone do not explain why a
            # complete long line remains on a close listener. An explicit review
            # note/hold reason does; inserts and declared group coverage remain
            # legitimate exceptions.
            shot_dur = base_evidence["shot_duration_sec"]
            long_listener = (not speaker_match and not speaker_in_group and not is_insert
                             and dur is not None and dur >= 6.0 and shot_dur
                             and dur / shot_dur >= 0.60 and framing in CLOSE_FRAMINGS
                             and not explicit_reason)
            if long_listener:
                long_listener_count += 1
                issues.append(_issue("LONG_LISTENER_DIALOGUE", "REVIEW",
                    "A complete long line occupies most of a close-up on someone other than the speaker. Reaction wording or an offscreen flag alone does not establish the sustained hold's narrative purpose.",
                    base_evidence,
                    "Would a speaker cut-in, designed OTS, or a shorter listener reaction better serve this beat? Keep the hold when a specific sustained reaction is documented."))
            if offscreen:
                exceptions.append({"code": "EXPLICIT_OFFSCREEN_DIALOGUE", "shot": sid, "speaker": speaker,
                                   "subject": subject_raw, "framing": framing,
                                   "reason": "dialogue line explicitly marked offscreen; insert/reaction/group coverage is an allowed choice"})
                continue
            if speaker_match:
                continue
            # Mark legitimate coverage choices without asserting who must be on camera.
            if speaker_in_group:
                exceptions.append({"code": "SPEAKER_LISTED_IN_GROUP_COVERAGE", "shot": sid, "speaker": speaker,
                                   "subject": subject_raw, "reason": "speaker is also listed in also_in_frame"})
                continue
            if is_wide:
                exceptions.append({"code": "WIDE_OR_ENSEMBLE_CONTEXT", "shot": sid, "speaker": speaker,
                                   "subject": subject_raw, "reason": "wide framing can deliberately hold a speaker within scene geography; verify actual visibility in review"})
                continue
            if explicit_reason:
                exceptions.append({"code": "EXPLICIT_REVIEW_NOTE", "shot": sid, "speaker": speaker,
                                   "subject": subject_raw, "review_note": explicit_reason,
                                   "reason": "the shot includes an explicit review_note/hold reason; preserve it as an intentional choice"})
            elif intentional_reaction:
                exceptions.append({"code": "INTENTIONAL_REACTION_COVERAGE", "shot": sid, "speaker": speaker,
                                   "subject": subject_raw, "over": camera.get("over"),
                                   "reason": "director focus text describes a listener/reaction beat; a short line on the listener may be intentional"})
            else:
                mismatch_count += 1
                msg = "Dialogue speaker and DP subject differ; this may be a deliberate reaction or insert choice, so review intent and coverage rather than enforcing a speaker close-up."
                if is_insert:
                    msg = "A visible dialogue line is assigned while the shot is framed as an insert/prop subject; confirm whether the speaker is intentionally offscreen."
                elif speaker_in_over:
                    msg = "The speaker is listed as the OTS foreground person while another character is the subject; OTS metadata alone does not establish that the speaker's face is visible."
                issues.append(_issue("DIALOGUE_SUBJECT_REVIEW", "REVIEW", msg, base_evidence,
                    "If this is a reaction beat, retain it and consider an adjacent or motivated speaker view for long dialogue; otherwise clarify the intended focus."))

    # Scene and beat summaries make the evidence navigable.
    scene_defs = director.get("scenes", [])
    scene_by_id = {s.get("scene_id"): s for s in scene_defs if isinstance(s, dict) and s.get("scene_id")}
    scene_reviews: list[dict] = []
    by_scene_beat: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for shot in dshots:
        by_scene_beat[(str(shot.get("scene", "unassigned")), str(shot.get("beat", "unassigned")))].append(shot)
    for scene_id, scene in scene_by_id.items():
        beats = []
        curve = scene.get("emotional_curve", [])
        curve_by = {str(e.get("beat")): e for e in curve if isinstance(e, dict) and e.get("beat")} if isinstance(curve, list) else {}
        scene_beats = []
        for (sid_scene, beat), shots in by_scene_beat.items():
            if sid_scene != str(scene_id):
                continue
            shots = sorted(shots, key=lambda x: dshots.index(x))
            dp_for = [pshots.get(x["id"]) for x in shots]
            framings = [_framing(c, x) for x, c in zip(shots, dp_for)]
            families = sorted({f for c in dp_for for f in _move_families(c)})
            scene_beats.append({"beat": beat, "shots": shots, "dp": dp_for, "framings": framings, "families": families,
                                "camera_profiles": [_camera_profile(c, s) for s, c in zip(shots, dp_for)]})
        scene_beats.sort(key=lambda x: min(dshots.index(s) for s in x["shots"]))
        for item in scene_beats:
            beat = item["beat"]
            shot_ids = [s["id"] for s in item["shots"]]
            has_action = any(bool(s.get("actions")) for s in item["shots"])
            close_only = bool(item["framings"]) and all(f in CLOSE_FRAMINGS for f in item["framings"])
            families = item["families"]
            static_or_push = all(f in STATIC_MOVE_TYPES | {"push_in", "no_explicit_move"} for f in families) if families else True
            reasons = [_review_reason(s, pshots.get(s["id"])) for s in item["shots"]]
            reason = "; ".join(sorted({r for r in reasons if r})) or None
            if has_action and close_only and static_or_push:
                pattern = "static_or_unmoved_close" if not any(f == "push_in" for f in families) else "push_only_close"
                issues.append(_issue("ACTION_BEAT_COVERAGE_REVIEW", "REVIEW",
                    "An action beat is covered only by close framings with static/no-explicit movement or push-ins; this can suit a detail, but may hide action mechanics or spatial relations.",
                    {"scene": scene_id, "beat": beat, "shots": shot_ids, "framings": item["framings"], "movement_families": families,
                     "director_actions": [a for s in item["shots"] for a in (s.get("actions", []) or [])], "review_note": reason},
                    "If the audience needs to read the movement, consider one wider relation/action view or a motivated angle/coverage change; no shot quota is implied."))
            beat_curve = curve_by.get(beat, {})
            beats.append({"beat": beat, "shots": shot_ids, "tension": beat_curve.get("tension"), "tone": beat_curve.get("tone"),
                          "framings": item["framings"], "movement_families": families,
                          "camera_profiles": item["camera_profiles"],
                          "has_action": has_action, "review_note": reason})
        # Emotion changes can be checked only when both adjacent beat markers exist.
        for previous, current in zip(scene_beats, scene_beats[1:]):
            prev_key, curr_key = previous["beat"], current["beat"]
            prev_curve, curr_curve = curve_by.get(prev_key), curve_by.get(curr_key)
            if not prev_curve or not curr_curve:
                continue
            pt, ct = prev_curve.get("tension"), curr_curve.get("tension")
            tone_changed = prev_curve.get("tone") != curr_curve.get("tone")
            tension_changed = isinstance(pt, (int, float)) and isinstance(ct, (int, float)) and abs(ct-pt) >= 2
            if not (tone_changed or tension_changed):
                continue
            prev_shot, curr_shot = previous["shots"][-1], current["shots"][0]
            prev_dp, curr_dp = pshots.get(prev_shot["id"]), pshots.get(curr_shot["id"])
            sig_a, sig_b = _coverage_signature(prev_dp, prev_shot), _coverage_signature(curr_dp, curr_shot)
            boundary_reason = _review_reason(prev_shot, prev_dp) or _review_reason(curr_shot, curr_dp)
            if sig_a == sig_b:
                issues.append(_issue("EMOTIONAL_TURN_COVERAGE_REVIEW", "REVIEW",
                    "The declared emotional curve changes at this beat boundary, while the adjacent shots keep the same framing, angle, placement, and movement family.",
                    {"scene": scene_id, "from_beat": prev_key, "to_beat": curr_key,
                     "tension": [pt, ct], "tone": [prev_curve.get("tone"), curr_curve.get("tone")],
                     "boundary_shots": [prev_shot["id"], curr_shot["id"]], "coverage_signature": list(sig_a),
                     "review_note": boundary_reason},
                    "Would a motivated change in distance, angle, relationship view, or movement help mark the turn? Keeping visual continuity is also valid when intentional."))

        seqs = sorted({s.get("seq") for shots in by_scene_beat.values() for s in shots if str(s.get("scene", "unassigned")) == str(scene_id) and s.get("seq")})
        scene_reviews.append({"scene_id": scene_id, "sequence_ids": seqs,
                              "dramatic_question": scene.get("dramatic_question"), "visual_concept": scene.get("visual_concept"),
                              "beats": beats})

    # Long contiguous framing runs are reported by size family, never as a mandated ratio.
    runs: list[dict] = []
    seq_shots: dict[str, list[dict]] = defaultdict(list)
    for shot in dshots:
        if shot.get("seq"):
            seq_shots[str(shot["seq"])].append(shot)
    for seq, shots in seq_shots.items():
        for family, predicate, min_count, min_seconds, code in (
            ("close", lambda f: f in CLOSE_FRAMINGS, 3, 8.0, "LONG_CLOSEUP_RUN"),
            ("ELS", lambda f: f == "ELS", 2, 8.0, "LONG_ELS_RUN"),
        ):
            current: list[dict] = []
            def finish_run() -> None:
                nonlocal current
                if not current:
                    return
                durations = [_shot_duration(s["id"], s, timing_shots) for s in current]
                total = sum(x for x in durations if x is not None)
                enough = len(current) >= min_count and total >= min_seconds
                if family == "ELS" and len(current) == 1 and total >= min_seconds:
                    enough = True
                if enough:
                    camera_runs = [_coverage_signature(pshots.get(s["id"]), s) for s in current]
                    reasons = [_review_reason(s, pshots.get(s["id"])) for s in current]
                    reason = "; ".join(sorted({r for r in reasons if r})) or None
                    runs.append({"code": code, "sequence": seq, "framing_family": family,
                                 "shots": [s["id"] for s in current],
                                 "duration_sec": round(total, 3), "shot_durations_sec": [round(x, 3) if x is not None else None for x in durations],
                                 "camera_signatures": [list(x) for x in camera_runs], "review_note": reason})
                current = []
            for shot in shots:
                framing = _framing(pshots.get(shot["id"]), shot)
                if predicate(framing):
                    current.append(shot)
                else:
                    finish_run()
            finish_run()
    for run in runs:
        issues.append(_issue(run["code"], "REVIEW",
            f"A contiguous {run['framing_family']} framing run lasts {run['duration_sec']:.2f}s. Review whether the sustained scale serves this scene's purpose; no framing quota applies.",
            run,
            "Would a motivated change in scale, angle, or spatial relationship clarify the beat? Retain the run if sustained distance/intimacy is intentional."))

    # Exact adjacent coverage repetition is visible as a neutral run; only sustained,
    # unexplained repetition receives a question. A shared move family alone is not a run.
    repeated_runs: list[dict] = []
    for seq, shots in seq_shots.items():
        current: list[dict] = []
        current_sig: tuple | None = None
        def finish_repeated() -> None:
            nonlocal current, current_sig
            if len(current) >= 2:
                durations = [_shot_duration(s["id"], s, timing_shots) for s in current]
                known_total = sum(x for x in durations if x is not None)
                profiles = [_camera_profile(pshots.get(s["id"]), s) for s in current]
                motives = [p.get("motivation") for p in profiles]
                reasons = [_review_reason(s, pshots.get(s["id"])) for s in current]
                review_note = "; ".join(sorted({r for r in reasons if r})) or None
                motivated_variety = len({str(m).strip() for m in motives if m}) > 1
                run = {"sequence": seq, "shots": [s["id"] for s in current],
                       "coverage_signature": list(current_sig or ()),
                       "duration_sec": round(known_total, 3),
                       "shot_durations_sec": [round(x, 3) if x is not None else None for x in durations],
                       "camera_profiles": profiles, "motivation_varies": motivated_variety,
                       "review_note": review_note}
                repeated_runs.append(run)
                if len(current) >= 3 and known_total >= 6 and not motivated_variety and not review_note:
                    issues.append(_issue("REPEATED_COVERAGE_RUN_REVIEW", "REVIEW",
                        "Several adjacent shots repeat the same full camera coverage signature for a sustained interval; confirm the repetition is intentional.",
                        run,
                        "Would a motivated change in distance, angle, placement, or movement clarify progression? Repetition remains valid when it serves the beat."))
            current, current_sig = [], None
        for shot in shots:
            sig = _coverage_signature(pshots.get(shot["id"]), shot)
            if current and sig != current_sig:
                finish_repeated()
            if not current:
                current_sig = sig
            current.append(shot)
        finish_repeated()

    # Scene and sequence summaries keep separate close-up and ELS diagnostics visible.
    sequence_summaries = []
    for seq, shots in seq_shots.items():
        sequence_summaries.append({"sequence": seq, "shots": [s["id"] for s in shots],
                                   "framings": [_framing(pshots.get(s["id"]), s) for s in shots],
                                   "movement_families": [_move_families(pshots.get(s["id"])) for s in shots],
                                   "camera_profiles": [_camera_profile(pshots.get(s["id"]), s) for s in shots]})

    return {
        "schema_version": 1,
        "tool": "shot_language_review",
        "tool_version": TOOL_VERSION,
        "mode": "read_only_advisory",
        "project": str(project),
        "summary": {
            "shot_count": len(dshots), "scene_count": len(scene_reviews), "dialogue_line_count": dialogue_count,
            "review_issue_count": len(issues), "dialogue_subject_review_count": mismatch_count,
            "long_listener_line_count": long_listener_count,
            "long_closeup_run_count": sum(1 for x in runs if x["code"] == "LONG_CLOSEUP_RUN"),
            "long_els_run_count": sum(1 for x in runs if x["code"] == "LONG_ELS_RUN"),
            "exception_count": len(exceptions),
        },
        "scene_reviews": scene_reviews,
        "sequence_summaries": sequence_summaries,
        "repeated_coverage_runs": repeated_runs,
        "issues": issues,
        "legitimate_choices": exceptions,
        "limitations": [
            "只读取 director.json、dp.json 和可选 timing.json，不读取视频或渲染帧。",
            "dp.over、placement=ots、also_in_frame 都是意图元数据，不证明真实肩部或人物实际进入画面。",
            "对白主体不一致、景别串及静态/重复运镜只产生复核问题，不构成强制规则、比例要求或自动修改。",
            "长台词使用 timing.json 的实际时长；缺少时按 timing.py 的中文字符估算并标注估算依据。",
            "本工具不评估表演成片、轴线实现、取景质量或 G13，也不会为了 G13 建议无动机运镜。",
        ] + ([timing_note] if timing_note else []),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only advisory review of dialogue focus and shot language.")
    parser.add_argument("project", help="project directory containing director.json and dp.json")
    parser.add_argument("--output", required=True, help="write JSON report to this path")
    args = parser.parse_args(argv)
    try:
        report = review_project(args.project)
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except Exception as exc:
        print(json.dumps({"tool": "shot_language_review", "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(report["summary"], ensure_ascii=False))
    print(f"report: {output.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
