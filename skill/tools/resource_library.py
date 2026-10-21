"""Small local evidence library: filtered lexical lookup, packets, project facts, selection audit.

No network/model calls. Retrieval supplies optional evidence; it never edits shots.
Project facts remain in authoritative project files rather than a copied memory.
"""
import argparse
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIBRARY = ROOT/'library'


def read(path): return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def digest(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def entry_digest(entry): return hashlib.sha256(json.dumps(entry,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def entries(root=ROOT):
    result = []
    for name in read(root/'library/index.json')['files']:
        p = (root/'library'/name).resolve()
        if not p.is_relative_to((root/'library').resolve()): raise ValueError('library path escapes root')
        result.extend(read(p)['entries'])
    ids = [e['id'] for e in result]
    if len(set(ids)) != len(ids): raise ValueError('duplicate resource id')
    return result


def status(entry, root=ROOT):
    for name, sha in entry.get('verification',{}).get('dependencies',{}).items():
        p = (root/name).resolve()
        if not p.is_relative_to(root.resolve()) or not p.is_file() or digest(p) != sha: return 'stale'
    return entry['verification']['status']


def search(query, kind=None, required_status=None, limit=3, root=ROOT):
    query = query.lower(); tokens = set(re.findall(r'[a-z0-9_]+',query)); out = []
    for e in entries(root):
        state = status(e,root)
        if kind and e['kind'] != kind or required_status and state != required_status: continue
        matched = [term for term in e['retrieval_terms'] if term.lower() in query or term.lower() in tokens]
        if not matched: continue
        out.append(dict(id=e['id'],title=e['title'],kind=e['kind'],status=state,matched_terms=matched,
                        score=len(matched),sha256=entry_digest(e),limitations=e.get('limitations',[])))
    return sorted(out,key=lambda x:(-x['score'],x['id']))[:limit]


def facts(project):
    p = Path(project).resolve(); result = {}
    for name in ['asset_director_handoff.json','sets.json','motion_contract.json','set_contract.json']:
        path = p/name
        if path.is_file(): result[name] = dict(path=str(path),sha256=digest(path),data=read(path))
    return dict(scope='authoritative_project_fact_view_no_inference',project=str(p),sources=result)


def source_fingerprint(project):
    return {n:digest(Path(project)/n) for n in ['director.json','dp.json','sets.json','blocking.json','asset_director_handoff.json'] if (Path(project)/n).is_file()}


def validate_selection(project, root=ROOT):
    p = Path(project); errors=[]; checks=[]
    try:
        selection=read(p/'resource_selection.json'); dp=read(p/'dp.json'); byid={e['id']:e for e in entries(root)}
        if selection.get('version') != 1: errors.append('resource_selection.version must be 1')
        if selection.get('source_fingerprint') != source_fingerprint(p): errors.append('resource selection is stale for project inputs')
        rows=selection.get('shots',[])
        if [r.get('id') for r in rows] != [s['id'] for s in dp['shots']]: errors.append('selection must cover ordered shots exactly once')
        for row in rows:
            if not all(isinstance(row.get(k),str) and row[k].strip() for k in ['story_goal','reason']): errors.append('selection needs story goal and decision reason')
            decision=row.get('decision'); resources=row.get('resources',[])
            if decision not in ['use','no_match','no_resource_needed']: errors.append('invalid selection decision')
            if decision=='use' and (not resources or not row.get('adaptation')): errors.append('resource use needs resources and scene-specific adaptation')
            if decision!='use' and resources: errors.append('non-use decision must not claim resources')
            for ref in resources:
                e=byid.get(ref.get('id'))
                if e is None: errors.append('unknown resource: '+str(ref.get('id')));continue
                state=status(e,root)
                if ref.get('sha256')!=entry_digest(e) or state=='stale': errors.append('stale resource: '+e['id'])
                if e['kind']=='camera_tool' and state!='verified': errors.append('unverified executable camera tool: '+e['id'])
                checks.append(dict(shot=row['id'],resource=e['id'],status=state))
        return dict(errors=errors,checks=checks,scope='selection_version_and_evidence_not_artistic_correctness'),int(bool(errors))
    except (OSError,ValueError,KeyError,TypeError,AttributeError) as e:
        return dict(errors=['invalid resource selection: '+str(e)],checks=checks),1


def main():
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('action',choices=['search','show','facts','validate','index']);a.add_argument('--query',default='');a.add_argument('--id');a.add_argument('--kind');a.add_argument('--status');a.add_argument('--limit',type=int,default=3);a.add_argument('--project',type=Path);a.add_argument('--output',type=Path);x=a.parse_args();code=0
    try:
        if x.action=='search': r=dict(retrieval='filtered_lexical_tags_not_semantic_model',results=search(x.query,x.kind,x.status,max(0,x.limit)))
        elif x.action=='show':
            e=next(e for e in entries() if e['id']==x.id);r=dict(resource=e,sha256=entry_digest(e),current_status=status(e))
        elif x.action=='facts': r=facts(x.project)
        elif x.action=='validate': r,code=validate_selection(x.project)
        else:r=dict(resources=[dict(id=e['id'],kind=e['kind'],title=e['title'],status=status(e),sha256=entry_digest(e)) for e in entries()])
    except (OSError,ValueError,TypeError,StopIteration) as e: r=dict(errors=[str(e)]);code=1
    value=json.dumps(r,ensure_ascii=False,indent=2)
    if x.output:x.output.parent.mkdir(parents=True,exist_ok=True);x.output.write_text(value,encoding='utf-8')
    else:print(value)
    return code

if __name__=='__main__':raise SystemExit(main())
