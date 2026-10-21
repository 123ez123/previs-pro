"""Read-only pre-render camera contract and trajectory validation; no Blender required."""
import argparse
import json
from pathlib import Path
import cammoves
import camera_contract as contract
import motion


def review(project, require=False):
    p = Path(project); errors = []; warnings = []; results = []
    try:
        read = lambda n: json.loads((p/n).read_text(encoding='utf-8-sig'))
        dp, sets, blocking, timing = [read(n) for n in ['dp.json','sets.json','blocking.json','timing.json']]
        sc = motion.Scene(sets, blocking, {s['id']:(s['seq'],s['start']) for s in timing['shots']})
        byid = {s['id']:s for s in timing['shots']}
        for d in dp['shots']:
            sid = d['id']; e = contract.validate(d)
            if require and 'camera_contract' not in d: e.append('required camera contract missing')
            if e: errors.extend(sid+': '+v for v in e); continue
            if 'camera_contract' not in d: continue
            s = byid[sid]; d = dict(d, _t0=s['start'], _dur=s['dur']); cache = {}
            d['_subject_moves'] = __import__('math').dist(sc.point(s['seq'],d['subject'],s['start']),sc.point(s['seq'],d['subject'],s['start']+s['dur'])) > .6
            raw = [cammoves.solve_frame(sc,s['seq'],d,s['start']+k/24,k/max(1,s['frames']-1),cache) for k in range(s['frames'])]
            follows = any(m['type']=='follow' for m in d.get('moves',[]))
            res = cammoves.smooth_path(raw,d.get('smooth',4),relative=follows)
            r = contract.evaluate(d,res,24,sc,s['seq'],s['start']); r['id']=sid; results.append(r)
            errors.extend(sid+': '+v for v in r['errors'])
            if any(m['type'] in ['crane_up','crane_down'] for m in d.get('moves',[])) and min(x['pos'][2] for x in raw) <= .120001:
                warnings.append(sid+': crane reaches ground clamp; supply feasible absolute height range/path')
        return dict(scope='pre_render_camera_contract', errors=errors, warnings=warnings, shots=results, formal_pass=False), int(bool(errors))
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError) as e:
        return dict(errors=['invalid camera inputs: '+str(e)], warnings=warnings, shots=results, formal_pass=False),1


def main():
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('project',type=Path);a.add_argument('--require',action='store_true');a.add_argument('--output',type=Path,required=True);x=a.parse_args()
    r,c=review(x.project,x.require);x.output.parent.mkdir(parents=True,exist_ok=True);x.output.write_text(json.dumps(r,ensure_ascii=False,indent=2),encoding='utf-8');print(len(r['errors']),'camera errors');return c

if __name__=='__main__': raise SystemExit(main())
