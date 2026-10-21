"""Opt-in, source-bound story event checks. Geometry is measured separately in Blender.
These are authored functional conditions, not perceptual or biomechanical standards.
"""
import hashlib,json,math
from pathlib import Path
import motion

INPUTS=('story_events.json','script.md','director.json','dp.json','sets.json','blocking.json','timing.json')
def read(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def hashes(p):
    out={n:hashlib.sha256((Path(p)/n).read_bytes()).hexdigest() for n in INPUTS if (Path(p)/n).is_file()}
    for n in ['story_events.py','story_event_geometry.py','motion.py','previs_blender.py','proxy_hands.py']:
        f=Path(__file__).with_name(n)
        if f.exists():out['tools/'+n]=hashlib.sha256(f.read_bytes()).hexdigest()
    return out
def enabled(p):
    p=Path(p);a=read(p/'agent_contract.json') if (p/'agent_contract.json').exists() else {}
    return (p/'story_events.json').exists() or a.get('story_events_required',False)
def issue(code,event,message,time=None):return dict(code=code,event=event,message=message,**({'time_sec':time} if time is not None else {}))
def finite(x):return type(x) in (int,float) and math.isfinite(x)
def interval(x):return isinstance(x,list) and len(x)==2 and all(finite(v) for v in x) and 0<=x[0]<x[1]
def review(project,stage='plan',geometry=None):
    p=Path(project);errors=[];rows=[]
    report=dict(scope=stage,errors=errors,events=rows,formal_pass=False,source_sha256=hashes(p),limitations=['geometry sampling is approximate; no human comprehension or artistic certification','contact anchors do not certify fingers, friction, forces or grip biomechanics'])
    if not enabled(p):report['status']='not_enabled';return report,0
    try:
        C=read(p/'story_events.json');D=read(p/'director.json');DP=read(p/'dp.json');S=read(p/'sets.json');B=read(p/'blocking.json');T=read(p/'timing.json')
        if C.get('version')!=1 or not isinstance(C.get('events'),list):raise ValueError('version=1 and events array required')
        if not C['events'] and not C.get('no_events_reason'):raise ValueError('empty events require a story-specific no_events_reason')
        ds={d['id']:d for d in D['shots']};ps={d['id']:d for d in DP['shots']};ts={d['id']:d for d in T['shots']};fps=T['fps']
        if fps!=24:raise ValueError('current event executor requires 24fps')
        sc=motion.Scene(S,B,{d['id']:(d['seq'],d['start']) for d in T['shots']})
        sc.talk=[(d['seq'],l['char'],d['start']+l['at'],d['start']+l['at']+l['dur']) for d in T['shots'] for l in d.get('lines',[])]
        seen=set()
        for e in C['events']:
            eid=e.get('id');before=len(errors)
            if not isinstance(eid,str) or not eid or eid in seen:raise ValueError('missing/duplicate event id')
            seen.add(eid);q=e.get('seq');shots=e.get('shots',[])
            if q not in sc.seqs or not e.get('intent') or not shots:raise ValueError(eid+': seq, intent, shots required')
            src=e.get('source',{});path=(p/src.get('file','')).resolve()
            if not path.is_relative_to(p.resolve()) or not path.is_file() or not src.get('quote') or src['quote'] not in path.read_text(encoding='utf-8-sig'):
                errors.append(issue('SOURCE',eid,'source quote must occur in the declared local source'))
            for sid in shots:
                if sid not in ds or sid not in ps or sid not in ts or ts[sid]['seq']!=q:raise ValueError(eid+': unknown or wrong-sequence shot '+sid)
                for role,shot in [('director',ds[sid]),('dp',ps[sid])]:
                    if eid not in shot.get('story_events',[]):errors.append(issue('HANDOFF',eid,role+'/'+sid+' did not bind this event'))
            checks=e.get('visibility',[]);handover=e.get('handover')
            if not checks and not handover:raise ValueError(eid+': requires a supported visibility or handover condition')
            checkids=set()
            for v in checks:
                cid=v.get('id');window=v.get('window');fraction=v.get('min_fraction');run=v.get('min_run_frames')
                if not isinstance(cid,str) or not cid or cid in checkids:raise ValueError(eid+': duplicate/missing visibility check id')
                checkids.add(cid)
                if not interval(window) or not finite(fraction) or not 0<fraction<=1 or type(run)!=int or run<1:raise ValueError(eid+': invalid authored visibility conditions')
                if not isinstance(v.get('ref'),str) or not v['ref'].startswith('prop:') or v['ref'][5:] not in S.get('props',{}):raise ValueError(eid+': native visibility currently supports a single prop mesh')
                if S['props'][v['ref'][5:]].get('vfx'):raise ValueError(eid+': transparent/vfx visibility is not certified')
                for dim in ('min_width_px','min_height_px'):
                    if dim in v and (not finite(v[dim]) or v[dim]<0):raise ValueError(eid+': invalid '+dim)
                covered=[sh for sh in T['shots'] if sh['seq']==q and sh['start']<window[1] and sh['start']+sh['dur']>window[0]]
                if not covered or any(sh['id'] not in shots for sh in covered):errors.append(issue('HANDOFF',eid,'visibility window crosses an unbound shot'))
                if sum(max(0,min(window[1],sh['start']+sh['dur'])-max(window[0],sh['start'])) for sh in covered)<window[1]-window[0]-1e-6:raise ValueError(eid+': window outside measured timeline')
            hrow=None
            if handover:
                h=handover;prop=h['prop'];at=h['at'];tol=h['contact_tolerance_m'];maxstep=h['max_transfer_step_m'];release=h['release']
                if prop not in S.get('props',{}) or not all(finite(x) and x>=0 for x in (at,tol,maxstep)) or maxstep==0 or tol==0:raise ValueError(eid+': invalid handover thresholds')
                if not finite(release['at']) or release['at']<=at or not finite(release['min_separation_m']) or release['min_separation_m']<=0:raise ValueError(eid+': invalid release condition')
                ent=sc.seqs[q][prop];froma=h['from'];toa=h['to'];frompart=h.get('from_part','hand_R');topart=h.get('to_part','hand_R')
                switches=[]
                for t0,t1,fn in ent['attach'].segs:
                    old=ent['attach'].at(max(0,t0-1e-5));new=ent['attach'].at(t0)
                    if old and new and old[0]==new[0]=='actor' and old[1]==froma and new[1]==toa:switches.append(t0)
                if len(switches)!=1:
                    errors.append(issue('OWNER_TRANSITION',eid,'expected one declared owner transition'));rows.append(dict(id=eid,checks=checks,status='failed'));continue
                actual=switches[0]
                if abs(actual-at)>1/fps+1e-7:errors.append(issue('OWNER_TIME',eid,'actual owner transition differs from authored event',actual))
                def anchor(actor,part,t,offset,local=None):
                    if local is not None:
                        st=sc.actor_state(q,actor,t)
                        if part not in st['pts']['_R']:raise ValueError(eid+': missing part rotation for local grip anchor')
                        offset=motion.mv(st['pts']['_R'][part],local)
                    return motion.add(sc.point(q,actor+'.'+part,t),offset)
                offa=h.get('from_offset_world',[0,0,0]);offb=h.get('to_offset_world',[0,0,0])
                loca=h.get('from_offset_local');locb=h.get('to_offset_local')
                for off in (offa,offb,*([loca] if loca is not None else []),*([locb] if locb is not None else [])):
                    if not isinstance(off,list) or len(off)!=3 or not all(finite(x) for x in off):raise ValueError(eid+': invalid hold offset')
                gap=math.dist(anchor(froma,frompart,actual,offa,loca),anchor(toa,topart,actual,offb,locb))
                if gap>tol:errors.append(issue('CONTACT_GAP',eid,f'contact-anchor gap {gap:.6f}m exceeds {tol}m',actual))
                key=sc.point(q,'prop:'+prop,actual)
                support=max(math.dist(key,anchor(froma,frompart,actual,offa,loca)),math.dist(key,anchor(toa,topart,actual,offb,locb)))
                if support>tol:errors.append(issue('UNSUPPORTED_TRANSFER',eid,'prop does not meet both authored hold anchors',actual))
                step=math.dist(sc.point(q,'prop:'+prop,max(0,actual-1/fps)),key)
                if step>maxstep:errors.append(issue('PROP_JUMP',eid,f'prop moved {step:.6f}m across transfer frame',actual))
                rt=release['at'];distance=math.dist(anchor(froma,frompart,rt,offa,loca),sc.point(q,'prop:'+prop,rt));owner=ent['attach'].at(rt)
                if not owner or owner[:2]!=('actor',toa):errors.append(issue('OWNER_AFTER',eid,'receiver does not retain prop at release check',rt))
                if distance<release['min_separation_m']:errors.append(issue('RELEASE',eid,'giver has not cleared the prop by authored time',rt))
                hrow=dict(actual_transition_sec=actual,contact_gap_m=gap,prop_to_contact_max_m=support,transfer_step_m=step,release_separation_m=distance)
            rows.append(dict(id=eid,visibility_checks=checks,handover=hrow,status='pass' if len(errors)==before else 'failed'))
        if stage=='measured':
            geo=read(geometry) if isinstance(geometry,(str,Path)) else geometry
            if not isinstance(geo,dict) or geo.get('source_sha256')!=report['source_sha256']:errors.append(issue('STALE_GEOMETRY',None,'missing/stale measured geometry evidence'))
            else:
                errors.extend(geo.get('errors',[]));report['geometry']=geo
                found={(row['event'],row['check']) for row in geo.get('checks',[])}
                expected={(e['id'],v['id']) for e in C['events'] for v in e.get('visibility',[])}
                if expected!=found:errors.append(issue('GEOMETRY_COVERAGE',None,'measured visibility checks do not cover declaration exactly'))
                if len(found)!=len(geo.get('checks',[])):errors.append(issue('GEOMETRY_COVERAGE',None,'duplicate measured visibility check'))
                for e in C['events']:
                    for v in e.get('visibility',[]):
                        row=next((r for r in geo.get('checks',[]) if (r['event'],r['check'])==(e['id'],v['id'])),None)
                        if row is None:continue
                        expected_frames={sh['gstart']+k for sh in T['shots'] if sh['seq']==e['seq'] for k in range(sh['frames']) if v['window'][0]<=sh['start']+k/fps<v['window'][1]}
                        frames=row.get('frames',[])
                        if {f['frame'] for f in frames}!=expected_frames or len(frames)!=len(expected_frames):errors.append(issue('GEOMETRY_COVERAGE',e['id'],'missing/duplicate frames in event window'));continue
                        run=best=0;last=None
                        for f in sorted(frames,key=lambda r:r['frame']):
                            ok=f.get('anchor_inside') is True and finite(f.get('visible_fraction')) and 0<=f['visible_fraction']<=1 and f['visible_fraction']>=v['min_fraction'] and f.get('amodal_width_px',0)>=v.get('min_width_px',0) and f.get('amodal_height_px',0)>=v.get('min_height_px',0)
                            run=run+1 if ok and (last is None or last+1==f['frame']) else (1 if ok else 0);best=max(best,run);last=f['frame']
                        if row.get('passed') is not True or best<v['min_run_frames']:errors.append(issue('VISIBILITY',e['id'],'raw measured frames do not meet the authored visible run',v['window'][0]))
        report['status']='failed' if errors else ('plan_pass_geometry_pending' if stage=='plan' and any(e.get('visibility') for e in C['events']) else 'functional_conditions_pass')
        return report,int(bool(errors))
    except (OSError,ValueError,KeyError,TypeError,IndexError,AttributeError) as exc:
        errors.append(issue('INVALID_CONTRACT',None,str(exc)));report['status']='invalid';return report,1
