"""Additive handoff export: integrity, editorial boundaries and real media checks."""
import copy
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import export_handoff as eh


class HandoffExportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='previs-handoff-')
        self.addCleanup(self.tmp.cleanup)
        self.project = Path(self.tmp.name) / 'project'; self.project.mkdir()
        self.run = self.project / 'render'; self.run.mkdir()
        ref = self.project / 'references' / 'hero.png'; ref.parent.mkdir()
        Image.new('RGB', (32, 32), 'blue').save(ref)
        self.timing = dict(fps=24, total_sec=.25, shots=[
            dict(id='SH01', seq='A', start=0, dur=.125, frames=3, gstart=1, gend=3,
                 lines=[dict(char='hero', line='完整台词。', at=.01, dur=.07)]),
            dict(id='SH02', seq='B', start=0, dur=.125, frames=3, gstart=4, gend=6, lines=[])])
        self.director = dict(shots=[dict(id=s['id'], seq=s['seq'], scene='scene', beat='beat', subject='hero.head',
                                        dialogue=[dict(char='hero', line='完整台词。')] if s['id'] == 'SH01' else [])
                                   for s in self.timing['shots']])
        self.dp = dict(shots=[dict(id=s['id'], subject='hero.head', framing='MS', height='eye', moves=[])
                             for s in self.timing['shots']])
        self.contract = dict(version=1,
            video=dict(width=1280, height=720, fps=24, audio='silent', overlays=False, max_seconds=30),
            generation=dict(style='真人电影，胶片质感', bgm=False, audio=['dialogue', 'sfx'],
                            opening='以 @00_预演视频.mp4 为构图与运镜参考，结合最终的图片资产，生成一段真人电影质感的最终视频。'),
            assets=dict(ref=dict(path='references/hero.png', file='01_hero.png', description='蓝色衣服人物外形')),
            roles=dict(hero=dict(name='人物', asset='ref', voice_ref='@人物音色')),
            segments=[dict(id='SEG01', title='完整动作', shots=['SH01', 'SH02'], assets=['ref'], roles=['hero'],
                           emotion='抬眼后松开肩膀', space='人物在门左侧',
                           performances=dict(SH01='人物转头看门。', SH02='人物停稳。'), fixes=[], sfx=['脚步声'])])
        for name, data in [('timing', self.timing), ('director', self.director), ('dp', self.dp),
                           ('sets', dict(actors=dict(hero=dict(color='#123456'))))]:
            (self.project / (name + '.json')).write_text(json.dumps(data), encoding='utf-8')
        for s in self.timing['shots']:
            folder = self.run / 'frames' / s['id']; folder.mkdir(parents=True)
            for n in range(s['gstart'], s['gend'] + 1):
                Image.new('RGB', (1280, 720), (n * 25, 50, 160)).save(folder / f'{n:04d}.jpg')

    def test_complete_shots_partition_and_partial_are_explicit(self):
        plan = eh.validate_segments(self.contract, self.timing)
        self.assertEqual(plan[0]['frames'], 6)
        c = copy.deepcopy(self.contract); c['segments'][0]['shots'] = ['SH01']
        with self.assertRaisesRegex(ValueError, '覆盖全部镜头'):
            eh.validate_segments(c, self.timing)
        self.assertEqual(eh.validate_segments(c, self.timing, sample=True)[0]['frames'], 3)

    def test_reject_duplicate_reordered_and_unknown_shots(self):
        for ids in [['SH01', 'SH01'], ['SH02', 'SH01'], ['MISSING']]:
            c = copy.deepcopy(self.contract); c['segments'][0]['shots'] = ids
            with self.assertRaises(ValueError):
                eh.validate_segments(c, self.timing)

    def test_never_cut_an_oversized_shot_or_spilled_dialogue(self):
        t = copy.deepcopy(self.timing); t['shots'][0]['frames'] = 721; t['shots'][0]['gend'] = 721
        t['shots'][0]['dur'] = 721 / 24; t['shots'][1].update(gstart=722, gend=724); t['total_sec'] = 724 / 24
        with self.assertRaisesRegex(ValueError, '单镜超过'):
            eh.suggest_segments(t, self.director)
        t = copy.deepcopy(self.timing); t['shots'][0]['lines'][0]['dur'] = 1
        with self.assertRaisesRegex(ValueError, '对白越过'):
            eh.validate_segments(self.contract, t)

    def test_proposal_prefers_explicit_editorial_break_and_needs_review(self):
        result = eh.suggest_segments(self.timing, self.director, break_after=['SH01'])
        self.assertEqual([x['shots'] for x in result], [['SH01'], ['SH02']])
        self.assertTrue(all(x['requires_editorial_review'] for x in result))
        with self.assertRaisesRegex(ValueError, '未知落点'):
            eh.suggest_segments(self.timing, self.director, break_after=['BAD'])

    def test_plan_only_does_not_create_output(self):
        dest = self.project / 'bundle'
        report = eh.export(self.project, self.run, dest, self.contract, plan_only=True)
        self.assertFalse(dest.exists())
        self.assertEqual(report['status'], 'proposal_needs_editorial_review')

    def test_missing_low_resolution_and_corrupt_frames_rejected(self):
        paths = self.run / 'frames' / 'SH01'
        bad = paths / '0001.jpg'; bad.unlink()
        with self.assertRaisesRegex(ValueError, '帧序列'):
            eh.export(self.project, self.run, self.project / 'missing', self.contract)
        Image.new('RGB', (480, 270)).save(bad)
        with self.assertRaisesRegex(ValueError, '原生帧'):
            eh.export(self.project, self.run, self.project / 'small', self.contract)
        bad.write_bytes(b'not an image')
        with self.assertRaises(OSError):
            eh.export(self.project, self.run, self.project / 'bad', self.contract)

    def test_nonempty_and_outside_destinations_never_overwritten(self):
        dest = self.project / 'old'; dest.mkdir(); (dest / 'keep.txt').write_text('keep')
        with self.assertRaisesRegex(ValueError, '非空'):
            eh.export(self.project, self.run, dest, self.contract)
        self.assertEqual((dest / 'keep.txt').read_text(), 'keep')
        with self.assertRaisesRegex(ValueError, '项目内'):
            eh.export(self.project, self.run, Path(self.tmp.name) / 'outside', self.contract)
        with self.assertRaisesRegex(ValueError, '源渲染目录'):
            eh.export(self.project, self.run, self.run / 'handoff', self.contract)

    def test_source_manifest_mismatch_rejected(self):
        (self.run / 'render_manifest.json').write_text(json.dumps(dict(files={'project/director.json': 'old'})))
        with self.assertRaisesRegex(ValueError, '不匹配'):
            eh.export(self.project, self.run, self.project / 'stale', self.contract)

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg required')
    def test_real_silent_clean_video_bundle_and_source_preservation(self):
        (self.project / 'blocking.json').write_text('{}')
        before = {str(f): eh.digest(f) for f in self.project.rglob('*') if f.is_file()}
        dest = self.project / 'bundle'
        report = eh.export(self.project, self.run, dest, self.contract)
        self.assertEqual(report['total_frames'], 6)
        self.assertFalse(report['formal_pass'])
        self.assertEqual(report['visual_review'], 'REQUIRED')
        self.assertIn('blocking.json', report['input_sha256'])
        self.assertEqual(report['source_provenance']['render_manifest'], 'missing_unverified')
        folder = dest / report['segments'][0]['folder']
        self.assertTrue((folder / '01_hero.png').is_file())
        self.assertTrue((folder / '01_视频生成提示词.txt').is_file())
        self.assertEqual(report['segments'][0]['audio_streams'], 0)
        self.assertEqual(report['segments'][0]['subtitle_streams'], 0)
        self.assertTrue(report['segments'][0]['cfr24'])
        self.assertEqual(report['segments'][0]['width'], 1280)
        prompt = (folder / '01_视频生成提示词.txt').read_text(encoding='utf-8')
        self.assertEqual(prompt.count('完整台词。'), 1)
        for name, sha in before.items():
            self.assertEqual(eh.digest(name), sha)


if __name__ == '__main__':
    unittest.main()
