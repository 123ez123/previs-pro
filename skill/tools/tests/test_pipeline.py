import sys
"""输入变更不得复用旧帧；错误必须留原始日志和阶段状态。"""
import contextlib
import importlib.util
import io
import json
import shutil
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

TOOLS = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('previs_pipeline', TOOLS/'pipeline.py')
pipeline = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pipeline)


class PipelineTests(unittest.TestCase):
    def test_input_change_refuses_stale_frames_without_deleting_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            out = project/'render'
            out.mkdir()
            data = project/'dp.json'
            data.write_text('{"value":1}')
            first = pipeline.fingerprint(project, {'engine': 'workbench'}, 'Blender test')
            pipeline.guard_cache(out, first)
            frames = out/'frames'
            frames.mkdir()
            sentinel = frames/'old.jpg'
            sentinel.write_bytes(b'keep')
            pipeline.guard_cache(out, first)
            data.write_text('{"value":2}')
            changed = pipeline.fingerprint(project, {'engine': 'workbench'}, 'Blender test')
            with self.assertRaisesRegex(RuntimeError, '拒绝混用旧帧'):
                pipeline.guard_cache(out, changed)
            self.assertEqual(sentinel.read_bytes(), b'keep')

    def test_settings_and_blender_version_invalidate_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            first = pipeline.fingerprint(project, {'res': '480x270'}, 'Blender A')
            size = pipeline.fingerprint(project, {'res': '1280x720'}, 'Blender A')
            version = pipeline.fingerprint(project, {'res': '480x270'}, 'Blender B')
            self.assertNotEqual(first['signature'], size['signature'])
            self.assertNotEqual(first['signature'], version['signature'])

    def test_auto_exposure_change_invalidates_final_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            first = pipeline.fingerprint(project, {'mode': 'final'}, 'Blender A')
            (project/'exposure_auto.json').write_text('{"SH01":1.5}')
            changed = pipeline.fingerprint(project, {'mode': 'final'}, 'Blender A')
            self.assertNotEqual(first['signature'], changed['signature'])

    def test_legacy_output_without_manifest_is_not_adopted(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out/'qa_report.json').write_text('{}')
            with self.assertRaisesRegex(RuntimeError, '无来源清单'):
                pipeline.guard_cache(out, {'signature': 'test'})
            self.assertFalse((out/'render_manifest.json').exists())

    def test_failure_preserves_stage_and_raw_log(self):
        # 用确定不存在的预检数据触发真实子进程失败，尚未调用昂贵 Blender。
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            with patch.dict('os.environ', {'BLENDER': sys.executable}):
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    rc = pipeline.main([str(project), 'out', 'contact'])
            status = json.loads((project/'out/pipeline_status.json').read_text())
            self.assertEqual(rc, 1)
            self.assertEqual(status['stage'], 'preflight')
            self.assertEqual(status['status'], 'failed')
            self.assertNotEqual(status['stages']['preflight']['exit_code'], 0)
            self.assertTrue((project/'out/preflight.log').read_text())

    def test_concurrent_output_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with pipeline.output_lock(Path(tmp)):
                with self.assertRaises(OSError):
                    with pipeline.output_lock(Path(tmp)):
                        self.fail('并发任务不应获得同一输出目录')

    def test_missing_spec_and_unsafe_delivery_rejected_before_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            for options in (['--spec', str(project/'missing.json')],
                            ['--deliver', '--shots=SH01'],
                            ['--deliver', '--motion_proxy=0'],
                            ['--smaples', '4']):
                with contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as error:
                        pipeline.main([str(project), 'out', 'final'] + options)
                self.assertEqual(error.exception.code, 2)
                self.assertFalse((project/'out').exists())

    def test_unknown_shots_stop_before_tts_and_blender(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project/'director.json').write_text('{"shots":[{"id":"SH01"}]}')
            with patch.dict('os.environ', {'BLENDER': sys.executable}):
                with patch.object(pipeline.subprocess, 'run', return_value=SimpleNamespace(returncode=0)) as run:
                    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                        rc = pipeline.main([str(project), 'out', 'check', '--shots=SH999'])
                self.assertEqual(run.call_count, 1)
            self.assertEqual(rc, 1)
            status = json.loads((project/'out/pipeline_status.json').read_text())
            self.assertIn('未知', status['error'])

    def test_equals_scope_is_normalized_and_saved(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project/'director.json').write_text('{"shots":[{"id":"SH01"},{"id":"SH02"}]}')
            (project/'dp.json').write_text('{"shots":[{"id":"SH01"},{"id":"SH02"}]}')
            calls = []

            def mock_process(command, **kwargs):
                calls.append(command)
                if str(TOOLS/'previs_blender.py') in command:
                    (project/'out/qa_report.json').write_text('{}')
                return SimpleNamespace(returncode=0)

            with patch.dict('os.environ', {'BLENDER': sys.executable}):
                with patch.object(pipeline.subprocess, 'run', side_effect=mock_process):
                    with patch.object(pipeline.subprocess, 'check_output', return_value='Blender mock\n'):
                        with contextlib.redirect_stdout(io.StringIO()):
                            rc = pipeline.main([str(project), 'out', 'check', '--shots=SH02', '--save=0'])
            self.assertEqual(rc, 0)
            command = next(c for c in calls if str(TOOLS/'previs_blender.py') in c)
            self.assertEqual(command[command.index('--shots')+1], 'SH02')
            self.assertNotIn('--shots=SH02', command)
            self.assertNotIn('--save', command)
            state = json.loads((project/'out/pipeline_status.json').read_text())
            self.assertEqual(state['scope']['selected_shots'], ['SH02'])
            self.assertTrue(state['scope']['partial'])

    def test_draft_quality_failure_is_deliverable_but_not_formal_or_technical_failure(self):
        for profile, export_rc, accept_rc, expected_rc, expected_status in (
                ('preview', 2, 1, 0, 'preview_needs_fixes'),
                ('final', 2, 1, 1, 'failed'),
                ('preview', 0, 2, 1, 'failed')):
            with self.subTest(profile=profile, accept_rc=accept_rc), tempfile.TemporaryDirectory() as tmp:
                project = Path(tmp)
                (project/'director.json').write_text('{"shots":[{"id":"SH01"}]}')
                (project/'dp.json').write_text('{"shots":[{"id":"SH01"}]}')

                def mock_process(command, **kwargs):
                    if str(TOOLS/'previs_blender.py') in command:
                        (project/'out/qa_report.json').write_text('{}')
                    if str(TOOLS/'export_edit.py') in command:
                        (project/'out/previs.mp4').write_bytes(b'mocked video')
                        return SimpleNamespace(returncode=export_rc)
                    if str(TOOLS/'accept.py') in command:
                        return SimpleNamespace(returncode=accept_rc)
                    return SimpleNamespace(returncode=0)

                with patch.dict('os.environ', {'BLENDER': sys.executable}):
                    with patch.object(pipeline.subprocess, 'run', side_effect=mock_process):
                        with patch.object(pipeline.subprocess, 'check_output', return_value='Blender mock\n'):
                            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                                rc = pipeline.main([str(project), 'out', 'final', '--profile', profile, '--deliver'])
                state = json.loads((project/'out/pipeline_status.json').read_text())
                self.assertEqual(rc, expected_rc)
                self.assertEqual(state['status'], expected_status)
                self.assertEqual(state['visual_review'], 'REQUIRED')
                self.assertTrue((project/'out/previs.mp4').exists())


if __name__ == '__main__':
    unittest.main()
