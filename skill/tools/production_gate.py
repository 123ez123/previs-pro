"""Opt-in v2 agent gates. Legacy projects without agent_contract.json are not rewritten."""
import argparse,json
from pathlib import Path
import review_director,review_cinematography,review_set

def _review(project,stage='plan'):
 p=Path(project).resolve();errors=[];pending=[];gates={}
 try:C=json.loads((p/'agent_contract.json').read_text(encoding='utf-8-sig'));H=json.loads((p/'asset_director_handoff.json').read_text(encoding='utf-8-sig'))
 except (OSError,ValueError) as e:return dict(errors=[str(e)],pending=[],gates={},formal_pass=False),1
 if C.get('version')!=2 or C.get('default_motion')!='realistic':errors.append('agent v2 requires explicit realistic default')
 if set(C.get('gates',[]))!={'intake','director','cinematography','set','motion'} or C.get('visual_review_required') is not True:errors.append('agent v2 required gates/visual review may not be disabled')
 if not H.get('entities'):errors.append('intake has no entities')
 if H.get('status')!='ready':errors.append('intake is not ready')
 if any(x.get('blocking') for x in H.get('unknowns',[])):errors.append('blocking intake unknowns remain')
 manifest=p/'asset_manifest.json'
 if not manifest.is_file():errors.append('asset manifest missing')
 else:
  A=json.loads(manifest.read_text(encoding='utf-8-sig'));count=len(A.get('assets',[]))
  if H.get('inventory',{}).get('total_files')!=count:errors.append('intake file count does not match manifest')
 for entity in H.get('entities',[]):
  if any(k not in entity for k in ['quantity','silhouette','states','evidence']):errors.append('intake entity lacks quantity/silhouette/states/evidence')
  for ref in entity.get('references',[]):
   file=(p/str(ref.get('path',''))).resolve()
   if ref.get('selected') and (not ref.get('viewed') or not file.is_relative_to(p) or not file.is_file()):errors.append('selected reference missing or viewing not recorded')
 if not (p/'asset_director_handoff.md').is_file():errors.append('director intake readable summary missing')
 for name,fun in [('director',review_director.review),('cinematography',review_cinematography.review)]:
  r,c=fun(p,'measured' if stage=='measured' else 'plan');gates[name]=r
  errors.extend(f'{name}: {e}' for e in r.get('errors',[]));pending.extend(f'{name}: {e}' for e in r.get('pending',[]))
 r,c=review_set.review(p);gates['set']=r;errors.extend('set: '+e for e in r.get('errors',[]))
 if not (p/'motion_contract.json').is_file():errors.append('motion contract missing')
 if C.get('camera_contract_required'):
  if any('camera_contract' not in s for s in json.loads((p/'dp.json').read_text(encoding='utf-8-sig'))['shots']):errors.append('required per-shot camera contracts missing')
 if json.loads((p/'blocking.json').read_text(encoding='utf-8-sig')).get('physics_policy',{}).get('mode')!='realistic':errors.append('strict real-motion policy missing')
 code=1 if errors else 2 if pending else 0
 return dict(scope='agent_v2_contract_gates',stage=stage,errors=errors,pending=pending,gates=gates,status='needs_revision' if errors else 'visual_review_pending' if pending else 'contract_checks_complete',formal_pass=False),code

def review(project,stage='plan'):
 try:return _review(project,stage)
 except (OSError,ValueError,TypeError,KeyError,AttributeError,IndexError) as e:
  return dict(scope='agent_v2_contract_gates',stage=stage,errors=['invalid production contract/input: '+str(e)],pending=[],gates={},formal_pass=False),1

def main():
 a=argparse.ArgumentParser(description=__doc__);a.add_argument('project',type=Path);a.add_argument('--stage',choices=['plan','measured'],default='plan');a.add_argument('--output',type=Path,required=True);x=a.parse_args();r,c=review(x.project,x.stage);x.output.parent.mkdir(parents=True,exist_ok=True);x.output.write_text(json.dumps(r,ensure_ascii=False,indent=2),encoding='utf-8');print(r['status'],len(r['errors']),'errors',len(r['pending']),'pending');return c
if __name__=='__main__':raise SystemExit(main())
