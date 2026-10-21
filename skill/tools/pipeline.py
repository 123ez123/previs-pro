"""可续跑的预演入口：保留旧 contact/final/check 命令，按需一键交付预览。"""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

TOOLS = Path(__file__).resolve().parent


def write_json(path, value):
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    tmp.replace(path)


@contextlib.contextmanager
def output_lock(out):
    """系统锁随进程退出自动释放，中断后无需删除锁文件便可续跑。"""
    with (out / '.pipeline.lock').open('a+b') as handle:
        if os.name == 'nt':
            import msvcrt
            handle.seek(0)
            handle.write(b'0')
            handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def fingerprint(project, settings, blender_version):
    # 按内容而非修改时间判断；保守包含全部工具，尚未实现逐镜依赖缓存。
    files = [project / name for name in ('script.md', 'director.json', 'dp.json',
             'sets.json', 'blocking.json', 'spec.json', 'timing.json', 'agent_contract.json', 'asset_manifest.json', 'asset_director_handoff.json', 'motion_contract.json', 'set_contract.json', 'resource_selection.json', 'story_events.json','scale_contract.json','original_script.md')]
    # contact 会生成曝光缓存；final 只读取它，曝光变更也必须使旧正式帧失效。
    if settings.get('mode') == 'final':
        files.append(project/'exposure_auto.json')
    files += sorted((project / 'audio').glob('*.wav'))
    files += [project / 'audio' / 'manifest.json']
    files += sorted(TOOLS.glob('*.py')) + sorted(TOOLS.glob('*.sh'))
    files += sorted((TOOLS.parent/'library').rglob('*.json'))
    files += [TOOLS.parent/'references/REAL_SCALE_PROFILES.json']
    hashes = {}
    for file in files:
        if file.is_file():
            group = 'tools' if file.parent == TOOLS else 'library' if file.is_relative_to(TOOLS.parent/'library') else 'reference' if file.is_relative_to(TOOLS.parent/'references') else 'project'
            rel = file.name if group in ('tools', 'library','reference') else str(file.relative_to(project))
            hashes[group + '/' + rel] = hashlib.sha256(file.read_bytes()).hexdigest()
    payload = dict(schema=1, files=hashes, settings=settings, blender=blender_version)
    payload['signature'] = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    return payload


