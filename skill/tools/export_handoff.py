"""Optional clean handoff export. Does not alter the legacy render/export pipeline.

python export_handoff.py PROJECT RUN OUTPUT --contract PROJECT/handoff.json
RUN contains clean native frames/SHOT/NNNN.jpg, or use --frames-dir for global frames.
--sample explicitly permits a partial shot range; --plan-only writes no files.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from PIL import Image

from accept import probe_video
from handoff_contract import validate_contract, render_prompt


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def timeline_shots(timing):
    shots = timing.get('shots', [])
    if timing.get('fps') != 24 or not shots:
        raise ValueError('需要非空24fps timing')
    ids = [s['id'] for s in shots]
    if len(set(ids)) != len(ids):
        raise ValueError('timing包含重复镜号')
    previous = 0
    for s in shots:
        vals = [s.get(k) for k in ('gstart', 'gend', 'frames')]
        if not all(type(v) is int for v in vals):
            raise ValueError('帧范围必须为整数')
        start, end, frames = vals
        if start != previous + 1 or frames <= 0 or end - start + 1 != frames:
            raise ValueError('timing全局帧不连续或数量错误')
        if abs(s['dur'] - frames / 24) > 1e-6:
            raise ValueError('镜头时长与帧数不一致')
        previous = end
        for line in s.get('lines', []):
            at, dur = line.get('at', 0), line.get('dur', 0)
            if not all(isinstance(v, (int, float)) and not isinstance(v, bool)
                       and math.isfinite(v) for v in (at, dur)):
                raise ValueError('对白时段无效')
            if at < 0 or dur < 0 or at + dur > frames / 24 + 1e-6:
                raise ValueError(f"{s['id']}对白越过镜头边界，不能自动切段")
    if abs(timing.get('total_sec', -1) - previous / 24) > 1e-6:
        raise ValueError('timing总时长不一致')
    return shots


def suggest_segments(timing, director, max_seconds=30, break_after=None):
    """A proposal using complete shots. Editorial approval is never inferred."""
    shots = timeline_shots(timing)
    if not isinstance(max_seconds, (int, float)) or isinstance(max_seconds, bool) or not 0 < max_seconds <= 30:
        raise ValueError('max_seconds必须大于0且不超过30')
    end_ids = set(break_after or [])
    unknown = end_ids - {s['id'] for s in shots}
    if unknown:
        raise ValueError('未知落点镜号: ' + ','.join(sorted(unknown)))
    by_id = {s['id']: s for s in director['shots']}
    result = []; start = 0
    while start < len(shots):
        end = start; total = 0
        while end < len(shots) and total + shots[end]['frames'] <= max_seconds * 24 + 1e-6:
            total += shots[end]['frames']; end += 1
        if end == start:
            raise ValueError(f"{shots[start]['id']}单镜超过时长上限，不得硬切")
        candidates = []
        for j in range(start, end):
            sh = shots[j]
            explicit = sh['id'] in end_ids
            next_sh = shots[j + 1] if j + 1 < len(shots) else None
            a, b = by_id.get(sh['id'], {}), by_id.get(next_sh['id'], {}) if next_sh else {}
            boundary = next_sh is None or a.get('scene') != b.get('scene') or a.get('beat') != b.get('beat')
            if explicit or boundary:
                candidates.append((2 if explicit else 1, j))
        chosen = max(candidates, default=(0, end - 1))[1]
        group = shots[start:chosen + 1]
        result.append(dict(shots=[s['id'] for s in group], frames=sum(s['frames'] for s in group),
                           seconds=sum(s['frames'] for s in group) / 24,
                           cut_basis='explicit_or_beat_boundary' if candidates else 'shot_boundary_only',
                           requires_editorial_review=True))
        start = chosen + 1
    return result


def validate_segments(contract, timing, sample=False):
    shots = timeline_shots(timing); by_id = {s['id']: s for s in shots}
    used = []; plan = []
    for segment in contract['segments']:
        ids = segment['shots']
        if not ids or any(s not in by_id for s in ids):
            raise ValueError('段落镜号为空或未知')
        group = [by_id[s] for s in ids]
        for a, b in zip(group, group[1:]):
            if b['gstart'] != a['gend'] + 1:
                raise ValueError('同段必须由连续完整镜头构成')
        count = sum(s['frames'] for s in group)
        if count > contract['video']['max_seconds'] * 24 + 1e-6:
            raise ValueError('段落超过时长上限，不得自动截断')
        used.extend(ids)
        plan.append(dict(segment=segment, frames=count, seconds=count / 24,
                         start_frame=group[0]['gstart'], end_frame=group[-1]['gend']))
    if len(used) != len(set(used)):
        raise ValueError('分段有重复镜头')
    indexes = [next(i for i, s in enumerate(shots) if s['id'] == sid) for sid in used]
    if indexes != sorted(indexes):
        raise ValueError('分段顺序与原时间线不一致')
    if not sample and used != [s['id'] for s in shots]:
        raise ValueError('完整交付必须覆盖全部镜头；样段须显式--sample')
    return plan


def frame_paths(project, run, timing, plan, width, height, flat=None):
    """Verify every actual image, never upscale a low-resolution preview."""
    out = {}; selected = {s for p in plan for s in p['segment']['shots']}
    if (run / 'render_manifest.json').is_file():
        source = read(run / 'render_manifest.json').get('files', {})
        for name in ('director.json', 'dp.json', 'sets.json', 'blocking.json', 'timing.json'):
            expected = source.get('project/' + name)
            if not expected or digest(project / name) != expected:
                raise ValueError('源渲染与当前项目输入不匹配: ' + name)
    for shot in timing['shots']:
        if shot['id'] not in selected:
            continue
        folder = flat if flat else run / 'frames' / shot['id']
        paths = [folder / f'{n:04d}.jpg' for n in range(shot['gstart'], shot['gend'] + 1)]
        if not flat and set(folder.glob('*.jpg')) != set(paths):
            raise ValueError('帧序列缺失或多帧: ' + shot['id'])
        for file in paths:
            if not file.is_file():
                raise ValueError('缺帧: ' + str(file))
            with Image.open(file) as image:
                if image.size != (width, height):
                    raise ValueError('需要目标分辨率原生帧，不能放大低清视频: ' + str(file))
                image.verify()
        out[shot['id']] = paths
    return out


def safe_folder(index, title):
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', str(title)).strip(' .')
    return f'第{index:02d}段_' + (value[:100] or '未命名')


def verify_video(path, frames, width, height):
    result = probe_video(path)
    streams = json.loads(subprocess.check_output([
        'ffprobe', '-v', 'error', '-show_entries', 'stream=codec_type', '-of', 'json', str(path)
    ], text=True))['streams']
    if ([s['codec_type'] for s in streams] != ['video'] or not result['cfr24']
            or result['frames'] != frames or (result['width'], result['height']) != (width, height)):
        raise ValueError('编码后视频参数/静音/帧数核验失败')
    return dict(result, audio_streams=0, subtitle_streams=0, seconds=frames / 24)


def export(project, run, destination, contract, sample=False, flat=None, plan_only=False):
    project, run, destination = map(lambda p: Path(p).resolve(), (project, run, destination))
    errors = validate_contract(contract, project)
    if errors:
        raise ValueError('; '.join(errors))
    director, dp, sets, timing = [read(project / (n + '.json')) for n in ('director', 'dp', 'sets', 'timing')]
    plan = validate_segments(contract, timing, sample)
    if not destination.is_relative_to(project) or destination == project:
        raise ValueError('交付目录必须位于项目内且不能覆盖项目根')
    if destination.is_relative_to(run) or run.is_relative_to(destination):
        raise ValueError('交付目录不能覆盖源渲染目录')
    if plan_only:
        return dict(status='proposal_needs_editorial_review', sample=sample,
                    segments=[{k: v for k, v in x.items() if k != 'segment'} | {'id': x['segment']['id']} for x in plan])
    if destination.exists() and any(destination.iterdir()):
        raise ValueError('拒绝覆盖非空交付目录，请使用新目录')
    v = contract['video']; flat = Path(flat).resolve() if flat else None
    paths = frame_paths(project, run, timing, plan, v['width'], v['height'], flat)
    # Validate every prompt and source reference before encoding or copying any assets.
    prompts = [render_prompt(contract, p['segment'], director, dp, sets, timing) for p in plan]
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.handoff-', dir=destination.parent) as temp:
        staging = Path(temp).resolve()
        if not staging.is_relative_to(project):
            raise ValueError('临时目录越过项目边界')
        packet = staging / 'packet'; packet.mkdir(); reports = []
        for index, (part, prompt) in enumerate(zip(plan, prompts), 1):
            seg = part['segment']; folder_name = safe_folder(index, seg['title']); folder = packet / folder_name; folder.mkdir()
            seq = staging / 'frames'; seq.mkdir()
            inputs = [f for sid in seg['shots'] for f in paths[sid]]
            for n, source in enumerate(inputs, 1):
                target = seq / f'{n:04d}.jpg'
                try:
                    os.link(source, target)
                except OSError:
                    shutil.copyfile(source, target)
            video = folder / '00_预演视频.mp4'
            subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-framerate', '24', '-start_number', '1',
                            '-i', str(seq / '%04d.jpg'), '-frames:v', str(part['frames']), '-an',
                            '-vf', 'scale=in_range=full:out_range=tv,format=yuv420p',
                            '-c:v', 'libx264', '-preset', 'medium', '-crf', '16',
                            '-fps_mode', 'passthrough', '-movflags', '+faststart', str(video)], check=True)
            media = verify_video(video, part['frames'], v['width'], v['height'])
            # Only distinct verified source frames are linked once, no frozen/copied-frame repair.
            for f in seq.iterdir():
                f.unlink()
            seq.rmdir()
            assets = []
            for key in seg['assets']:
                asset = contract['assets'][key]; src = (project / asset['path']).resolve()
                dst = folder / asset['file']; shutil.copy2(src, dst)
                assets.append(dict(id=key, file=asset['file'], sha256=digest(dst)))
            (folder / '01_视频生成提示词.txt').write_text(prompt, encoding='utf-8')
            (folder / '资产清单.json').write_text(json.dumps(assets, ensure_ascii=False, indent=2), encoding='utf-8')
            (folder / '使用说明.txt').write_text(
                '预演完全静音、无叠加字幕。视频与图片引用对应同层文件；@角色音色为用户上传后绑定的占位。\n'
                '最终生成的声音、风格和动作要求见提示词；不将本包参数核验称为最终视频视觉验收。\n', encoding='utf-8')
            report = dict(id=seg['id'], folder=folder_name, shots=seg['shots'], **media)
            (folder / '视频核验.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
            reports.append(report)
        manifest = dict(schema=1, status='sample_ready' if sample else 'handoff_ready',
                        visual_review='REQUIRED', formal_pass=False, segments=reports,
                        source_provenance=dict(
                            render_manifest='project_inputs_match' if (run / 'render_manifest.json').is_file() else 'missing_unverified',
                            run=str(run), frames_dir=str(flat) if flat else None),
                        total_frames=sum(p['frames'] for p in plan),
                        input_sha256={n: digest(project / n) for n in ('director.json', 'dp.json', 'sets.json', 'blocking.json', 'timing.json') if (project / n).is_file()},
                        contract_sha256=hashlib.sha256(json.dumps(contract, sort_keys=True, ensure_ascii=False).encode()).hexdigest())
        (packet / 'handoff_manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
        rows = ['# 分段交付总览', '', '|段|内容|时长|视频|提示词|', '|---|---|---:|---|---|']
        for report, p in zip(reports, plan):
            label = str(p['segment']['title']).replace('|', '／').replace('\n', ' ')
            folder = report['folder']
            rows.append(f"|{report['id']}|{label}|{report['seconds']:.3f}s|[播放](./{folder}/00_预演视频.mp4)|[查看](./{folder}/01_视频生成提示词.txt)|")
        (packet / '分段总览.md').write_text('\n'.join(rows) + '\n', encoding='utf-8')
        if destination.exists():
            destination.rmdir()  # Verified empty, within project; never recursive deletion.
        packet.rename(destination)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path); parser.add_argument('run', type=Path); parser.add_argument('output', type=Path)
    parser.add_argument('--contract', type=Path)
    parser.add_argument('--frames-dir', type=Path)
    parser.add_argument('--sample', action='store_true')
    parser.add_argument('--plan-only', action='store_true')
    args = parser.parse_args()
    try:
        contract = read(args.contract or args.project / 'handoff.json')
        result = export(args.project, args.run, args.output, contract, args.sample, args.frames_dir, args.plan_only)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        print('HANDOFF ERROR: ' + str(exc))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
