import unittest,tempfile,json,copy,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import spatial_paths,proxy_geometry,motion,review_scale

def path(v=1,cap=2):return dict(knots=[dict(dt=0,pos=[0,0,0],velocity=[0,v,0]),dict(dt=2,pos=[0,2,0],velocity=[0,v,0])],speed_max_mps=cap,acceleration_max_mps2=5)
class SpatialProxyScale(unittest.TestCase):
 def test_path_has_correct_units_and_tangent(self):
  p=spatial_paths.Path3D(path());self.assertAlmostEqual(p.position(1)[1],1);self.assertAlmostEqual(p.velocity(1)[1],1);self.assertAlmostEqual(p.metrics['speed_peak_mps'],1)
 def test_speed_overshoot_rejected_without_retiming(self):
  e=path(v=0,cap=1.2)
  with self.assertRaises(ValueError):spatial_paths.Path3D(e)
 def test_bad_time_and_nonfinite_rejected(self):
  for bad in [float('nan'),-1,0]:
   e=path();e['knots'][-1]['dt']=bad
   with self.assertRaises(ValueError):spatial_paths.Path3D(e)
 def test_actor_path_and_vehicle_attachment_share_world(self):
  s=dict(actors={'A':dict(height=.2,life_scale=0)},vehicles={'B':dict(size=[1,2,.5])},props={},doors={},locations={'L':dict(prims=[])})
  b=dict(sequences=[dict(id='Q',location='L',tracks=[dict(vehicle='B',events=[dict(op='place',t=0,pos=[0,0,0]),dict(path(),op='path3d',t=0)]),dict(actor='A',events=[dict(op='ride',t=0,vehicle='B',offset=[0,0,.5],pose='stand')])])])
  sc=motion.Scene(s,b);self.assertAlmostEqual(sc.actor_state('Q','A',1)['root'][1],1);self.assertAlmostEqual(sc.actor_state('Q','A',1)['root'][2],.5)
 def test_path_start_discontinuity_rejected(self):
  s=dict(actors={'A':dict(height=.2)},vehicles={},props={},doors={},locations={'L':dict(prims=[])})
  b=dict(sequences=[dict(id='Q',location='L',tracks=[dict(actor='A',events=[dict(op='place',t=0,pos=[1,0,0]),dict(path(),op='path3d',t=1)])])])
  with self.assertRaises(ValueError):motion.Scene(s,b)
 def test_proxy_anchor_preserves_metres_and_heading(self):
  p=dict(components=[dict(id='head',shape='ellipsoid',pos=[0,.1,.2],size=[.1,.1,.1])],anchors={'head':dict(part='head')})
  self.assertFalse(proxy_geometry.validate(p));a=proxy_geometry.points(p,0,[1,2,3],90)['head'];self.assertAlmostEqual(a[0],.9);self.assertAlmostEqual(a[2],3.2)
 def test_unknown_component_parent_rejected(self):
  p=dict(components=[dict(id='head',shape='box',parent='absent',pos=[0,0,0],size=[1,1,1])],anchors={'head':dict(part='head')});self.assertTrue(proxy_geometry.validate(p))
 def test_jump_from_carrier_uses_support_then_detaches(self):
  s=dict(actors={'A':dict(height=.2,life_scale=0)},vehicles={'B':dict(size=[1,1,.5])},props={},doors={},locations={'L':dict(prims=[])})
  b=dict(sequences=[dict(id='Q',location='L',tracks=[dict(vehicle='B',events=[dict(op='place',t=0,pos=[0,0,10])]),dict(actor='A',events=[dict(op='ride',t=0,vehicle='B',offset=[0,0,.5],pose='stand'),dict(op='jump',t=1,crouch=.1,apex=.02,to=[.4,0,10])])])])
  sc=motion.Scene(s,b);self.assertAlmostEqual(sc.actor_state('Q','A',1.1)['root'][2],10.5);self.assertIsNone(sc.seqs['Q']['A']['attach'].at(1.1));h=.0001;t=1.2;z=lambda t:sc.actor_state('Q','A',t)['root'][2];self.assertAlmostEqual((z(t+h)-2*z(t)+z(t-h))/h**2,-9.81,places=4)
 def test_raised_door_anchor_includes_hinge_altitude(self):
  s=dict(actors={},vehicles={},props={},doors={'d':dict(hinge=[0,0,16],height=1)},locations={'L':dict(prims=[])})
  sc=motion.Scene(s,dict(sequences=[dict(id='Q',location='L',tracks=[])]));self.assertAlmostEqual(sc.point('Q','door:d',0)[2],16.6)
 def test_jump_waits_for_carrier_track_and_uses_launch_position(self):
  s=dict(actors={'A':dict(height=.2,life_scale=0)},vehicles={'B':dict(size=[1,1,.5])},props={},doors={},locations={'L':dict(prims=[])})
  e=path();e['knots'][0]['pos'][2]=10;e['knots'][1]['pos'][2]=10
  b=dict(sequences=[dict(id='Q',location='L',tracks=[dict(actor='A',events=[dict(op='ride',t=0,vehicle='B',offset=[0,0,.5],pose='stand'),dict(op='jump',t=1,crouch=.1,apex=.02,to=[.4,1.5,10])]),dict(vehicle='B',events=[dict(op='place',t=0,pos=[0,0,10]),dict(e,op='path3d',t=0)])])])
  sc=motion.Scene(s,b);state=sc.actor_state('Q','A',1.1);self.assertAlmostEqual(state['root'][2],10.5);self.assertAlmostEqual(state['root'][1],1.1)
 def fixture(self):
  tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);p=Path(tmp.name);(p/'script.md').write_text('A5薄册的封面采用21x14.8cm，厚度4mm为设计值。',encoding='utf-8')
  self.S=dict(actors={},vehicles={},doors={},props={'book':dict(size=[.148,.21,.004])})
  self.C=dict(version=1,units='metres',items=[dict(ref='prop:book',profile='a5_thin_notebook',size_m=[.148,.21,.004],basis=dict(path='script.md',quote='厚度4mm为设计值'))]);return p
 def save(self,p):
  for name,obj in [('sets.json',self.S),('scale_contract.json',self.C)]:(p/name).write_text(json.dumps(obj,ensure_ascii=False),encoding='utf-8')
 def test_real_size_positive_and_one_metre_book_rejected(self):
  p=self.fixture();self.save(p);self.assertEqual(review_scale.review(p)[1],0)
  self.S['props']['book']['size'][2]=1;self.C['items'][0]['size_m'][2]=1;self.save(p);r,c=review_scale.review(p);self.assertEqual(c,1);self.assertTrue(any('category bounds' in e for e in r['errors']))
 def test_missing_entity_and_missing_basis_rejected(self):
  p=self.fixture();self.C['items']=[];self.save(p);self.assertEqual(review_scale.review(p)[1],1)
 def test_fiction_exception_needs_original_user_quote(self):
  p=self.fixture();self.C['items'][0]['exception']=dict(quote='giant',scope='book');self.save(p);self.assertEqual(review_scale.review(p)[1],1)
 def measured_fixture(self):
  p=self.fixture();self.save(p);(p/'timing.json').write_text(json.dumps(dict(shots=[dict(id='S1',gstart=1,gend=3)])))
  G=dict(source_sha256=review_scale.fingerprint(p),selected_shots=['S1'],frames=[1,2,3],covered_refs=['prop:book'],errors=[],measurements=[dict(frame=f,ref='prop:book',object='book',actual_m=[.148,.21,.004],expected_m=[.148,.21,.004],max_relative_error=0) for f in [1,2,3]])
  return p,G
 def test_measured_scale_recomputes_raw_values(self):
  p,g=self.measured_fixture();f=p/'geometry.json';f.write_text(json.dumps(g));self.assertEqual(review_scale.review(p,'measured',f)[1],0)
  g['measurements'][0]['actual_m'][2]=1;f.write_text(json.dumps(g));self.assertEqual(review_scale.review(p,'measured',f)[1],1)
 def test_measured_scale_rejects_missing_records_and_stale_source(self):
  p,g=self.measured_fixture();f=p/'geometry.json';g['measurements'].pop();f.write_text(json.dumps(g));self.assertEqual(review_scale.review(p,'measured',f)[1],1)
  p,g=self.measured_fixture();f=p/'geometry.json';(p/'script.md').write_text('changed',encoding='utf-8');f.write_text(json.dumps(g));self.assertEqual(review_scale.review(p,'measured',f)[1],1)

if __name__=='__main__':unittest.main()