def guard_cache(out, manifest):
    path = out / 'render_manifest.json'
    if path.exists():
        previous = json.loads(path.read_text())
        if previous.get('signature') != manifest['signature']:
            raise RuntimeError('输入、工具版本或渲染设置已改变，拒绝混用旧帧。请使用新的输出目录；旧目录已保留。')
    elif any((out / name).exists() for name in ('frames', 'stills', 'qa_report.json', 'previs.blend')):
        raise RuntimeError('输出目录已有无来源清单的旧产物，不能安全续渲。请使用新的输出目录。')
    write_json(path, manifest)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', type=Path)
    parser.add_argument('output', help='项目内输出目录名，或独立的绝对路径')
    parser.add_argument('mode', choices=('contact', 'final', 'check'), nargs='?', default='contact')
    parser.add_argument('--profile', choices=('preview', 'review', 'final'))
    parser.add_argument('--deliver', action='store_true', help='渲染后混音、导出、验收；仅用于 final 模式')
    parser.add_argument('--spec', type=Path)
    # 显式解析再按Blender脚本要求转成“--键 值”，支持等号写法且拒绝拼错参数。
    parser.add_argument('--shots')
    parser.add_argument('--res')
    parser.add_argument('--samples', type=int)
    parser.add_argument('--engine', choices=('eevee', 'workbench'))
    parser.add_argument('--exposure', type=float)
    for flag in ('motion_proxy', 'keep_proxy', 'save'):
        parser.add_argument('--' + flag, choices=('0', '1'))
    args = parser.parse_args(argv)
    extra = []
    for key in ('shots', 'res', 'samples', 'engine', 'exposure', 'motion_proxy', 'keep_proxy'):
        value = getattr(args, key)
        if value is not None:
            extra += ['--' + key, str(value)]
    project = args.project.expanduser().resolve()
    out = Path(args.output).expanduser()
    out = (out if out.is_absolute() else project / out).resolve()
    if not project.is_dir() or out == project or out in project.parents:
        parser.error('项目不存在，或输出目录覆盖了项目/父目录')
    if args.spec:
        args.spec = args.spec.expanduser().resolve()
    spec_to_validate = args.spec or (project/'spec.json' if args.deliver and (project/'spec.json').exists() else None)
    if spec_to_validate:
        try:
            spec_value = json.loads(spec_to_validate.read_text(encoding='utf-8'))
            if not isinstance(spec_value, dict):
                raise ValueError('spec 顶层必须是对象')
        except (OSError, ValueError) as exc:
            parser.error(f'指定的验收 spec 不可读或无效：{exc}')
    if args.deliver and (args.mode != 'final' or args.shots is not None):
        parser.error('--deliver 需要 final 模式和完整镜头范围；局部回归不能冒充全片交付')
    if args.deliver and args.motion_proxy == '0':
        parser.error('--motion_proxy 0 仅供调试，不能用于 --deliver 完整验收')
    if args.res:
        try:
            width, height = (int(v) for v in args.res.split('x'))
            if min(width, height) <= 0:
                raise ValueError()
        except ValueError:
            parser.error('--res 必须为正整数宽x高，如480x270')
    if args.samples is not None and args.samples <= 0:
        parser.error('--samples 必须大于0')
    profile = args.profile or ('final' if args.mode == 'final' else args.mode)
    if args.mode != 'final' and args.profile:
        parser.error('--profile 仅用于 final 全帧渲染模式')
    if profile == 'preview':
        render_args = ['--res', '480x270', '--samples', '4', '--engine', 'workbench']
    elif profile == 'review':
        render_args = ['--res', '960x540', '--samples', '8', '--engine', os.environ.get('ENGINE', 'eevee')]
    elif profile == 'final':
        render_args = ['--res', '1280x720', '--engine', os.environ.get('ENGINE', 'eevee')]
    else:
        render_args = ['--res', '480x270', '--samples', '4']
    if args.save != '0':
        render_args += ['--save', '1']
    render_args += extra
    blender = os.environ.get('BLENDER') or shutil.which('blender')
    if blender and not Path(blender).is_file():
        blender = shutil.which(blender)
    if not blender or not Path(blender).is_file():
        parser.error('找不到 Blender；请先 source ~/previs-pro/env.sh 或设置 BLENDER')
    out.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    state = dict(schema=1, profile=profile, mode=args.mode, project=str(project), output=str(out),
                 status='running', stages={}, quality='NOT_CHECKED', visual_review='REQUIRED', video=None)
    state_path = out / 'pipeline_status.json'

    def run(stage, command, log, allowed=(0,)):
        state['stage'] = stage
        write_json(state_path, state)
        print(f'[阶段] {stage}；日志：{log}', flush=True)
        t0 = time.monotonic()
        with log.open('w', encoding='utf-8') as handle:
            result = subprocess.run([str(x) for x in command], stdout=handle, stderr=subprocess.STDOUT)
        state['stages'][stage] = dict(seconds=round(time.monotonic()-t0, 3), exit_code=result.returncode, log=str(log))
        write_json(state_path, state)
        if result.returncode not in allowed:
            print('\n'.join(log.read_text(errors='replace').splitlines()[-30:]), flush=True)
            raise RuntimeError(f'{stage} 失败，退出码 {result.returncode}；原文见 {log}')
        return result.returncode

    py = sys.executable
    try:
        with output_lock(out):
            try:
                run('preflight', [py, TOOLS/'preflight.py', project, '--output', out/'preflight.json'], out/'preflight.log')
                all_shots = [s['id'] for s in json.loads((project/'director.json').read_text())['shots']]
                selected = args.shots.split(',') if args.shots is not None else all_shots
                if (not selected or any(not s or s not in all_shots for s in selected)
                        or len(set(selected)) != len(selected)):
                    raise RuntimeError('--shots 包含空值、未知或重复镜头；未开始TTS/Blender')
                state['scope'] = dict(partial=set(selected) != set(all_shots), selected_shots=selected,
                                      project_shots=len(all_shots))
                agent_v2 = (project/'agent_contract.json').is_file()
                if agent_v2:
                    run('production_plan', [py, TOOLS/'production_gate.py', project, '--stage', 'plan', '--output', out/'production_plan.json'], out/'production_plan.log')
                    if json.loads((project/'agent_contract.json').read_text(encoding='utf-8-sig')).get('resource_library_required'):
                        run('resource_selection', [py, TOOLS/'resource_library.py', 'validate', '--project', project, '--output', out/'resource_selection_check.json'], out/'resource_selection.log')
                run('tts', [py, TOOLS/'tts.py', project], out/'tts.log')
                run('timing', [py, TOOLS/'timing.py', project], project/'timing.txt')
                import story_events
                if story_events.enabled(project):
                    run('story_events_plan', [py,TOOLS/'review_story_events.py',project,'--stage','plan','--output',out/'story_events_plan.json'],out/'story_events_plan.log')
                camera_required = agent_v2 and json.loads((project/'agent_contract.json').read_text(encoding='utf-8-sig')).get('camera_contract_required', False)
                dp_input = json.loads((project/'dp.json').read_text(encoding='utf-8-sig'))
                if camera_required or any('camera_contract' in d for d in dp_input['shots']):
                    run('camera_execution_plan', [py, TOOLS/'review_camera_execution.py', project, '--output', out/'camera_execution_plan.json'] + (['--require'] if camera_required else []), out/'camera_execution_plan.log')
                if agent_v2:
                    run('motion_physics', [py, TOOLS/'review_motion_physics.py', project, '--output', out/'motion_physics.json'], out/'motion_physics.log')
                run('lint', [py, TOOLS/'lint_shotlist.py', project], project/'lint.txt')
                version = subprocess.check_output([blender, '--version'], text=True).splitlines()[0]
                manifest = fingerprint(project, dict(mode=args.mode, profile=profile, args=render_args,
                                       blender_path=str(Path(blender).resolve())), version)
                guard_cache(out, manifest)
                run('blender', [blender, '-b', '--factory-startup', '--python-exit-code', '70',
                    '--python', TOOLS/'previs_blender.py', '--', project, out, args.mode] + render_args,
                    out/'blender.log')
                if not (out/'qa_report.json').is_file():
                    raise RuntimeError('Blender 未生成 qa_report.json，不能将进程退出视为完成')
                if story_events.enabled(project):
                    run('story_events_measured', [py,TOOLS/'review_story_events.py',project,'--stage','measured','--geometry',out/'story_event_geometry.json','--output',out/'story_events_measured.json'],out/'story_events_measured.log')
                if args.mode == 'contact':
                    run('contact_sheet', [py, TOOLS/'contact_sheet.py', project, out, out/'contact.png'], out/'contact_sheet.log')
                run('qa_summary', [py, TOOLS/'qa_review.py', project, out], out/'qa_summary.log')
                if agent_v2:
                    review_rc = run('production_visual_record', [py, TOOLS/'production_gate.py', project, '--stage', 'measured', '--output', out/'production_visual_record.json'], out/'production_visual_record.log', allowed=(0, 2))
                    state['production_review'] = 'record_complete' if review_rc == 0 else 'visual_review_pending'
                    if args.deliver and profile != 'preview' and review_rc != 0:
                        raise RuntimeError('导演/摄影视觉复审未完成，工程与渲染已保留；不得称为正式完成')
                if args.deliver:
                    mix, video = out/'mix.wav', out/'previs.mp4'
                    run('audio_mix', [py, TOOLS/'audio_mix.py', project, out, mix], out/'audio_mix.log')
                    export_rc = run('export_edit', [py, TOOLS/'export_edit.py', project, out, video, mix],
                                    out/'export_edit.log', allowed=(0, 2))
                    if not video.is_file():
                        raise RuntimeError('导出未生成视频')
                    state['video'] = str(video)
                    command = [py, TOOLS/'accept.py', project, out, '--stage', 'final', '--video', video]
                    spec = args.spec.expanduser().resolve() if args.spec else project/'spec.json'
                    if spec.is_file():
                        command += ['--spec', spec]
                    elif args.spec:
                        raise RuntimeError(f'指定的验收 spec 不存在：{spec}')
                    accept_rc = run('accept', command, out/'accept.log', allowed=(0, 1, 2))
                    if accept_rc == 2:
                        raise RuntimeError('验收证据不完整或技术错误；见 accept.log')
                    state['quality'] = 'PASS' if accept_rc == 0 and export_rc == 0 else 'FAIL'
                    if profile != 'preview' and state['quality'] != 'PASS':
                        raise RuntimeError('质量验收失败；保留视频供审阅，禁止标为合格成片')
                state['status'] = ('preview_needs_fixes' if state['quality'] == 'FAIL' else
                                   'preview_ready' if args.deliver and profile == 'preview' else
                                   'technical_pass_needs_visual_review' if args.deliver else 'rendered_needs_visual_review')
                return 0
            except Exception as exc:
                state['status'] = 'failed'
                state['error'] = str(exc)
                print(str(exc), file=sys.stderr, flush=True)
                return 1
            finally:
                state['elapsed_seconds'] = round(time.monotonic()-started, 3)
                write_json(state_path, state)
                print(f"状态：{state['status']}；耗时 {state['elapsed_seconds']:.1f} 秒；记录：{state_path}", flush=True)
    except (OSError, BlockingIOError) as exc:
        print(f'无法锁定输出目录，可能已有任务正在使用：{exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
