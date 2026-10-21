"""Source/scale/opening/path audit. Rendering still required for visual acceptance."""
from pathlib import Path
import argparse,json,math
import collide

def _review(project):
 p=Path(project).resolve();errors=[];warnings=[];rows=[]
 try:S=json.loads((p/'sets.json').read_text(encoding='utf-8-sig'));C=json.loads((p/'set_contract.json').read_text(encoding='utf-8-sig'))
 except (OSError,ValueError) as e:return dict(errors=[str(e)],warnings=[],locations=[],formal_pass=False),1
 locations=C.get('locations',[]);ids=[x.get('id') for x in locations]
 if len(set(ids))!=len(ids) or set(ids)!=set(S.get('locations',{})):errors.append('set contract must cover each location exactly once')
 for loc in locations:
  lid=loc['id'];basis=loc.get('scale_basis',{});src=(p/str(basis.get('source',''))).resolve()
  if not basis.get('statement') or not src.is_relative_to(p) or not src.is_file():errors.append(f'{lid}: missing traceable scale basis')
  actual=S.get('locations',{}).get(lid,{});prims={x['name']:x for x in actual.get('prims',[])}
  for name in loc.get('anchors',[]):
   if name not in prims:errors.append(f'{lid}: missing anchor {name}')
  for opening in loc.get('openings',[]):
   w,h=opening.get('width_m',0),opening.get('height_m',0)
   if w<=0 or h<=0 or not opening.get('evidence'):errors.append(f'{lid}: invalid/unexplained opening dimensions');continue
   for actor in opening.get('actors',[]):
    H=S.get('actors',{}).get(actor,{}).get('height')
    if not H or H>=h or .44*H/1.75>=w:errors.append(f'{lid}: actor {actor} does not fit opening')
   # Audit axis-aligned wall AABBs across the central clear opening prism.
   c=opening.get('center');axis=opening.get('wall_axis');horizontal=0 if axis=='x' else 1
   if not isinstance(c,list) or len(c)!=3:errors.append(f'{lid}: opening center required');continue
   for name,o in prims.items():
    if 'wall' not in name.lower() or o.get('rot',[0,0,0])!=[0,0,0]:continue
    pc=o.get('center');sz=o.get('size')
    if not pc or not sz:continue
    depth=1-horizontal
    if abs(pc[depth]-c[depth])<sz[depth]/2+.03 and abs(pc[horizontal]-c[horizontal])<sz[horizontal]/2+w/2-.01 and pc[2]+sz[2]/2>c[2]-h/2+.01 and pc[2]-sz[2]/2<c[2]+h/2-.01:errors.append(f'{lid}: wall {name} blocks declared opening')
  obs=collide.solid_prims(S,lid)
  for route in loc.get('routes',[]):
   actor=route.get('actor');H=S.get('actors',{}).get(actor,{}).get('height',1.75);path=route.get('path',[])
   if len(path)<2:errors.append(f'{lid}: route needs points');continue
   for a,b in zip(path,path[1:]):
    hit=collide.seg_clear(obs,a,b,.22*H/1.75,z1=H)
    if hit:errors.append(f'{lid}: route for {actor} intersects static set: {hit}')
  rows.append(dict(id=lid,anchors=len(loc.get('anchors',[])),openings=len(loc.get('openings',[])),routes=len(loc.get('routes',[]))))
 import review_scale
 if review_scale.enabled(p):
  scale,code=review_scale.review(p);errors.extend('physical scale: '+e for e in scale['errors'])
 return dict(scope='declared_scale_and_basic_static_geometry',errors=errors,warnings=warnings,locations=rows,formal_pass=False,limitations=['AABB opening audit only; arbitrary rotated walls require native sweep/render','declared source exists, visual measurement not machine-proven']),1 if errors else 0

def review(project):
 try:return _review(project)
 except (OSError,ValueError,TypeError,KeyError,AttributeError,IndexError) as e:
  return dict(scope='declared_scale_and_basic_static_geometry',errors=['invalid set contract/input: '+str(e)],warnings=[],locations=[],formal_pass=False),1

def main():
 a=argparse.ArgumentParser(description=__doc__);a.add_argument('project',type=Path);a.add_argument('--output',type=Path,required=True);x=a.parse_args();r,c=review(x.project);x.output.parent.mkdir(parents=True,exist_ok=True);x.output.write_text(json.dumps(r,ensure_ascii=False,indent=2),encoding='utf-8');print('SET',len(r['errors']),'errors');return c
if __name__=='__main__':raise SystemExit(main())
