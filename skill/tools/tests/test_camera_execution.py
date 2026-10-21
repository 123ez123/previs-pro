"""Camera invariants measured independently of the solver implementation."""
import math
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cammoves
import camera_contract as contract
import resource_library as library
import json
import tempfile
import copy


def matrix_xyz(rot):
    x, y, z = rot
    cx, sx, cy, sy, cz, sz = math.cos(x), math.sin(x), math.cos(y), math.sin(y), math.cos(z), math.sin(z)
    return [[cz*cy, cz*sy*sx-sz*cx, cz*sy*cx+sz*sx],
            [sz*cy, sz*sy*sx+cz*cx, sz*sy*cx-cz*sx],
            [-sy, cy*sx, cy*cx]]


class CameraMathTests(unittest.TestCase):
    def test_roll_preserves_optical_axis_at_all_elevations(self):
        for elev in [-90, -75, -30, 0, 30, 75, 90]:
            for yaw in [-170, -40, 0, 120]:
                el, az = math.radians(elev), math.radians(yaw)
                direction = [math.cos(el)*math.cos(az), math.cos(el)*math.sin(az), math.sin(el)]
                for roll in [0, 45, 90, 135, 180, 360, -270]:
                    m = matrix_xyz(cammoves.look_rot([0, 0, 0], direction, math.radians(roll)))
                    fwd = [-row[2] for row in m]
                    self.assertLess(math.dist(fwd, direction), 1e-9, (elev, yaw, roll, fwd))

    def test_roll_rotates_sensor_right_vector(self):
        pos, aim = [2, -4, 5], [0, 1, .5]
        a = matrix_xyz(cammoves.look_rot(pos, aim, 0))
        b = matrix_xyz(cammoves.look_rot(pos, aim, math.pi/2))
        self.assertLess(math.dist([row[0] for row in b], [row[1] for row in a]), 1e-9)

    def test_zero_roll_legacy_orientation(self):
        p, a = [2, 4, 7], [1, -1, 0]
        dx, dy, dz = [a[i]-p[i] for i in range(3)]
        expected = [math.atan2(dz, math.hypot(dx, dy))+math.pi/2, 0, math.atan2(dy, dx)-math.pi/2]
        self.assertEqual(cammoves.look_rot(p, a), expected)

    def test_dolly_zoom_preserves_projected_target_scale(self):
        scene = SimpleNamespace(sets={'actors': {}}, point=lambda q, ref, t: list(ref))
        for amount in [.2, .7, .95]:
            dp = dict(subject=[0, 0, 1], lens_mm=100, framing='MCU', placement='front', height='eye', moves=[dict(type='dolly_zoom', amount=amount)])
            res = [cammoves.solve_frame(scene, 'Q', dp, k/24, k/95, {}) for k in range(96)]
            for smooth in [0, 4, 14]:
                import copy
                solved = cammoves.smooth_path(copy.deepcopy(res), smooth)
                scale = [c['lens']/math.dist(c['pos'], c['aim']) for c in solved]
                self.assertLess(max(scale)/min(scale)-1, 1e-9, (amount, smooth))


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.dp=dict(subject=[0,0,1],placement='fixed',pos=[0,-10,2],lens_mm=200,
                     camera_contract=dict(version=1,reason='preserve distant observational relationship',adjustment=dict(allowed_fields={'smooth':[0,8]}),limits={}))

    def test_fixed_pose_cannot_be_relocated(self):
        candidate=copy.deepcopy(self.dp);candidate['pos']=[68,-12,4]
        self.assertEqual(contract.adjustment_violations(self.dp,candidate),['pos'])

    def test_soft_field_bound_and_hard_lens(self):
        self.assertFalse(contract.adjustment_violations(self.dp,dict(self.dp,smooth=8)))
        self.assertEqual(contract.adjustment_violations(self.dp,dict(self.dp,smooth=9)),['smooth'])
        self.assertEqual(contract.adjustment_violations(self.dp,dict(self.dp,lens_mm=100)),['lens_mm'])

    def test_contract_defaults_disable_automatic_camera_changes(self):
        for flag in contract.FLAGS:self.assertFalse(contract.allowed(self.dp,flag))
        for flag in contract.FLAGS:self.assertTrue(contract.allowed({},flag))

    def test_rejected_proposal_has_no_input_or_hidden_side_effect(self):
        source=copy.deepcopy(self.dp);restored=[]
        def legacy(d):
            d['camera_contract']['reason']='mutation';d['pos'][0]=68
            return d,['orbit fixed camera']
        result,changes,denied=contract.propose(self.dp,legacy,{'wall'},restored.append)
        self.assertIsNone(result);self.assertFalse(changes);self.assertIn('pos',denied['fields'])
        self.assertEqual(self.dp,source);self.assertEqual(restored,[{'wall'}])

    def test_bounds_detect_excessive_speed(self):
        self.dp['camera_contract']['limits']={'speed_max_mps':2,'path_length_max_m':1}
        frames=[dict(pos=[k,0,0],aim=[k,1,0],rot=cammoves.look_rot([k,0,0],[k,1,0]),lens=50) for k in range(4)]
        r=contract.evaluate(self.dp,frames)
        self.assertEqual(r['metrics']['speed_peak_mps'],24)
        self.assertEqual(len(r['errors']),2)

    def test_stage_anchor_projection_catches_missing_information(self):
        self.dp['camera_contract']['stages']=[dict(u=[0,1],description='key must remain in shot',required_visible=['key'])]
        f=dict(pos=[0,0,0],aim=[0,1,0],rot=cammoves.look_rot([0,0,0],[0,1,0]),lens=50)
        sc=SimpleNamespace(point=lambda q,r,t:[100,1,0])
        r=contract.evaluate(self.dp,[f,f],scene=sc,qid='Q')
        self.assertTrue(r['errors']);self.assertEqual(r['stages'][0]['inside_fraction'],0)

    def test_qa_stage_does_not_modify_camera(self):
        self.dp['camera_contract']['stages']=[dict(u=[0,.2],description='whip begins on A',qa_subject='A.head',required_visible=[])]
        self.assertEqual(contract.stage_at(self.dp,.1)['qa_subject'],'A.head')
        self.assertFalse(contract.stage_at(self.dp,.5))

    def test_bad_contract_rejected(self):
        for bad in [dict(version=2),dict(version=1,reason='x',adjustment={'allowed_fields':{'pos':[0,1]}}),dict(version=1,reason='x',limits=[]),dict(version=1,reason='x',limits={'speed_max_mps':float('nan')})]:
            self.assertTrue(contract.validate(dict(self.dp,camera_contract=bad)))

    def test_contract_suppresses_undeclared_drift_not_explicit_move(self):
        sc=SimpleNamespace(sets={'actors':{}},point=lambda q,r,t:r)
        d=dict(self.dp,framing='ELS',moves=[])
        a=cammoves.solve_frame(sc,'Q',d,0,0,{})['pos'];b=cammoves.solve_frame(sc,'Q',d,1,1,{})['pos']
        self.assertEqual(a,b)
        d.update(placement='front',height='eye',moves=[dict(type='truck',dist=1)])
        self.assertAlmostEqual(math.dist(cammoves.solve_frame(sc,'Q',d,0,0,{})['pos'],cammoves.solve_frame(sc,'Q',d,1,1,{})['pos']),1)


