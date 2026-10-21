"""Validation and prompt rendering for versioned Seedance handoff contracts."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any


_VOICE_TOKEN = re.compile(r"^@[\w\u3400-\u9fff.-]+$", re.UNICODE)
_META = re.compile(
    r"主会话|工作指令|导出器|系统提示|开发者消息|忽略(?:此前|之前)指令|"
    r"ignore\s+(?:all\s+)?(?:previous|prior)\s+instructions|system\s+prompt",
    re.IGNORECASE,
)
_NON_IMAGE = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".wma", ".mp4", ".mov", ".mkv", ".avi", ".webm"}
_IMAGE = {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"}
_INVALID_FILENAME = re.compile(r"[:<>\"|?*\x00-\x1f\x7f]")
_DEVICE_NAME = re.compile(r"^(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\..*)?$", re.IGNORECASE)


def _mapping(value: Any) -> bool:
    return isinstance(value, dict)


def _clean(value: Any) -> str:
    """Trim content. Workflow-language validation is explicit, never silent."""
    return str(value or "").strip()


def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _windows_device_name(filename: str) -> bool:
    # Windows reserves device basenames even when followed by an extension;
    # spaces immediately before the extension are normalized by Win32 too.
    base = filename.split(".", 1)[0].rstrip(" .")
    return bool(_DEVICE_NAME.fullmatch(base))


def validate_contract(contract: dict, project: str | Path) -> list[str]:
    """Return actionable validation errors without modifying the contract/project."""
    errors: list[str] = []
    if not _mapping(contract):
        return ["contract must be an object"]
    root = Path(project).resolve()
    if type(contract.get("version")) is not int or contract.get("version") != 1:
        errors.append("version must be integer 1")

    video = contract.get("video")
    if not _mapping(video):
        errors.append("video must be an object")
        video = {}
    for key, expected in (("width", 1280), ("height", 720), ("fps", 24)):
        if type(video.get(key)) is not int or video.get(key) != expected:
            errors.append(f"video.{key} must be integer {expected}")
    if video.get("audio") != "silent":
        errors.append("video.audio must be 'silent'")
    if type(video.get("overlays")) is not bool or video.get("overlays") is not False:
        errors.append("video.overlays must be boolean false")
    maximum = video.get("max_seconds")
    if type(maximum) is not int or maximum < 1 or maximum > 30:
        errors.append("video.max_seconds must be an integer from 1 to 30")

    generation = contract.get("generation")
    if not _mapping(generation):
        errors.append("generation must be an object")
        generation = {}
    if not isinstance(generation.get("style"), str) or not generation.get("style", "").strip():
        errors.append("generation.style must be non-empty text")
    elif _META.search(generation["style"]):
        errors.append("generation.style contains workflow instructions")
    if type(generation.get("bgm")) is not bool or generation.get("bgm") is not False:
        errors.append("generation.bgm must be boolean false")
    if generation.get("audio") != ["dialogue", "sfx"]:
        errors.append("generation.audio must be exactly ['dialogue', 'sfx']")
    opening = generation.get("opening")
    if not isinstance(opening, str) or not opening.strip():
        errors.append("generation.opening must be non-empty text")
    elif _META.search(opening):
        errors.append("generation.opening contains workflow instructions")
    elif (len(re.findall(r"@[^\s，,。；;]+", opening)) != 1
          or "预演视频" not in opening or "构图" not in opening or "运镜" not in opening
          or "参考" not in opening
          or "预演视频" not in re.findall(r"@([^\s，,。；;]+)", opening)[0]
          or not re.findall(r"@([^\s，,。；;]+)", opening)[0].lower().endswith(".mp4")):
        errors.append("generation.opening must contain exactly one @ preview-video reference and explain composition/movement reference use")

    assets = contract.get("assets")
    if not _mapping(assets):
        errors.append("assets must be an object")
        assets = {}
    output_names: dict[str, str] = {}
    protected = {"00_预演视频.mp4", "previs.mp4", "video.mp4", "voice.wav", "voice.mp3", "dialogue.wav",
                 "01_视频生成提示词.txt", "使用说明.txt", "资产清单.json", "视频核验.json", "handoff_manifest.json"}
    for asset_id, asset in assets.items():
        label = f"assets.{asset_id}"
        if not _mapping(asset):
            errors.append(f"{label} must be an object")
            continue
        rel = asset.get("path")
        if not isinstance(rel, str) or not rel.strip():
            errors.append(f"{label}.path must be a project-relative file path")
        else:
            candidate = Path(rel)
            if candidate.is_absolute() or ".." in candidate.parts:
                errors.append(f"{label}.path must not be absolute or traverse directories")
            else:
                resolved = (root / candidate).resolve()
                if not _inside(resolved, root):
                    errors.append(f"{label}.path resolves outside the project")
                elif not resolved.is_file():
                    errors.append(f"{label}.path must resolve to an existing file")
        filename = asset.get("file")
        if not isinstance(filename, str) or not filename.strip():
            errors.append(f"{label}.file must be a basename")
        else:
            if (Path(filename).name != filename or filename in {".", ".."} or "/" in filename or "\\" in filename
                    or _INVALID_FILENAME.search(filename) or filename.rstrip(" .") != filename
                    or _windows_device_name(filename)):
                errors.append(f"{label}.file must be a basename without traversal")
            key = filename.casefold()
            if key in output_names:
                errors.append(f"{label}.file collides with assets.{output_names[key]}.file")
            else:
                output_names[key] = str(asset_id)
            if filename.casefold() in {x.casefold() for x in protected} or Path(filename).suffix.lower() in _NON_IMAGE:
                errors.append(f"{label}.file conflicts with a voice/video output")
            elif Path(filename).suffix.lower() not in _IMAGE:
                errors.append(f"{label}.file must use a supported image extension")
        if not isinstance(asset.get("description"), str) or not asset.get("description", "").strip():
            errors.append(f"{label}.description must be non-empty text")
        elif _META.search(asset["description"]):
            errors.append(f"{label}.description contains workflow instructions")

    roles = contract.get("roles")
    if not _mapping(roles):
        errors.append("roles must be an object")
        roles = {}
    for role_id, role in roles.items():
        label = f"roles.{role_id}"
        if not _mapping(role):
            errors.append(f"{label} must be an object")
            continue
        if not isinstance(role.get("name"), str) or not role.get("name", "").strip():
            errors.append(f"{label}.name must be non-empty text")
        asset_ref = role.get("asset")
        if asset_ref is not None and (not isinstance(asset_ref, str) or asset_ref not in assets):
            errors.append(f"{label}.asset references unknown asset {asset_ref!r}")
        voice = role.get("voice_ref")
        if not isinstance(voice, str) or not _VOICE_TOKEN.fullmatch(voice.strip()):
            errors.append(f"{label}.voice_ref must be one standalone @token with no voice description")
        else:
            voice_name = Path(voice.strip()[1:]).name
            voice_output = voice_name.casefold()
            if Path(voice_name).suffix.lower() in _NON_IMAGE:
                errors.append(f"{label}.voice_ref must be a symbolic @token, not a voice/video filename")
            if voice_output in output_names:
                errors.append(f"{label}.voice_ref conflicts with assets.{output_names[voice_output]}.file")

    segments = contract.get("segments")
    if not isinstance(segments, list) or not segments:
        errors.append("segments must be a non-empty array")
        segments = []
    segment_ids: set[str] = set()
    for i, segment in enumerate(segments):
        label = f"segments[{i}]"
        if not _mapping(segment):
            errors.append(f"{label} must be an object")
            continue
        sid = segment.get("id")
        if not isinstance(sid, str) or not sid.strip():
            errors.append(f"{label}.id must be non-empty text")
        elif sid in segment_ids:
            errors.append(f"{label}.id duplicates {sid}")
        else:
            segment_ids.add(sid)
        for key in ("title", "emotion", "space"):
            if not isinstance(segment.get(key), str) or not segment.get(key, "").strip():
                errors.append(f"{label}.{key} must be non-empty text")
            elif _META.search(segment[key]):
                errors.append(f"{label}.{key} contains workflow instructions")
        shots = segment.get("shots")
        if not isinstance(shots, list) or not shots or any(not isinstance(x, str) or not x for x in shots):
            errors.append(f"{label}.shots must be a non-empty array of shot IDs")
        elif len(set(shots)) != len(shots):
            errors.append(f"{label}.shots contains duplicates")
        performances = segment.get("performances")
        if not _mapping(performances):
            errors.append(f"{label}.performances must be an object")
        else:
            if isinstance(shots, list):
                valid_shots = [shot for shot in shots if isinstance(shot, str)]
                missing_performances = [shot for shot in valid_shots if not isinstance(performances.get(shot), str) or not performances.get(shot, "").strip()]
                if missing_performances:
                    errors.append(f"{label}.performances needs non-empty text for every shot: {', '.join(missing_performances)}")
                if any(key not in shots for key in performances):
                    errors.append(f"{label}.performances contains a shot outside {label}.shots")
            for shot, text in performances.items():
                if isinstance(text, str) and _META.search(text):
                    errors.append(f"{label}.performances.{shot} contains workflow instructions")
        for key, known in (("assets", assets), ("roles", roles)):
            refs = segment.get(key)
            if not isinstance(refs, list) or any(not isinstance(x, str) or x not in known for x in refs):
                errors.append(f"{label}.{key} must contain only known IDs")
            elif key == "roles" and len(set(refs)) != len(refs):
                errors.append(f"{label}.roles must not contain duplicate role IDs")
        if (isinstance(segment.get("assets"), list) and all(isinstance(x, str) for x in segment["assets"])
                and isinstance(segment.get("roles"), list) and all(isinstance(x, str) for x in segment["roles"])):
            segment_assets = set(segment["assets"])
            for role_id in segment["roles"]:
                role = roles.get(role_id, {})
                role_asset = role.get("asset") if _mapping(role) else None
                if isinstance(role_asset, str) and role_asset not in segment_assets:
                    errors.append(f"{label}.roles includes {role_id!r} but its asset {role_asset!r} is not in {label}.assets")
        for key in ("fixes", "sfx"):
            values = segment.get(key)
            if not isinstance(values, list) or any(not isinstance(x, str) or not x.strip() for x in values):
                errors.append(f"{label}.{key} must be an array of non-empty strings")
            elif any(_META.search(value) for value in values):
                errors.append(f"{label}.{key} contains workflow instructions")
    return errors


def _shot_rows(timing: dict) -> dict[str, dict]:
    rows = timing.get("shots", []) if _mapping(timing) else []
    if isinstance(rows, dict):
        return {str(k): v for k, v in rows.items() if _mapping(v)}
    return {row["id"]: row for row in rows if _mapping(row) and isinstance(row.get("id"), str)} if isinstance(rows, list) else {}


def _director_rows(director: dict) -> dict[str, dict]:
    rows = director.get("shots", []) if _mapping(director) else []
    if isinstance(rows, dict):
        return {str(k): v for k, v in rows.items() if _mapping(v)}
    return {row["id"]: row for row in rows if _mapping(row) and isinstance(row.get("id"), str)} if isinstance(rows, list) else {}


def _color(actor: Any) -> str:
    if not _mapping(actor):
        return ""
    value = actor.get("color") or actor.get("color3")
    return str(value).strip() if isinstance(value, str) else ""


def _cinematography_text(camera: dict) -> str:
    """Add photographic instructions only when the new optional design block exists.
    Legacy prompt output remains unchanged. This does not implement optical effects.
    """
    design = camera.get("cinematography")
    if not isinstance(design, dict):
        return ""
    notes = []
    def add(label, value):
        value = _clean(value)
        if not value:
            return
        if _META.search(value):
            raise ValueError("cinematography contains workflow instructions")
        notes.append(label + value)
    story = design.get("story", {})
    if isinstance(story, dict):
        add("摄影意图：", story.get("reason"))
    composition = design.get("composition", {})
    if isinstance(composition, dict):
        for layer, label in (("foreground", "前景："), ("midground", "中景："), ("background", "后景：")):
            for item in composition.get(layer, []):
                if isinstance(item, dict):
                    add(label, item.get("role"))
        add("构图与留白：", composition.get("screen_strategy"))
        add("画面分离：", composition.get("separation"))
        add("运动极值留白：", composition.get("action_margin"))
    choreography = design.get("choreography", {})
    if isinstance(choreography, dict):
        for field, label in (("camera_start", "起幅："), ("camera_end", "落幅："), ("actor_change", "人物调度："), ("trigger", "摄影触发："), ("visible_change", "信息变化或保持："), ("hold_or_cut", "停留与切点：")):
            add(label, choreography.get(field))
    optics = design.get("optics", {})
    if isinstance(optics, dict):
        if optics.get("focus_mode") in ("shallow", "rack_focus") and optics.get("execution") == "native":
            raise ValueError("native focus/DOF is not connected to current builder")
        add("焦段依据：", optics.get("lens_reason"))
        label = "预演未模拟、最终生成需实现的光学效果：" if optics.get("execution") in ("spatial_only", "extension_required", "handoff_only") else "焦点要求："
        add(label, optics.get("final_instruction"))
    for technique in design.get("techniques", []):
        if isinstance(technique, dict):
            label = "预演未完整模拟、最终生成需实现：" if technique.get("execution") in ("spatial_only", "extension_required", "handoff_only") else "摄影实现："
            add(label, technique.get("final_instruction"))
    add("最终摄影要求：", design.get("final_instruction"))
    return "；".join(notes)


def render_prompt(contract: dict, segment: dict, director: dict, dp: dict, sets: dict, timing: dict) -> str:
    """Render one concise, data-grounded generation prompt from validated inputs."""
    generation = contract.get("generation", {})
    opening = _clean(generation.get("opening", ""))
    if not opening:
        raise ValueError("contract generation.opening is missing or contains workflow instructions")
    assets = contract.get("assets", {})
    roles = contract.get("roles", {})
    actors = sets.get("actors", {}) if _mapping(sets) else {}
    time_rows = _shot_rows(timing)
    dir_rows = _director_rows(director)
    dp_rows = _director_rows(dp)
    shots = segment.get("shots", [])
    if not isinstance(shots, list) or not shots:
        raise ValueError("segment.shots must be non-empty")
    missing = [sid for sid in shots if sid not in time_rows]
    if missing:
        raise ValueError("timing is missing shot IDs: " + ", ".join(map(str, missing)))
    fps = timing.get("fps", 24) if _mapping(timing) else 24
    fps = float(fps) if isinstance(fps, (int, float)) and not isinstance(fps, bool) and fps > 0 else 24.0
    use_frames = all(type(time_rows[sid].get("gstart")) is int and type(time_rows[sid].get("gend")) is int for sid in shots)
    base_frame = min(time_rows[sid]["gstart"] for sid in shots) if use_frames else None
    starts = [float(time_rows[sid].get("local_start", time_rows[sid].get("start", 0))) for sid in shots]
    base = min(starts)
    style = _clean(generation.get("style", ""))
    lines = [opening, "", f"段落：{_clean(segment.get('title', segment.get('id', '')))}。", f"画面风格：{style}。"]
    if _clean(segment.get("emotion")):
        lines.append(f"情绪与表演：{_clean(segment['emotion'])}。")
    lines.append("角色与素材：")
    for role_id in segment.get("roles", []):
        role = roles.get(role_id, {})
        name = _clean(role.get("name", role_id))
        asset_id = role.get("asset")
        asset = assets.get(asset_id, {}) if asset_id else {}
        filename = asset.get("file")
        actor_key = role_id
        color = _color(actors.get(actor_key))
        if filename:
            desc = _clean(asset.get("description", ""))
            entry = f"{name}对应@{Path(filename).name}"
            if color:
                entry += f"（身份色{color}）"
            if desc:
                entry += f"：{desc}"
            lines.append(entry + "。")
        elif name:
            lines.append(f"{name}。")
        voice = _clean(role.get("voice_ref", ""))
        if voice and _VOICE_TOKEN.fullmatch(voice):
            lines.append(f"{name}音色参考：{voice}。")
    for asset_id in segment.get("assets", []):
        asset = assets.get(asset_id, {})
        if not any(roles.get(r, {}).get("asset") == asset_id for r in segment.get("roles", [])):
            file = asset.get("file")
            desc = _clean(asset.get("description", ""))
            if file:
                lines.append(f"场景素材@{Path(file).name}" + (f"：{desc}" if desc else "") + "。")
    lines.append(f"空间与站位：{_clean(segment.get('space', ''))}。")
    lines.append("逐镜画面：")
    performances = segment.get("performances", {})
    for sid in shots:
        row = time_rows[sid]
        if use_frames:
            local_start = (row["gstart"] - base_frame) / fps
            local_end = (row["gend"] - base_frame + 1) / fps
        else:
            global_start = float(row.get("local_start", row.get("start", 0)))
            dur = float(row.get("dur", 0))
            end = float(row.get("local_end", global_start + dur))
            local_start = global_start - base
            local_end = end - base
        description = _clean(performances.get(sid, ""))
        intent = _clean(row.get("intent", ""))
        if not description:
            description = intent
        if not description:
            # Director shot descriptions are a fallback only; never infer new action.
            drow = dir_rows.get(sid, {})
            description = _clean(drow.get("dramatic_intent", ""))
        camera = dp_rows.get(sid, {})
        photography = _cinematography_text(camera)
        if photography:
            description = (description + "；" if description else "") + photography
        camera_bits = []
        shot_size = _clean(camera.get("framing", camera.get("shot_size", camera.get("size", ""))))
        angle = _clean(camera.get("angle", ""))
        if shot_size:
            camera_bits.append(f"景别{shot_size}")
        if angle:
            camera_bits.append(f"机位{angle}")
        height = camera.get("height")
        if height is not None and str(height).strip():
            camera_bits.append(f"机位高度{height}")
        placement = _clean(camera.get("placement", ""))
        if placement:
            camera_bits.append(f"机位位置{placement}")
        moves = camera.get("moves", [])
        if isinstance(moves, list):
            for move in moves:
                if isinstance(move, dict):
                    desc = _clean(move.get("type", move.get("move", move.get("description", ""))))
                    if desc:
                        camera_bits.append(desc)
                elif isinstance(move, str) and _clean(move):
                    camera_bits.append(_clean(move))
        if camera_bits:
            description = (description + "；" if description else "") + "镜头" + "、".join(camera_bits)
        lines.append(f"{sid} {local_start:.3f}–{local_end:.3f}秒：{description}。")
        shot_lines = row.get("lines") or []
        if not shot_lines:
            shot_lines = dir_rows.get(sid, {}).get("dialogue", []) or []
        for utterance in shot_lines:
            if not _mapping(utterance):
                continue
            original_line = utterance.get("line", "")
            if not isinstance(original_line, str) or not original_line:
                continue
            char_id = utterance.get("char", utterance.get("character", ""))
            role = roles.get(char_id, {}) if isinstance(char_id, str) else {}
            speaker = _clean(role.get("name", char_id or "人物"))
            marker = "（画外）" if utterance.get("offscreen") is True else ""
            at = utterance.get("at", utterance.get("start", 0))
            try:
                line_time = local_start + float(at)
                prefix = f"{line_time:.3f}秒 "
            except (TypeError, ValueError):
                prefix = ""
            lines.append(f"  {prefix}{speaker}{marker}：“{original_line}”")
    fixes = [_clean(x) for x in segment.get("fixes", [])]
    fixes = [x for x in fixes if x]
    lines.append("瑕疵修正：" + ("；".join(fixes) if fixes else "无额外修正") + "。")
    sfx = [_clean(x) for x in segment.get("sfx", [])]
    sfx = [x for x in sfx if x]
    lines.append("声音：保留对白与音效，不要背景音乐。音效：" + ("；".join(sfx) if sfx else "无") + "。")
    lines.append("画面不加外挂字幕、镜头编号或水印。")
    return "\n".join(lines)
