"""Behavior regressions for sourced real motion and production gates (no aesthetic quotas)."""
import copy,json,math,sys,tempfile,unittest,contextlib,io
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import physics,review_motion_physics as motion_review,review_set,production_gate,pipeline

class StrictBallisticTests(unittest.TestCase):
 def test_release_speed_and_endpoint_both_arcs(self):
  for arc in [10,40]:
   p0=[0,0,1.2];p1=[2,.4,.8];v=6
   t,vel=physics.ballistic(p0,p1,v,arc,strict=True)
   self.assertAlmostEqual(math.dist(vel,[0,0,0]),v,places=10)
   self.assertLess(math.dist(physics.ballistic_pos(p0,vel,t),p1),1e-10)
 def test_impossible_throw_never_accelerated(self):
  with self.assertRaisesRegex(ValueError,'unreachable'):physics.ballistic([0,0,1],[10,0,1],1,30,strict=True)
 def test_nonfinite_and_nonpositive_rejected(self):
  for speed in [0,-1,float('nan'),float('inf')]:
   with self.assertRaises(ValueError):physics.ballistic([0,0,1],[1,0,1],speed,30,strict=True)
 def test_legacy_default_retained(self):
  t,v=physics.ballistic([0,0,1],[10,0,1],1,30)
  self.assertGreater(math.dist(v,[0,0,0]),1)
 def test_short_and_long_solution_distinct(self):
  a=physics.ballistic([0,0,0],[2,0,0],6,10,strict=True)[0]
  b=physics.ballistic([0,0,0],[2,0,0],6,40,strict=True)[0]
  self.assertLess(a,b)

class ContractTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.p=Path(self.tmp.name)
  self.S=dict(actors={'A':dict(height=1.75)},vehicles={},doors={},props={'ball':dict(shape='box',size=[.1,.1,.1])},locations={'L':dict(prims=[])})
  self.B=dict(physics_policy=dict(mode='realistic'),sequences=[dict(id='Q',location='L',tracks=[dict(actor='A',events=[dict(t=0,op='place',pos=[0,0,0],yaw=0),dict(event_id='walk',t=1,op='move',to=[0,3],speed=1.2,verb='walk')]),dict(prop='ball',events=[dict(t=0,op='place',pos=[2,0,2]),dict(event_id='fall',t=0,op='fall',floor_z=0)])])])
  self.C=dict(default_mode='realistic',sources={'s':dict(type='script',path='script.md',quote='Test source',statement='Authored speed and ideal gravity conditions')},cases=[dict(event_id='walk',mode='realistic',source='s',context='flat chosen test speed',allowed_range=[1.2,1.2]),dict(event_id='fall',mode='realistic',source='s',context='short ideal drop')])
  self.D=dict(shots=[dict(id='SH1',seq='Q',dur=8,dialogue=[])])
  (self.p/'script.md').write_text('Test source: adult at a chosen 1.2 m/s; ideal free fall.',encoding='utf-8')
  self.SC=dict(locations=[dict(id='L',scale_basis=dict(source='script.md',statement='authored design'),anchors=[],openings=[],routes=[dict(actor='A',path=[[0,0],[0,3]])])])
  self.save()
 def tearDown(self):self.tmp.cleanup()
 def write(self,n,v):(self.p/n).write_text(json.dumps(v),encoding='utf-8')
 def save(self):
  for n,v in [('sets.json',self.S),('blocking.json',self.B),('director.json',self.D),('motion_contract.json',self.C),('set_contract.json',self.SC)]:self.write(n,v)
 def test_real_walk_and_fall_compiled_metrics(self):
  r,c=motion_review.review(self.p);self.assertEqual(c,0,r)
  self.assertAlmostEqual(r['cases'][0]['measured_ground_peak_mps'],1.2,places=6)
  self.assertAlmostEqual(r['cases'][1]['measured_g_mps2'],9.81,places=4)
  self.assertFalse(r['formal_pass'])
 def test_unsupported_initial_hover_is_rejected(self):
  self.B['sequences'][0]['tracks'][1]['events'][1]['t']=1;self.save()
  r,c=motion_review.review(self.p);self.assertEqual(c,1);self.assertIn('initial prop',str(r['errors']))
 def test_actual_surface_support_passes(self):
  self.S['locations']['L']['prims']=[dict(name='shelf',type='box',center=[2,0,1.85],size=[.5,.5,.2])]
  self.B['sequences'][0]['tracks'][1]['events'][1]['t']=1
  self.C['initial_support']=[dict(seq='Q',entity='ball',ref='set:L/shelf',evidence='authored supported initial condition')];self.save()
  self.assertEqual(motion_review.review(self.p)[1],0)
 def test_forged_surface_contact_fails(self):
  self.S['locations']['L']['prims']=[dict(name='shelf',type='box',center=[2,0,1.3],size=[.5,.5,.2])]
  self.B['sequences'][0]['tracks'][1]['events'][1]['t']=1
  self.C['initial_support']=[dict(seq='Q',entity='ball',ref='set:L/shelf',evidence='claimed support')];self.save()
  self.assertEqual(motion_review.review(self.p)[1],1)
 def test_short_fall_does_not_measure_after_bounce(self):
  self.B['sequences'][0]['tracks'][1]['events'][0]['pos'][2]=.02;self.save()
  r,c=motion_review.review(self.p);self.assertEqual(c,0,r)
  self.assertAlmostEqual(r['cases'][1]['measured_g_mps2'],9.81,places=3)
 def test_missing_explicit_speed_rejected(self):
  del self.B['sequences'][0]['tracks'][0]['events'][1]['speed'];self.save()
  r,c=motion_review.review(self.p);self.assertEqual(c,1);self.assertTrue(any('explicit sourced speed' in e for e in r['errors']))
 def test_chosen_speed_outside_context_range_rejected(self):
  self.B['sequences'][0]['tracks'][0]['events'][1]['speed']=4;self.save();self.assertEqual(motion_review.review(self.p)[1],1)
 def test_nan_speed_rejected(self):
  self.B['sequences'][0]['tracks'][0]['events'][1]['speed']=float('nan');self.save();self.assertEqual(motion_review.review(self.p)[1],1)
 def test_unapproved_exception_rejected(self):
  self.C['cases'][0].update(mode='explicit_exception',exception=dict(rule='teleport',scope='walk only',duration_or_speed='.1s'));self.C['sources']['s']['type']='publication';self.save()
  r,c=motion_review.review(self.p);self.assertEqual(c,1);self.assertTrue(any('authority' in e for e in r['errors']))
 def test_explicit_script_exception_declaration_is_not_engine_approval(self):
  self.C['cases'][0].update(mode='explicit_exception',exception=dict(rule='teleport',scope='walk only',duration_or_speed='.1s'));self.save()
  r,c=motion_review.review(self.p);self.assertEqual(c,0,r)
  self.assertEqual(r['cases'][0]['status'],'explicit_exception_declared_not_engine_acceptance');self.assertFalse(r['formal_pass'])
 def test_forged_local_quote_rejected(self):
  self.C['sources']['s']['quote']='Invented';self.save();self.assertEqual(motion_review.review(self.p)[1],1)
 def test_clear_route_passes(self):self.assertEqual(review_set.review(self.p)[1],0)
 def test_blocked_route_fails_and_names_obstacle(self):
  self.S['locations']['L']['prims']=[dict(name='wall',type='box',center=[0,1.5,1],size=[2,.2,2])];self.save()
  r,c=review_set.review(self.p);self.assertEqual(c,1);self.assertIn('wall',str(r['errors']))
 def test_solid_wall_cannot_be_called_open_door(self):
  self.S['locations']['L']['prims']=[dict(name='wall',type='box',center=[0,1.5,1],size=[2,.2,2])]
  self.SC['locations'][0]['openings']=[dict(center=[0,1.5,1.1],width_m=1,height_m=2.2,wall_axis='x',actors=['A'],evidence='test design')];self.save()
  r,c=review_set.review(self.p);self.assertEqual(c,1);self.assertTrue(any('blocks declared opening' in e for e in r['errors']))
 def test_low_opening_rejected(self):
  self.SC['locations'][0]['openings']=[dict(center=[0,2,.8],width_m=1,height_m=1.6,wall_axis='x',actors=['A'],evidence='test')];self.save()
  self.assertEqual(review_set.review(self.p)[1],1)
 def test_malformed_inputs_report_not_traceback(self):
  self.write('set_contract.json',[]);self.assertEqual(review_set.review(self.p)[1],1)
  self.write('motion_contract.json',[]);self.assertEqual(motion_review.review(self.p)[1],1)
  self.write('agent_contract.json',[]);self.write('asset_director_handoff.json',{});self.assertEqual(production_gate.review(self.p)[1],1)
 def test_missing_case_rejected(self):
  self.C['cases'].pop();self.save();self.assertEqual(motion_review.review(self.p)[1],1)
 def test_audits_do_not_write_inputs(self):
  before={p.name:p.read_bytes() for p in self.p.iterdir()};motion_review.review(self.p);review_set.review(self.p)
  self.assertEqual(before,{p.name:p.read_bytes() for p in self.p.iterdir()})

class PipelineV2Tests(unittest.TestCase):
 def test_bad_plan_stops_before_tts_or_blender(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp);(p/'director.json').write_text('{"shots":[{"id":"SH1"}]}');(p/'agent_contract.json').write_text('{}');calls=[]
   def run(command,**kwargs):
    calls.append(command);return SimpleNamespace(returncode=1 if any(str(x).endswith('production_gate.py') for x in command) else 0)
   with patch.dict('os.environ',{'BLENDER':sys.executable}),patch.object(pipeline.subprocess,'run',side_effect=run),contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):rc=pipeline.main([str(p),'out','check'])
   self.assertEqual(rc,1);self.assertEqual(len(calls),2)
   self.assertFalse(any(str(x).endswith('tts.py') for c in calls for x in c))
 def test_contract_change_invalidates_cache(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp);f=p/'motion_contract.json';f.write_text('{}');a=pipeline.fingerprint(p,{},'test');f.write_text('{"changed":true}');b=pipeline.fingerprint(p,{},'test');self.assertNotEqual(a['signature'],b['signature'])

if __name__=='__main__':unittest.main()