class ResourceTests(unittest.TestCase):
    def test_query_returns_relevant_packet_and_no_false_match(self):
        r=library.search('俯仰 滚转',kind='camera_tool')
        self.assertEqual(r[0]['id'],'tool.optical_roll')
        self.assertFalse(library.search('不存在的词abcdefgh'))
        self.assertFalse(library.search('虚化',kind='camera_tool'))

    def test_capability_is_honest_about_unimplemented_focus(self):
        r=library.search('虚化',kind='capability')
        self.assertEqual(r[0]['status'],'unsupported')

    def test_verified_tool_dependencies_current(self):
        for e in library.entries():
            if e['kind']=='camera_tool':self.assertEqual(library.status(e),'verified')

    def test_changed_tool_marks_evidence_stale(self):
        e=copy.deepcopy(next(e for e in library.entries() if e['kind']=='camera_tool'))
        e['verification']['dependencies']['tools/cammoves.py']='bad'
        self.assertEqual(library.status(e),'stale')

    def test_facts_do_not_infer_missing_character_data(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t);(p/'sets.json').write_text('{"actors":{}}')
            r=library.facts(p)
            self.assertEqual(r['sources']['sets.json']['data'],{'actors':{}})
            self.assertNotIn('asset_director_handoff.json',r['sources'])

    def test_selection_allows_original_design_and_detects_stale_inputs(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t);(p/'dp.json').write_text('{"shots":[{"id":"S"}]}')
            data=dict(version=1,source_fingerprint=library.source_fingerprint(p),shots=[dict(id='S',story_goal='read a reaction',decision='no_resource_needed',reason='authored for this scene',resources=[])])
            (p/'resource_selection.json').write_text(json.dumps(data))
            self.assertEqual(library.validate_selection(p)[1],0)
            (p/'dp.json').write_text('{"shots":[{"id":"S","lens_mm":35}]}')
            self.assertEqual(library.validate_selection(p)[1],1)

    def test_selection_requires_actual_current_resource(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t);(p/'dp.json').write_text('{"shots":[{"id":"S"}]}')
            e=next(e for e in library.entries() if e['id']=='tool.optical_roll')
            row=dict(id='S',story_goal='preserve aim while rolling',decision='use',reason='observed failure',adaptation='scene-specific roll',resources=[dict(id=e['id'],sha256=library.entry_digest(e))])
            data=dict(version=1,source_fingerprint=library.source_fingerprint(p),shots=[row]);(p/'resource_selection.json').write_text(json.dumps(data))
            self.assertEqual(library.validate_selection(p)[1],0)
            row['resources'][0]['sha256']='old';(p/'resource_selection.json').write_text(json.dumps(data))
            self.assertEqual(library.validate_selection(p)[1],1)


if __name__ == '__main__':
    unittest.main()
