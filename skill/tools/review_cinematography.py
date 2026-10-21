"""Read-only cinematography contract audit. No shot/move quotas or automatic aesthetics score.
0=plan/review record complete, 1=design/reference/unsupported claim error, 2=visual review pending.
"""
import argparse,collections,hashlib,json,math
import camera_contract
from pathlib import Path
MOVES={'push_in','pull_out','pan','tilt','truck','follow','static','lock_off','whip','orbit','crane_up','crane_down','dolly_zoom','roll','handheld'}
PLACEMENTS={'front','profile_L','profile_R','back','three_quarter_L','three_quarter_R','ots','pov','vehicle_mount','fixed'}
EXEC={'native','spatial_only','extension_required','handoff_only'}
ADVANCED={'rack_focus','shallow_dof','optical_zoom','mirror_reflection','water_reflection','移焦','浅景深','光学变焦','镜面反射','水面倒影'}
def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def text(v):return isinstance(v,str) and bool(v.strip())
def ref_exists(ref,sets):
 if not text(ref):return False
 if ref.startswith('actor:'):ref=ref[6:]
 if ref.split('.')[0] in sets.get('actors',{}):return True
 for prefix,category in [('prop:','props'),('door:','doors'),('veh:','vehicles'),('location:','locations')]:
  if ref.startswith(prefix):return ref[len(prefix):].split('.')[0] in sets.get(category,{})
 if ref.startswith('set:') and '/' in ref:
  loc,name=ref[4:].split('/',1);return any(p.get('name')==name for p in sets.get('locations',{}).get(loc,{}).get('prims',[]))
 return False

