"""Opt-in real-size source, category and actual mesh scale audit. Never auto-resizes assets."""
from pathlib import Path
import argparse,json,hashlib,math

ROOT=Path(__file__).resolve().parent.parent
def read(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def enabled(p):return (Path(p)/'scale_contract.json').is_file() or ((Path(p)/'agent_contract.json').is_file() and read(Path(p)/'agent_contract.json').get('physical_scale_required'))
def fingerprint(p):
 p=Path(p);paths=[p/n for n in ['sets.json','scale_contract.json','original_script.md','script.md','blocking.json','timing.json'] if (p/n).is_file()]+[ROOT/'references/REAL_SCALE_PROFILES.json',Path(__file__),ROOT/'tools/proxy_geometry.py',ROOT/'tools/previs_blender.py']
 if (p/'scale_contract.json').is_file():
  for item in read(p/'scale_contract.json').get('items',[]):
   source=(p/str(item.get('basis',{}).get('path',''))).resolve()
   if source.is_relative_to(p.resolve()) and source.is_file():paths.append(source)
 return {str(f.resolve()):sha(f) for f in paths}

def mesh_goals(S,C):
 goals={};unsupported=[]
 for item in C['items']:
  kind,name=item['ref'].split(':',1);cat={'prop':'props','actor':'actors','vehicle':'vehicles','door':'doors'}[kind];v=S[cat][name];spec=v.get('proxy_geometry')
  parts={name+'_'+c['id']:c['size'] for c in spec['components'] if c['shape']!='joint'} if spec else {name:v['size']} if kind=='prop' else {name+'_slab':[v['width'],v.get('thickness',.05),v['height']]} if kind=='door' else {}
  if not parts:unsupported.append(item['ref'])
  for obj,goal in parts.items():goals[(item['ref'],obj)]=goal
 return goals,unsupported
def review(project,stage='plan',geometry=None):
 p=Path(project).resolve();errors=[];rows=[]
 try:
  S=read(p/'sets.json');C=read(p/'scale_contract.json');profiles=read(ROOT/'references/REAL_SCALE_PROFILES.json')['profiles']
  if C.get('version')!=1 or C.get('units')!='metres':errors.append('scale contract requires version=1 and metres')
  expected={f'{k}:{n}' for k,cat in [('prop','props'),('actor','actors'),('vehicle','vehicles'),('door','doors')] for n in S.get(cat,{})}
  ids=[i.get('ref') for i in C.get('items',[])]
  if len(ids)!=len(set(ids)) or set(ids)!=expected:errors.append('scale contract must cover every actor/prop/carrier/door once')
  for item in C.get('items',[]):
   ref=item['ref'];kind,name=ref.split(':',1);cat={'prop':'props','actor':'actors','vehicle':'vehicles','door':'doors'}[kind];obj=S[cat][name]
   size=obj.get('size') if kind in ['prop','vehicle'] else [obj['height']] if kind=='actor' else [obj['width'],obj['height']]
   if any(type(v) not in [int,float] or not math.isfinite(v) or v<=0 for v in size):errors.append(ref+': invalid dimensions')
   goal=item.get('size_m')
   if not isinstance(goal,list) or len(goal)!=len(size) or any(abs(a-b)>1e-8 for a,b in zip(goal,size)):errors.append(ref+': expected dimensions disagree with sets')
   basis=item.get('basis',{});source=(p/str(basis.get('path',''))).resolve();quote=basis.get('quote')
   if not source.is_relative_to(p) or not source.is_file() or not quote or quote not in source.read_text(encoding='utf-8-sig'):errors.append(ref+': missing exact source statement')
   profile=item.get('profile')
   if profile in profiles:
    prof=profiles[profile]
    if len(size)!=3 or any(not lo<=v<=hi for v,lo,hi in zip(size,prof['min_m'],prof['max_m'])):errors.append(ref+': outside real-world category bounds '+profile)
   elif profile!='source_bound_design':errors.append(ref+': unknown real-size category; require a source-bound design')
   if item.get('exception'):
    ex=item['exception'];f=p/'original_script.md'
    if not f.is_file() or not ex.get('quote') or ex['quote'] not in f.read_text(encoding='utf-8-sig') or not ex.get('scope'):errors.append(ref+': exception needs original user-script quote and scope')
   rows.append(dict(ref=ref,dimensions_m=size,profile=profile,basis=basis))
  if stage=='measured':
   G=read(geometry)
   if G.get('source_sha256')!=fingerprint(p):errors.append('stale physical scale geometry evidence')
   if not G.get('frames') or G.get('errors'):errors.append('missing or failed actual mesh scale evidence')
   if set(G.get('covered_refs',[]))!=expected:errors.append('actual scale audit missing entities')
   goals,unsupported=mesh_goals(S,C)
   if unsupported:errors.append('unsupported measured size proxies: '+str(unsupported))
   frames=G.get('frames',[]);measurements=G.get('measurements',[])
   tm=read(p/'timing.json');selected=G.get('selected_shots',[]);known={s['id'] for s in tm['shots']}
   if not selected or len(selected)!=len(set(selected)) or not set(selected)<=known:errors.append('invalid measured scale shot scope')
   expected_frames=sorted({f for s in tm['shots'] if s['id'] in selected for f in [s['gstart'],(s['gstart']+s['gend'])//2,s['gend']]})
   if frames!=expected_frames:errors.append('missing first/middle/last scale frames')
   if any(type(f)!=int or f<1 for f in frames) or len(frames)!=len(set(frames)):errors.append('invalid scale sample frames')
   required={(f,ref,obj) for f in frames for ref,obj in goals};seen=set()
   for m in measurements:
    key=(m['frame'],m['ref'],m['object']);seen.add(key);goal=goals[(m['ref'],m['object'])];actual=m['actual_m']
    if len(actual)!=3 or any(type(v) not in [int,float] or not math.isfinite(v) or v<=0 for v in actual):errors.append('invalid measured dimensions');continue
    rel=max(abs(a-b)/b for a,b in zip(actual,goal))
    if m.get('expected_m')!=goal or rel>.04 or abs(m.get('max_relative_error',-1)-rel)>1e-8:errors.append('actual scale raw dimensions failed: '+m['object'])
   if seen!=required or len(measurements)!=len(required):errors.append('incomplete/duplicate raw scale measurements')
  result=dict(scope='declared_real_size_and_mesh_scale',stage=stage,errors=errors,items=rows,formal_pass=False,limitations=['category bounds are versioned engineering checks, not universal standards','source text existence is checked; biological/anatomical realism and contact forces are not certified'])
  return result,1 if errors else 0
 except (OSError,ValueError,TypeError,KeyError) as exc:return dict(errors=[str(exc)],formal_pass=False),1

def measure_blender(project,timing,selected):
 import bpy
 p=Path(project);S=read(p/'sets.json');C=read(p/'scale_contract.json');errors=[];checks=[];s=bpy.context.scene
 # Use each rendered shot's first/mid/last. Local-axis dimensions are invariant to camera or rigid rotation.
 frames=sorted({f for sh in timing['shots'] if sh['id'] in selected for f in [sh['gstart'],(sh['gstart']+sh['gend'])//2,sh['gend']]})
 for f in frames:
  s.frame_set(f);bpy.context.view_layer.update()
  for item in C['items']:
   kind,name=item['ref'].split(':',1);cat={'prop':'props','actor':'actors','vehicle':'vehicles','door':'doors'}[kind];v=S[cat][name];spec=v.get('proxy_geometry')
   all_goals,unsupported=mesh_goals(S,C)
   if unsupported and not errors:errors.extend(dict(code='UNSUPPORTED_PROXY',ref=r) for r in unsupported)
   expected={obj:goal for (ref,obj),goal in all_goals.items() if ref==item['ref']}
   for obj,goal in expected.items():
    o=bpy.data.objects.get(obj)
    if o is None:errors.append(dict(frame=f,object=obj,code='MISSING_MESH'));continue
    vertices=[v.co for v in o.data.vertices];local=[max(v[i] for v in vertices)-min(v[i] for v in vertices) for i in range(3)];actual=[local[i]*o.matrix_world.to_3x3().col[i].length for i in range(3)]
    # UV sphere rings have a small polygonal extent error; never enlarge to compensate for visibility.
    rel=max(abs(a-b)/b for a,b in zip(actual,goal));ok=rel<=.04
    if not ok:errors.append(dict(frame=f,object=obj,code='ACTUAL_DIMENSIONS',actual_m=actual,expected_m=goal))
    checks.append(dict(frame=f,ref=item['ref'],object=obj,actual_m=actual,expected_m=goal,max_relative_error=rel))
 return dict(source_sha256=fingerprint(p),selected_shots=sorted(selected),frames=frames,covered_refs=[x['ref'] for x in C['items']],errors=errors,measurements=checks,limitations=['first/middle/last actual meshes, not every-frame biological validation'])

def main():
 a=argparse.ArgumentParser();a.add_argument('project');a.add_argument('--stage',choices=['plan','measured'],default='plan');a.add_argument('--geometry');a.add_argument('--output',required=True);x=a.parse_args();r,c=review(x.project,x.stage,x.geometry);Path(x.output).write_text(json.dumps(r,ensure_ascii=False,indent=2),encoding='utf-8');print('SCALE',len(r['errors']),'errors');return c
if __name__=='__main__':raise SystemExit(main())
