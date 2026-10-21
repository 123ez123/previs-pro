"""Audit real-motion evidence and compiled trajectories; never edits scene/timing."""
import argparse,hashlib,json,math
from pathlib import Path
import motion,timing,physics
KINETIC={'move','drive','throw','drop','fall','jump','door','get_up','lie_down','board','alight','path3d'}
def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))
def _review(project):
 p=Path(project).resolve();errors=[];warnings=[];rows=[]
 try:S,B,D,C=[read(p/n) for n in ['sets.json','blocking.json','director.json','motion_contract.json']]
 except (OSError,ValueError) as e:return dict(errors=[str(e)],warnings=[],cases=[],formal_pass=False),1
 if C.get('default_mode')!='realistic' or B.get('physics_policy',{}).get('mode')!='realistic':errors.append('new motion contract requires realistic default and strict blocking policy')
 cases=C.get('cases',[]);byid={x.get('event_id'):x for x in cases};sources=C.get('sources',{});found={}
 for q in B['sequences']:
  for tr in q['tracks']:
   ent=next((tr[k] for k in ['actor','vehicle','prop','door'] if k in tr),None)
   previous=-math.inf
   for ev in tr['events']:
    if isinstance(ev.get('t',0),(int,float)):
     if ev.get('t',0)<previous:errors.append(f'{q["id"]}/{ent}: unsorted numeric events')
     previous=ev.get('t',0)
    if ev['op'] not in KINETIC and not (ev['op']=='place' and ev.get('event_id')):continue
    eid=ev.get('event_id')
    if not eid or eid in found:errors.append(f'{q["id"]}/{ent}: missing/duplicate event_id');continue
    found[eid]=(q,ent,ev)
    case=byid.get(eid)
    if not case:errors.append(f'{eid}: no motion evidence');continue
    src=sources.get(case.get('source'),{})
    if not src or not src.get('statement') or not case.get('context'):errors.append(f'{eid}: missing source/condition statement')
    path=(p/str(src.get('path',''))).resolve() if src.get('path') else None
    if path and (not path.is_relative_to(p) or not path.is_file() or not src.get('quote') or src['quote'] not in path.read_text(encoding='utf-8-sig')):errors.append(f'{eid}: source quote does not match real file')
    if not path and not str(src.get('url','')).startswith('https://'):errors.append(f'{eid}: require traceable local statement or publication URL')
    if case.get('mode')=='explicit_exception':
     ex=case.get('exception',{}) or {}
     if src.get('type') not in ['user','script'] or not path or not all(ex.get(k) for k in ['rule','scope','duration_or_speed']):errors.append(f'{eid}: nonphysical exception needs exact user/script authority, scope and timing')
     else:rows.append(dict(event_id=eid,status='explicit_exception_declared_not_engine_acceptance',rule=ex))
    elif case.get('mode')!='realistic':errors.append(f'{eid}: mode must be realistic or explicit_exception')
    if ev['op'] in ['move','drive','throw','drop'] and case.get('mode')=='realistic' and type(ev.get('speed')) not in [int,float]:errors.append(f'{eid}: explicit sourced speed required; do not rely on unverified verb defaults')
    if 'speed' in ev and (type(ev['speed']) not in [int,float] or not math.isfinite(ev['speed']) or ev['speed']<=0):errors.append(f'{eid}: speed must be positive')
    allowed=case.get('allowed_range')
    if allowed is not None and (not isinstance(allowed,list) or len(allowed)!=2 or not all(isinstance(x,(int,float)) and math.isfinite(x) for x in allowed) or allowed[0]>allowed[1] or ('speed' in ev and not allowed[0]<=ev['speed']<=allowed[1])):errors.append(f'{eid}: selected speed outside documented range')
 if len(byid)!=len(cases) or set(byid)!=set(found):errors.append('motion cases must cover declared kinetic events exactly once')
 if errors:return dict(errors=errors,warnings=warnings,cases=rows,formal_pass=False),1
 try:
  T=timing.solve(str(p));SC=motion.Scene(S,B,{s['id']:(s['seq'],s['start']) for s in T['shots']});SC.life=False
 except Exception as e:return dict(errors=['compile rejected: '+str(e)],warnings=warnings,cases=rows,formal_pass=False),1
 # Referenced times must also be chronological: the engine compiles track order.
 for q in B['sequences']:
  for tr in q['tracks']:
   ent=next((tr[k] for k in ['actor','vehicle','prop','door'] if k in tr),None)
   events=[e for e in SC.events if e['seq']==q['id'] and e['ent']==ent]
   if any(b['t0']<a['t0']-1e-8 for a,b in zip(events,events[1:])):errors.append(f'{q["id"]}/{ent}: resolved events are not chronological')
 unsupported=sorted({ev['op'] for q in B['sequences'] for tr in q['tracks'] for ev in tr['events'] if ev['op'] not in KINETIC|{'place','mark','sfx'}})
 if unsupported:warnings.append('Not quantitatively certified (inspect duration/contact in actual frames): '+', '.join(unsupported))
 # Initial support is a real failure mode: a late fall does not justify hovering beforehand.
 supports={(x.get('seq'),x.get('entity')):x for x in C.get('initial_support',[])}
 for q in B['sequences']:
  for tr in q['tracks']:
   ent=tr.get('prop')
   if not ent or S.get('props',{}).get(ent,{}).get('vfx'):continue
   e=SC.seqs[q['id']][ent];att=e['attach'].at(0)
   if att is not None:continue
   initial=[x for x in SC.events if x['seq']==q['id'] and x['ent']==ent and abs(x['t0'])<1e-8]
   if any(x['op'] in ['fall','throw','drop'] for x in initial):continue
   if any(byid.get(ev.get('event_id'),{}).get('mode')=='explicit_exception' and ev['op']=='place' for ev in tr['events'] if ev.get('t',0)==0):continue
   st=supports.get((q['id'],ent),{});ref=st.get('ref','');loc=SC.loc.get(q['id']);parts=ref.split('/',1)
   prim=next((x for x in S.get('locations',{}).get(loc,{}).get('prims',[]) if len(parts)==2 and parts[0]=='set:'+str(loc) and x.get('name')==parts[1]),None)
   pos=SC.where(q['id'],SC.seqs[q['id']],ent,0);size=S.get('props',{}).get(ent,{}).get('size',[0,0,0])
   valid=False
   if prim and prim.get('type')=='box' and not any(prim.get('rot',[0,0,0])) and st.get('evidence'):
    c=prim['center'];sz=prim['size'];valid=abs(pos[2]-size[2]/2-(c[2]+sz[2]/2))<=.002 and all(abs(pos[i]-c[i])+size[i]/2<=sz[i]/2+.002 for i in [0,1])
   if not valid:errors.append(f'{q["id"]}/{ent}: initial prop has no verified support/release; declare a real attachment, t=0 free flight, valid surface or scoped explicit exception')
 for eid,(q,ent,ev) in found.items():
  case=byid[eid]
  if case['mode']=='explicit_exception':continue
  ee=[x for x in SC.events if x['seq']==q['id'] and x['ent']==ent and x['op']==ev['op'] and x['tref']==ev.get('t',0)]
  if len(ee)!=1:errors.append(f'{eid}: ambiguous compiled event');continue
  e=ee[0];t0,t1=e['t0'],e['t1'];ents=SC.seqs[q['id']]
  def pos(t):
   if ent in S.get('actors',{}):return SC.actor_state(q['id'],ent,t)['root']
   if ent in S.get('vehicles',{}):return SC.vehicle_state(q['id'],ent,t)[0]
   return SC.where(q['id'],ents,ent,t)
  row=dict(event_id=eid,op=ev['op'],window_s=[t0,t1],nominal_speed_mps=ev.get('speed'),source=case['source'],context=case['context'])
  if t1<=t0 and ev['op'] in KINETIC:errors.append(f'{eid}: no positive motion window')
  elif ev['op']=='path3d':
   path=__import__('spatial_paths').Path3D(ev);row.update(path.metrics)
   row['model']='explicit C1 kinematics; no air drag, lift, traction or contact forces'
  elif ev['op']=='move':
   n=max(100,math.ceil((t1-t0)*120));tt=[t0+(t1-t0)*i/n for i in range(n+1)];pp=[pos(t) for t in tt];v=max(math.dist(a[:2],b[:2])/((t1-t0)/n) for a,b in zip(pp,pp[1:]));row['measured_ground_peak_mps']=v
   if v>ev['speed']+.02:errors.append(f'{eid}: compiled ground speed exceeds chosen speed')
   row['short_path_note']='may not reach nominal speed when acceleration/deceleration consumes short distance'
  elif ev['op'] in ['throw','drop','fall']:
   flight_end=t1
   if ev['op']=='fall':
    sl=next(x for x in SC.speed_log if x['seq']==q['id'] and x['ent']==ent and x.get('kind')=='impact' and abs(x['t0']-t0)<1e-7);flight_end=sl['t1']
   row['ballistic_window_s']=[t0,flight_end]
   h=min(.001,(flight_end-t0)/20);mid=(t0+flight_end)/2;g=-(pos(mid+h)[2]-2*pos(mid)[2]+pos(mid-h)[2])/(h*h);row['measured_g_mps2']=g
   if abs(g-physics.G)>.002:errors.append(f'{eid}: acceleration inconsistent with documented gravity model')
   if ev['op'] in ['throw','drop']:
    sl=next(x for x in SC.speed_log if x['seq']==q['id'] and x['ent']==ent and abs(x['t0']-t0)<1e-7);row['solved_release_mps']=sl['expected']
    if abs(sl['expected']-ev['speed'])>1e-5:errors.append(f'{eid}: release speed was silently changed')
   else:row['theory_time_s']=physics.fall_time(pos(t0)[2]-ev.get('floor_z',0))
  else:warnings.append(f'{eid}: structure/source checked; full quantitative model for {ev["op"]} not covered by this audit')
  rows.append(row)
 report=dict(scope='source_and_compiled_kinematics',errors=errors,warnings=warnings,cases=rows,gravity_model_mps2=physics.G,limitations=['no air drag, contact-force or biomechanical calibration','publication content not automatically verified','explicit exception declaration does not override native QA'],source_sha256={n:hashlib.sha256((p/n).read_bytes()).hexdigest() for n in ['sets.json','blocking.json','director.json','motion_contract.json']},formal_pass=False)
 return report,1 if errors else 0

def review(project):
 try:return _review(project)
 except (OSError,ValueError,TypeError,KeyError,AttributeError,IndexError,ZeroDivisionError,StopIteration) as e:
  return dict(scope='source_and_compiled_kinematics',errors=['invalid motion contract/input: '+str(e)],warnings=[],cases=[],formal_pass=False),1

def main():
 a=argparse.ArgumentParser(description=__doc__);a.add_argument('project',type=Path);a.add_argument('--output',type=Path,required=True);args=a.parse_args();r,c=review(args.project);args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(r,ensure_ascii=False,indent=2),encoding='utf-8');print('MOTION',len(r['errors']),'errors',len(r['warnings']),'warnings');return c
if __name__=='__main__':raise SystemExit(main())
