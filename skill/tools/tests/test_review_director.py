import unittest,tempfile,json,hashlib,sys,copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]));import review_director as tool

class DirectorReviewTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.p=Path(self.tmp.name)
  self.d={'scenes':[{'scene_id':'S1','rhythm_design':{'strategy':'等待后突然逼近，落空后留反应','beats':[dict(beat='B1',dramatic_change='追者发现目标',tempo='由缓到快',density='增加',reason='追者开始行动',shot_ids=['SH1','SH2','SH3','SH4'],scale_progression='先交代双方，再靠近受惊的听者')]}}],'shots':[]}
  for i in range(1,5):self.d['shots'].append(dict(id='SH'+str(i),scene='S1',beat='B1',shot_size='LS' if i==1 else 'CU',duration_feel='正常',scale_design=dict(reason='让观众看清追者开始行动'+str(i),required_visible=['追者与目标'],why_not_wider_or_tighter='保持双方方向关系',relation_to_previous='靠近被影响的人'),edit_design=dict(entry_event='目标进入视线',exit_event='目标转向出口',duration_reason='保留发现目标后的反应')))
  self.write('director.json',self.d);self.write('timing.json',dict(fps=24,shots=[dict(id=s['id'],dur=2.4) for s in self.d['shots']]));(self.p/'director_design.md').write_text('先建立双方，再加速追逐，失败后看反应。',encoding='utf-8')
 def tearDown(self):self.tmp.cleanup()
 def write(self,n,data):(self.p/n).write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')
 def record(self):
  # A file-existence fixture only; the tool explicitly does not prove media content/viewing.
  (self.p/'sample.blend').write_bytes(b'fixture')
  self.write('director_review.json',dict(status='reviewed',source_sha256={n:tool.digest(self.p/(n+'.json')) for n in ['director','timing']},scene_reviews=[dict(scene='S1',rhythm_observation='实测四镜等长，刻意持续压迫',scale_observation='双方关系可读，后转反应',decision='keep',reason='保留连续等待的主观体验',issues=[],evidence=[dict(path='sample.blend',frame_range=[1,230],viewed=True,observation='记录占位测试',sha256=tool.digest(self.p/'sample.blend'))])]))
 def test_valid_plan(self):self.assertEqual(tool.review(self.p)[1],0)
 def test_missing_scale_reason_rejected(self):
  self.d['shots'][1]['scale_design']['reason']='';self.write('director.json',self.d);self.assertEqual(tool.review(self.p)[1],1)
 def test_missing_coverage_rejected(self):
  self.d['scenes'][0]['rhythm_design']['beats'][0]['shot_ids'].pop();self.write('director.json',self.d);self.assertEqual(tool.review(self.p)[1],1)
 def test_measured_needs_visual_record(self):
  r,c=tool.review(self.p,'measured');self.assertEqual(c,2);self.assertFalse(r['formal_pass'])
 def test_equal_lengths_only_warning(self):
  self.record();r,c=tool.review(self.p,'measured');self.assertEqual(c,0);self.assertTrue(r['warnings']);self.assertFalse(r['aesthetic_quality_scored']);self.assertFalse(r['actual_viewing_machine_verified'])
 def test_stale_review_rejected(self):
  self.record();(self.p/'timing.json').write_text((self.p/'timing.json').read_text()+' ');self.assertEqual(tool.review(self.p,'measured')[1],2)
 def test_image_only_not_continuous_review(self):
  self.record();r=json.loads((self.p/'director_review.json').read_text());r['scene_reviews'][0]['evidence'][0]['path']='still.png';(self.p/'still.png').write_bytes(b'fixture');self.write('director_review.json',r);self.assertEqual(tool.review(self.p,'measured')[1],2)
 def test_invalid_root_json(self):
  self.write('director.json',[]);self.assertEqual(tool.review(self.p)[1],1)
 def test_measured_beat_metrics(self):
  r,c=tool.review(self.p,'measured');self.assertEqual(r['beat_metrics'][0]['shots'],['SH1','SH2','SH3','SH4']);self.assertAlmostEqual(r['beat_metrics'][0]['seconds'],9.6)
 def test_changed_visual_artifact_pending(self):
  self.record();(self.p/'sample.blend').write_bytes(b'changed fixture');self.assertEqual(tool.review(self.p,'measured')[1],2)
 def test_read_only(self):
  before={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in self.p.iterdir()};tool.review(self.p,'measured');after={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in self.p.iterdir()};self.assertEqual(before,after)
if __name__=='__main__':unittest.main()