def review(project,stage='plan'):
 p=Path(project).resolve();errors=[];warnings=[];pending=[]
 try:
  dp=read(p/'dp.json');d=read(p/'director.json');sets=read(p/'sets.json');shots=dp['shots'];ds=d['shots'];assert isinstance(shots,list) and shots and all(isinstance(s,dict) for s in shots)
 except (OSError,ValueError,KeyError,TypeError,AssertionError) as e:return dict(errors=['invalid inputs: '+str(e)],warnings=[],pending=[],formal_pass=False),1
 ids=[s.get('id') for s in shots];dids=[s.get('id') for s in ds];byid={s['id']:s for s in ds}
 if ids!=dids or len(set(ids))!=len(ids):errors.append('dp must cover ordered director shots exactly once')
 for s in shots:
  sid=s.get('id');c=s.get('cinematography',{})
  errors.extend(f'{sid}: {e}' for e in camera_contract.validate(s))
  if not isinstance(c,dict):errors.append(f'{sid}: invalid cinematography');continue
  if any(not isinstance(c.get(k,{}),dict) for k in ['story','composition','choreography','optics']):errors.append(f'{sid}: design sections must be objects');continue
  required={'story':['beat','viewer_position','emotion_before','emotion_after','information_before','information_after','reason'],'composition':['screen_strategy','separation','negative_space','action_margin'],'choreography':['camera_start','camera_end','actor_change','trigger','hold_or_cut','visible_change'],'optics':['lens_reason','focus_mode','execution']}
  for key,fields in required.items():
   ob=c.get(key,{})
   if not isinstance(ob,dict):errors.append(f'{sid}: invalid {key}');continue
   for f in fields:
    if not text(ob.get(f)):errors.append(f'{sid}: missing {key}.{f}')
  if c.get('story',{}).get('beat')!=byid.get(sid,{}).get('beat'):errors.append(f'{sid}: director beat mismatch')
  if not text(c.get('final_instruction')):errors.append(f'{sid}: missing final_instruction')
  if s.get('framing')!=byid.get(sid,{}).get('shot_size') and not text(c.get('director_variation_reason')):errors.append(f'{sid}: framing changed without director variation reason')
  if s.get('placement') not in PLACEMENTS:errors.append(f'{sid}: unsupported placement')
  if not isinstance(s.get('lens_mm'),(int,float)) or isinstance(s.get('lens_mm'),bool) or not math.isfinite(s['lens_mm']) or s['lens_mm']<=0:errors.append(f'{sid}: invalid lens_mm')
  comp=c.get('composition',{})
  for layer in ['foreground','midground','background']:
   items=comp.get(layer)
   if not isinstance(items,list):errors.append(f'{sid}: {layer} must be list');continue
   if not items and not text(comp.get('empty_layer_reason',{}).get(layer)):errors.append(f'{sid}: explain empty {layer}; layers are optional')
   for item in items:
    if not isinstance(item,dict) or not ref_exists(item.get('ref'),sets) or not text(item.get('role')):errors.append(f'{sid}: invalid/unresolved {layer} reference or role')
  optics=c.get('optics',{});execution=optics.get('execution')
  if execution not in EXEC:errors.append(f'{sid}: invalid optics execution')
  if optics.get('focus_mode') in ['shallow','rack_focus'] and execution=='native':errors.append(f'{sid}: focus/DOF not connected to current native builder')
  if optics.get('focus_mode')=='rack_focus' and any(not text(optics.get(k)) for k in ['focus_from','focus_to','focus_trigger','final_instruction']):errors.append(f'{sid}: rack focus needs targets, trigger and final instruction')
  if s.get('placement')=='pov' and s.get('pov_of') not in sets.get('actors',{}):errors.append(f'{sid}: missing POV owner')
  if s.get('placement')=='ots' and s.get('over') not in sets.get('actors',{}):errors.append(f'{sid}: missing foreground shoulder actor')
  moves=s.get('moves',[])
  if not isinstance(moves,list):errors.append(f'{sid}: moves must be list');moves=[]
  for m in moves:
   if not isinstance(m,dict) or m.get('type') not in MOVES:errors.append(f'{sid}: unsupported native move');continue
   typ=m['type']
   if s.get('placement')=='fixed' and typ in ['push_in','pull_out','orbit','truck','crane_up','crane_down','dolly_zoom','follow']:errors.append(f'{sid}: fixed placement ignores {typ} displacement; use a supported moving placement or a motivated fixed shot')
   aliases={'orbit':{'angle':'deg','amount':'deg'},'roll':{'angle':'deg','amount':'deg'},'truck':{'amount':'dist','distance':'dist'},'crane_up':{'amount':'dz','height':'dz'},'crane_down':{'amount':'dz','height':'dz'}}
   for bad,good in aliases.get(typ,{}).items():
    if bad in m:errors.append(f'{sid}: {typ}.{bad} is ignored; use {good}')
   span=m.get('range',[0,1])
   if not isinstance(span,list) or len(span)!=2 or not all(isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x) for x in span) or not 0<=span[0]<span[1]<=1:errors.append(f'{sid}: invalid move range')
   if span!=[0,1] and typ!='whip' and not text(m.get('hold_reason')):errors.append(f'{sid}: partial movement needs actual hold reason')
   if typ=='whip' and not ref_exists(m.get('from'),sets):errors.append(f'{sid}: whip needs real from target')
   if typ=='dolly_zoom':warnings.append(f'{sid}: verify subject scale and perspective in actual frames')
  if not moves or all(m.get('type') in ['static','lock_off'] for m in moves if isinstance(m,dict)):
   if not text(s.get('static_reason')):errors.append(f'{sid}: deliberate fixed shot needs static_reason to suppress default drift')
  techniques=c.get('techniques',[])
  if not isinstance(techniques,list):errors.append(f'{sid}: techniques must be optional list');techniques=[]
  for te in techniques:
   if not isinstance(te,dict):errors.append(f'{sid}: invalid technique');continue
   if any(not text(te.get(k)) for k in ['name','story_reason','final_instruction']) or te.get('execution') not in EXEC:errors.append(f'{sid}: incomplete technique')
   if te.get('name') in ADVANCED and te.get('execution')=='native':errors.append(f'{sid}: unsupported technique claimed native')
   for ref in te.get('anchor_refs',[]):
    if not ref_exists(ref,sets):errors.append(f'{sid}: unknown technique anchor {ref}')
  if s.get('placement')=='front' and s.get('height')=='eye' and s.get('framing') in ['MS','MCU'] and abs((s.get('screen_x') if isinstance(s.get('screen_x'),(int,float)) else .5)-.5)<.02:warnings.append(f'{sid}: centred frontal portrait; review intended relationship, not an error')
 signatures=[(s.get('framing'),s.get('lens_mm'),s.get('placement'),str(s.get('height')),tuple(m.get('type') for m in (s.get('moves') or []) if isinstance(m,dict))) for s in shots]
 for i in range(2,len(signatures)):
  if signatures[i]==signatures[i-1]==signatures[i-2]:warnings.append(f'{ids[i]}: repeated coverage; assess story change before preserving or revising')
 design=p/'cinematography_design.md'
 if not design.is_file() or not design.read_text(encoding='utf-8-sig').strip():errors.append('missing cinematography_design.md')
 if stage=='measured':
  try:
   r=read(p/'cinematography_review.json')
   if r.get('status')!='reviewed':pending.append('photography review pending')
   for n in ['director','dp','sets']+[n for n in ['blocking','timing'] if (p/(n+'.json')).is_file()]:
    if r.get('source_sha256',{}).get(n)!=digest(p/(n+'.json')):pending.append(f'stale review source {n}')
   rr=r.get('shot_reviews',[]);rids=[x.get('shot') for x in rr]
   if len(set(rids))!=len(rids) or set(rids)!=set(ids):pending.append('review must cover every shot once')
   for row in rr:
    if any(not text(row.get(k)) for k in ['motion_observation','composition_observation','information_observation','reason']) or row.get('decision')!='keep' or row.get('issues')!=[]:pending.append(f'{row.get("shot")}: incomplete/unresolved review')
    states=row.get('states',[])
    if len(states)<3 or any(not text(st.get('observation')) for st in states):pending.append('record start/middle/end and relevant extremes')
    evidence=row.get('evidence',[])
    if not evidence:pending.append('no continuous visual evidence')
    for e in evidence:
     f=(p/str(e.get('path',''))).resolve();span=e.get('frame_range')
     if not f.is_relative_to(p) or not f.is_file() or f.suffix.lower() not in ['.mp4','.mov','.mkv','.webm','.avi','.blend']:pending.append('missing/invalid continuous artifact')
     elif e.get('sha256')!=digest(f):pending.append('visual artifact hash mismatch')
     if not isinstance(span,list) or len(span)!=2 or not all(type(x) is int for x in span) or not 0<span[0]<=span[1]:pending.append('invalid reviewed range')
     if e.get('viewed') is not True or not text(e.get('observation')):pending.append('viewing not recorded')
  except (OSError,ValueError,KeyError,TypeError,AttributeError) as e:pending.append('missing/invalid photography review: '+str(e))
 code=1 if errors else 2 if pending else 0
 return dict(scope='cinematography_design_and_review_record_only',stage=stage,status='needs_design_revision' if errors else 'visual_review_pending' if pending else 'plan_structure_ready' if stage=='plan' else 'photography_review_recorded',errors=errors,warnings=warnings,pending=pending,counts=dict(shots=len(shots),move_types=dict(collections.Counter(m.get('type') for s in shots for m in (s.get('moves') or []) if isinstance(m,dict)))),formal_pass=False,aesthetic_quality_scored=False,actual_viewing_machine_verified=False),code

def main():
 a=argparse.ArgumentParser(description=__doc__);a.add_argument('project',type=Path);a.add_argument('--stage',choices=['plan','measured'],default='plan');a.add_argument('--output',type=Path,required=True);args=a.parse_args();r,c=review(args.project,args.stage);args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(r,ensure_ascii=False,indent=2),encoding='utf-8');print(r['status'],'errors',len(r['errors']),'warnings',len(r['warnings']),'pending',len(r['pending']));return c
if __name__=='__main__':raise SystemExit(main())
