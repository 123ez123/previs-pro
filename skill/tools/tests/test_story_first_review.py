"""Story-first is explicit and keeps structural, physical and user spec failures blocking."""
import json,subprocess,sys,unittest
from pathlib import Path
import test_accept_export as fixtures
dump,TOOLS=fixtures.dump,fixtures.TOOLS

class StoryFirstReview(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.GateFixture('test_contact_pass_is_not_full_technical_pass');self.f.setUp();self.addCleanup(self.f.doCleanups)
  self.p=self.f.project
  d=json.loads((self.p/'director.json').read_text())
  for s in d['shots']:
   s.update(scene='S1',beat='B1',duration_feel='正常',why_this_shot='观察人物间距离',camera_motion=dict(type='static'),proxy_level='box_hands',proxy_reason='远景持续持有钥匙，保留手部与道具接触关系',
    scale_design=dict(reason='关系同框',why_not_wider_or_tighter='需看清双方距离',relation_to_previous='延续关系',required_visible=['hero.head']),
    edit_design=dict(entry_event='走近',exit_event='回应',duration_reason='保留动作'))
  d['scenes']=[dict(scene_id='S1',emotional_curve=[dict(beat='B1',tension=5)],rhythm_design=dict(strategy='保持观察距离',beats=[dict(beat='B1',dramatic_change='回应',tempo='平稳',density='随表演',reason='保持人物关系',scale_progression='MS',shot_ids=['SH01','SH02'])]))]
  dump(self.p/'director.json',d);dump(self.p/'agent_contract.json',dict(version=2,shot_review_policy='story_first_v1'))
  (self.p/'director_design.md').write_text('以共同空间读出回应，不强加主观镜头；表演与距离承担情绪。',encoding='utf-8')
 def lint(self):
  r=subprocess.run([sys.executable,str(TOOLS/'lint_shotlist.py'),str(self.p)],capture_output=True,text=True)
  self.assertEqual(r.returncode,0,r.stdout+r.stderr)
  return json.loads((self.p/'lint_report.json').read_text())
 def metric(self,result,prefix):return next(v for k,v in result['metrics'].items() if k.startswith(prefix+' '))
 def test_extreme_emotion_without_pov_is_advice_not_quota(self):
  l=self.lint();self.assertIn('scene_no_pov',[x['code'] for x in l['flags']])
  self.assertFalse(any(x['code']=='scene_no_pov' for x in l['unjustified']))
  proc,r=self.f.gate();self.assertEqual(proc.returncode,0,proc.stdout+proc.stderr)
  self.assertTrue(self.metric(r,'G7')['pass_']);self.assertTrue(self.metric(r,'G6')['pass_'])
 def test_same_fixture_legacy_still_blocks(self):
  (self.p/'agent_contract.json').unlink();l=self.lint()
  self.assertTrue(any(x['code']=='scene_no_pov' for x in l['unjustified']))
  proc,r=self.f.gate();self.assertEqual(proc.returncode,1);self.assertFalse(self.metric(r,'G7')['pass_'])
 def test_missing_story_design_blocks_even_with_valid_proxy_reason(self):
  d=json.loads((self.p/'director.json').read_text());d['shots'][0].pop('scale_design');dump(self.p/'director.json',d)
  self.lint();proc,r=self.f.gate();self.assertEqual(proc.returncode,1);self.assertFalse(self.metric(r,'G7')['pass_'])
 def test_unknown_flag_cannot_self_declare_nonblocking(self):
  self.lint();l=json.loads((self.p/'lint_report.json').read_text());f=dict(shot='SH01',code='unknown_actual_fault',justified=False,blocking=False);l['flags'].append(f);l['unjustified'].append(f);dump(self.p/'lint_report.json',l)
  proc,r=self.f.gate();self.assertEqual(proc.returncode,1);self.assertFalse(self.metric(r,'G11')['pass_'])
 def test_hands_without_content_reason_still_flagged(self):
  d=json.loads((self.p/'director.json').read_text());d['shots'][0].pop('proxy_reason');dump(self.p/'director.json',d)
  l=self.lint();self.assertIn('hands_tier_unneeded',[x['code'] for x in l['unjustified']])
  proc,r=self.f.gate();self.assertEqual(proc.returncode,1);self.assertFalse(self.metric(r,'G6')['pass_'])
 def test_head_detachment_remains_failure(self):
  self.lint();self.f.report['head_attach']['hero']['fails']=['detached'];self.f.write_report()
  proc,r=self.f.gate();self.assertEqual(proc.returncode,1);self.assertFalse(self.metric(r,'G6')['pass_'])
 def test_explicit_user_pov_spec_remains_failure(self):
  self.lint();dump(self.p/'spec.json',dict(min_pov=1));proc,r=self.f.gate('--spec',str(self.p/'spec.json'))
  self.assertEqual(proc.returncode,1);self.assertFalse(r['metrics']['S min_pov']['pass_'])
 def test_slow_moving_or_frozen_frames_not_exempted_by_style(self):
  self.lint();self.f.report['shots'][0]['issues']=['motion: frozen 9 frames'];self.f.write_report()
  proc,r=self.f.gate();self.assertEqual(proc.returncode,1);self.assertFalse(self.metric(r,'G13')['pass_'])
 def test_unsupported_policy_rejected(self):
  dump(self.p/'agent_contract.json',dict(version=2,shot_review_policy='anything_passes'))
  proc,r=self.f.gate();self.assertEqual(proc.returncode,2);self.assertFalse(r['passed'])
 def test_qa_summary_does_not_reintroduce_pov_as_must_fix(self):
  self.lint()
  proc=subprocess.run([sys.executable,str(TOOLS/'qa_review.py'),str(self.p),str(self.f.run)],capture_output=True,text=True)
  self.assertEqual(proc.returncode,0,proc.stderr)
  text=(self.f.run/'qa_summary.md').read_text(encoding='utf-8')
  self.assertIn('拍法统计提示（非必修）',text)
  self.assertNotIn('A 级主观性标记（未说明）: 1',text)

if __name__=='__main__':unittest.main()
