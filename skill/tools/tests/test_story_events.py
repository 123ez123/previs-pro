import sys,json,tempfile,copy,unittest
from pathlib import Path
TOOLS=Path(__file__).resolve().parents[1];sys.path.insert(0,str(TOOLS))
import story_events,proxy_hands,pipeline,motion,math

class StoryEventTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.p=Path(self.tmp.name)
  s={'actors':{k:{'height':1.75,'color':'#111111'} for k in ['A','B']},'props':{'keys':{'size':[.12,.045,.02]}},'locations':{'yard':{'prims':[]}}}
  b={'sequences':[{'id':'Q','location':'yard','tracks':[{'actor':'A','events':[{'op':'place','t':0,'pos':[0,-.8,0],'yaw':-90,'pose':'offer_R'},{'op':'pose','t':3.1,'pose':'stand','dur':.3}]},{'actor':'B','events':[{'op':'place','t':0,'pos':[2.8,-.2,0],'yaw':90,'pose':'offer_R'},{'op':'move','t':.2,'to':[1.1437094793,-1.2],'verb':'walk','speed':1.2,'yaw_end':90}]},{'prop':'keys','events':[{'op':'attach','t':0,'actor':'A','part':'hand_R'},{'op':'attach','t':3,'actor':'B','part':'hand_R'}]}]}]}
  d={'shots':[{'id':'SH01','story_events':['pass_key'],'dialogue':[{'char':'B','offscreen':True,'line':'Thanks'}]}]};dp={'shots':[{'id':'SH01','story_events':['pass_key'],'subject':'prop:keys'}]};t={'fps':24,'shots':[{'id':'SH01','seq':'Q','start':0,'dur':4,'frames':96,'gstart':1,'gend':96,'lines':[]}]}
  e={'version':1,'events':[{'id':'pass_key','seq':'Q','intent':'show transfer','source':{'file':'script.md','quote':'after contact'},'shots':['SH01'],'visibility':[{'id':'visible_key','ref':'prop:keys','window':[2.8,3.3],'min_fraction':.5,'min_run_frames':6}],'handover':{'prop':'keys','from':'A','to':'B','at':3,'contact_tolerance_m':.02,'max_transfer_step_m':.03,'release':{'at':3.8,'min_separation_m':.08}}}]}
  for name,data in [('sets.json',s),('blocking.json',b),('director.json',d),('dp.json',dp),('timing.json',t),('story_events.json',e)]:self.write(name,data)
  (self.p/'script.md').write_text('A gives key to B after contact.',encoding='utf-8')
 def tearDown(self):self.tmp.cleanup()
 def write(self,n,x):(self.p/n).write_text(json.dumps(x),encoding='utf-8')
 def read(self,n):return json.loads((self.p/n).read_text())
 def codes(self,r):return {x['code'] for x in r['errors']}
 def geometry(self):
  frames=[dict(frame=n+1,anchor_inside=True,visible_fraction=1,amodal_width_px=100,amodal_height_px=20) for n in range(96) if 2.8<=n/24<3.3]
  return {'source_sha256':story_events.hashes(self.p),'checks':[{'event':'pass_key','check':'visible_key','passed':True,'frames':frames}],'errors':[]}
 def test_valid_plan_does_not_claim_geometry(self):
  r,c=story_events.review(self.p);self.assertEqual(c,0,r);self.assertEqual(r['status'],'plan_pass_geometry_pending');self.assertFalse(r['formal_pass'])
 def test_early_owner_detects_actual_switch_time_and_jump(self):
  b=self.read('blocking.json');b['sequences'][0]['tracks'][2]['events'][1]['t']=.5;self.write('blocking.json',b)
  r,c=story_events.review(self.p);self.assertEqual(c,1);self.assertTrue({'CONTACT_GAP','OWNER_TIME','PROP_JUMP'}<=self.codes(r));self.assertTrue(any(x.get('time_sec')==.5 for x in r['errors']))
 def test_downstream_cannot_drop_director_event(self):
  d=self.read('dp.json');d['shots'][0]['story_events']=[];self.write('dp.json',d);r,c=story_events.review(self.p);self.assertEqual(c,1);self.assertIn('HANDOFF',self.codes(r))
 def test_actual_source_quote_required(self):
  (self.p/'script.md').write_text('unrelated');r,c=story_events.review(self.p);self.assertEqual(c,1);self.assertIn('SOURCE',self.codes(r))
 def test_missing_measured_evidence_never_passes(self):
  r,c=story_events.review(self.p,'measured');self.assertEqual(c,1);self.assertIn('STALE_GEOMETRY',self.codes(r))
 def test_offscreen_voice_allowed_without_face_requirement(self):
  r,c=story_events.review(self.p,'measured',self.geometry());self.assertEqual(c,0,r)
 def test_visibility_fault_propagates(self):
  g=self.geometry();g['errors']=[story_events.issue('VISIBILITY','pass_key','key out',3)];r,c=story_events.review(self.p,'measured',g);self.assertEqual(c,1);self.assertIn('VISIBILITY',self.codes(r))
 def test_changed_dp_invalidates_geometry(self):
  g=self.geometry();d=self.read('dp.json');d['shots'][0]['lens_mm']=110;self.write('dp.json',d);r,c=story_events.review(self.p,'measured',g);self.assertEqual(c,1);self.assertIn('STALE_GEOMETRY',self.codes(r))
 def test_unsupported_vfx_not_certified(self):
  s=self.read('sets.json');s['props']['keys']['vfx']=True;self.write('sets.json',s);r,c=story_events.review(self.p);self.assertEqual(c,1);self.assertIn('INVALID_CONTRACT',self.codes(r))
 def test_event_change_invalidates_render_cache(self):
  before=pipeline.fingerprint(self.p,{},'test');e=self.read('story_events.json');e['events'][0]['intent']='new meaning';self.write('story_events.json',e);self.assertNotEqual(before['signature'],pipeline.fingerprint(self.p,{},'test')['signature'])
 def test_old_project_compatible(self):
  (self.p/'story_events.json').unlink();r,c=story_events.review(self.p);self.assertEqual((c,r['status']),(0,'not_enabled'))
 def test_empty_contract_requires_reason(self):
  self.write('story_events.json',{'version':1,'events':[]});self.assertEqual(story_events.review(self.p)[1],1)
 def test_palm_opt_in_and_other_side_default(self):
  h={'shape':'palm','size':[.035,.02,.07],'offset':[0,.025,-.025]};self.assertIsNone(proxy_hands.spec({},'R'));self.assertEqual(proxy_hands.spec({'hand_proxy':{'R':h}},'R'),h);self.assertIsNone(proxy_hands.spec({'hand_proxy':{'R':h}},'L'))
 def test_palm_invalid_units_rejected(self):
  with self.assertRaises(ValueError):proxy_hands.spec({'hand_proxy':{'shape':'palm','size':[0,.02,.07],'offset':[0,0,0]}},'R')
 def test_forged_pass_flag_cannot_replace_raw_window(self):
  g=self.geometry()
  for f in g['checks'][0]['frames']:f['visible_fraction']=0
  r,c=story_events.review(self.p,'measured',g);self.assertEqual(c,1);self.assertIn('VISIBILITY',self.codes(r))
 def test_missing_window_frames_rejected(self):
  g=self.geometry();g['checks'][0]['frames'].pop();r,c=story_events.review(self.p,'measured',g);self.assertEqual(c,1);self.assertIn('GEOMETRY_COVERAGE',self.codes(r))
 def test_hand_orient_attachment_uses_arm_rotation(self):
  b=self.read('blocking.json');b['sequences'][0]['tracks'][2]['events'][0].update(orient=True,offset=[0,.08,0]);sc=motion.Scene(self.read('sets.json'),b)
  st=sc.actor_state('Q','A',1);R=st['pts']['_R']['hand_R'];expected=motion.add(st['pts']['hand_R'],motion.mv(R,[0,.08,0]));self.assertLess(math.dist(sc.point('Q','prop:keys',1),expected),1e-8);self.assertGreater(math.dist(motion.mv(R,[0,.08,0]),motion.mv(st['pts']['_R']['body'],[0,.08,0])),.05)
if __name__=='__main__':unittest.main()
