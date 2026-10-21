"""Read-only director design/review audit. No aesthetic quotas, source edits or rendering.
0: structure/review record complete; 1: invalid or missing design; 2: measured visual review pending.
A complete review record does not prove actual viewing or formal video acceptance.
"""
import argparse, collections, hashlib, json, statistics
from pathlib import Path

def read(p): return json.loads(p.read_text(encoding='utf-8-sig'))
def digest(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def text(v): return isinstance(v,str) and bool(v.strip())

def review(project,stage='plan'):
 p=Path(project).resolve(); errors=[]; warnings=[]; pending=[]; metrics=[]; beat_metrics=[]
 try: d=read(p/'director.json')
 except (OSError,ValueError) as e:return dict(errors=[str(e)],warnings=[],pending=[],scene_metrics=[],formal_pass=False),1
 if not isinstance(d,dict):return dict(errors=['director must be an object'],warnings=[],pending=[],scene_metrics=[],formal_pass=False),1
 scenes=d.get('scenes',[]);shots=d.get('shots',[])
 if not isinstance(scenes,list) or not isinstance(shots,list) or not scenes or not shots or any(not isinstance(x,dict) for x in scenes+shots):return dict(errors=['scenes/shots must be nonempty lists'],warnings=[],pending=[],scene_metrics=[],formal_pass=False),1
 ids=[s.get('id') for s in shots];sceneids=[s.get('scene_id') for s in scenes]
 if len(ids)!=len(set(ids)) or not all(text(x) for x in ids):errors.append('duplicate/missing shot IDs')
 if len(sceneids)!=len(set(sceneids)) or not all(text(x) for x in sceneids):errors.append('duplicate/missing scene IDs')
 byid={s.get('id'):s for s in shots}
 for s in shots:
  sid=s.get('id');sc=s.get('scene')
  if sc not in sceneids:errors.append(f'{sid}: unknown/missing scene')
  for group,fields in [('scale_design',['reason','why_not_wider_or_tighter','relation_to_previous']),('edit_design',['entry_event','exit_event','duration_reason'])]:
   obj=s.get(group,{})
   if not isinstance(obj,dict):errors.append(f'{sid}: invalid {group}');continue
   for f in fields:
    if not text(obj.get(f)):errors.append(f'{sid}: missing {group}.{f}')
  visible=s.get('scale_design',{}).get('required_visible') if isinstance(s.get('scale_design',{}),dict) else None
  if not isinstance(visible,list) or not visible or not all(text(v) for v in visible):errors.append(f'{sid}: required_visible must list story-visible elements')
  if s.get('duration_feel') not in ['瞬间','短促','正常','延留','拖长到不适']:errors.append(f'{sid}: missing/invalid duration_feel')
 for sc in scenes:
  cid=sc.get('scene_id');design=sc.get('rhythm_design',{});actual=[s for s in shots if s.get('scene')==cid];covered=[]
  if not isinstance(design,dict):design={}
  if not text(design.get('strategy')):errors.append(f'{cid}: missing rhythm strategy')
  beats=design.get('beats',[])
  if not isinstance(beats,list) or not beats:errors.append(f'{cid}: missing rhythm beats');beats=[]
  seenbeats=set()
  for beat in beats:
   if not isinstance(beat,dict):errors.append(f'{cid}: invalid beat');continue
   bid=beat.get('beat')
   if not text(bid) or bid in seenbeats:errors.append(f'{cid}: duplicate/missing beat ID')
   seenbeats.add(bid)
   for f in ['dramatic_change','tempo','density','reason','scale_progression']:
    if not text(beat.get(f)):errors.append(f'{cid}/{bid}: missing {f}')
   refs=beat.get('shot_ids',[])
   if not isinstance(refs,list) or not refs:errors.append(f'{cid}/{bid}: empty shot_ids');continue
   for sid in refs:
    if sid not in byid or byid[sid].get('scene')!=cid or byid[sid].get('beat')!=bid:errors.append(f'{cid}/{bid}: shot mapping mismatch {sid}')
   covered.extend(refs)
  if covered!=[s['id'] for s in actual]:errors.append(f'{cid}: beat shots must cover scene once in time order')
  repeated=collections.Counter(s.get('scale_design',{}).get('reason','') for s in actual if isinstance(s.get('scale_design',{}),dict))
  if any(text(k) and v>=3 for k,v in repeated.items()):warnings.append(f'{cid}: repeated scale reasons; inspect whether story-specific')
 design_doc=p/'director_design.md'
 if not design_doc.is_file() or not design_doc.read_text(encoding='utf-8-sig').strip():errors.append('missing/empty director_design.md')
 timing_path=p/'timing.json';tm={}
 if stage=='measured':
  try:
   timing=read(timing_path);tm={s['id']:s for s in timing['shots']}
   if timing.get('fps')!=24 or [s['id'] for s in timing['shots']]!=ids:errors.append('timing must be 24fps and cover ordered director shots')
   if any(not isinstance(s.get('dur'),(int,float)) or isinstance(s.get('dur'),bool) or s['dur']<=0 for s in tm.values()):errors.append('invalid measured duration');tm={}
  except (OSError,ValueError,KeyError,TypeError,AttributeError) as e:errors.append('invalid/missing timing: '+str(e))
 for sc in scenes:
  xs=[s for s in shots if s.get('scene')==sc.get('scene_id')];dur=[tm[s['id']]['dur'] for s in xs if s['id'] in tm]
  m=dict(scene=sc.get('scene_id'),shots=len(xs),scale_sequence=[s.get('shot_size') for s in xs],duration_feel=dict(collections.Counter(s.get('duration_feel') for s in xs)))
  if dur:
   m.update(seconds=sum(dur),shots_per_minute=len(dur)*60/sum(dur),mean_duration=statistics.mean(dur),duration_sequence=dur)
   repeated=collections.Counter(round(x,4) for x in dur).most_common(1)
   if len(dur)>=4 and repeated[0][1]>=len(dur)/2:warnings.append(f'{m["scene"]}: {repeated[0][1]}/{len(dur)} durations repeat at {repeated[0][0]}s; inspect intentional hold/default floor')
  metrics.append(m)
  for bid in dict.fromkeys(x.get('beat') for x in xs):
   bs=[x for x in xs if x.get('beat')==bid];bd=[tm[x['id']]['dur'] for x in bs if x['id'] in tm]
   bm=dict(scene=sc.get('scene_id'),beat=bid,shots=[x['id'] for x in bs],scale_sequence=[x.get('shot_size') for x in bs],duration_feel=dict(collections.Counter(x.get('duration_feel') for x in bs)))
   if bd:bm.update(seconds=sum(bd),shots_per_minute=len(bd)*60/sum(bd),mean_duration=statistics.mean(bd),duration_sequence=bd)
   beat_metrics.append(bm)
 if stage=='measured':
  rp=p/'director_review.json'
  try:
   r=read(rp);sources=r.get('source_sha256',{})
   for name in ['director','timing']+[n for n in ['dp','sets','blocking'] if (p/(n+'.json')).is_file()]:
    if not (p/(name+'.json')).exists() or sources.get(name)!=digest(p/(name+'.json')):pending.append(f'review source mismatch: {name}')
   if r.get('status')!='reviewed':pending.append('director review is not marked reviewed')
   reviews=r.get('scene_reviews',[]);rids=[x.get('scene') for x in reviews]
   if len(rids)!=len(set(rids)) or set(rids)!=set(sceneids):pending.append('review must cover every scene exactly once')
   for row in reviews:
    for key in ['rhythm_observation','scale_observation','reason']:
     if not text(row.get(key)):pending.append(f'{row.get("scene")}: missing {key}')
    if row.get('decision')!='keep':pending.append(f'{row.get("scene")}: unresolved revision/pending decision')
    if not isinstance(row.get('issues'),list) or row.get('issues'):pending.append(f'{row.get("scene")}: issues not resolved')
    evidence=row.get('evidence',[])
    if not evidence:pending.append(f'{row.get("scene")}: no continuous review evidence')
    for e in evidence:
     path=(p/str(e.get('path',''))).resolve();span=e.get('frame_range')
     if not path.is_relative_to(p) or not path.is_file() or path.suffix.lower() not in ['.mp4','.mov','.mkv','.webm','.avi','.blend']:pending.append('invalid/missing continuous review artifact')
     if path.is_file() and e.get('sha256')!=digest(path):pending.append('review artifact hash mismatch/missing')
     if not isinstance(span,list) or len(span)!=2 or not all(type(x) is int for x in span) or not 0<span[0]<=span[1]:pending.append('missing/invalid reviewed frame range')
     if e.get('viewed') is not True or not text(e.get('observation')):pending.append('actual viewing not recorded')
  except (OSError,ValueError,KeyError,TypeError,AttributeError) as e:pending.append('missing/invalid director_review.json: '+str(e))
 code=1 if errors else 2 if pending else 0
 status='needs_design_revision' if errors else 'visual_review_pending' if pending else 'plan_structure_ready' if stage=='plan' else 'director_review_recorded'
 return dict(scope='director_design_and_review_record_only',stage=stage,status=status,errors=errors,warnings=warnings,pending=pending,scene_metrics=metrics,beat_metrics=beat_metrics,formal_pass=False,aesthetic_quality_scored=False,actual_viewing_machine_verified=False),code

def main():
 a=argparse.ArgumentParser(description=__doc__);a.add_argument('project',type=Path);a.add_argument('--stage',choices=['plan','measured'],default='plan');a.add_argument('--output',type=Path,required=True);args=a.parse_args();r,code=review(args.project,args.stage);args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(r,ensure_ascii=False,indent=2),encoding='utf-8');print(r['status'],'errors',len(r['errors']),'warnings',len(r['warnings']),'pending',len(r['pending']));return code
if __name__=='__main__':raise SystemExit(main())
