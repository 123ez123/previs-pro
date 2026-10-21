"""Check only explicitly authored story-event requirements, never inferred shot quotas."""
import argparse,json
from pathlib import Path
from story_events import review
def main():
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('project',type=Path);a.add_argument('--stage',choices=['plan','measured'],default='plan');a.add_argument('--geometry',type=Path);a.add_argument('--output',type=Path,required=True);x=a.parse_args()
    r,code=review(x.project,x.stage,x.geometry);x.output.parent.mkdir(parents=True,exist_ok=True);x.output.write_text(json.dumps(r,ensure_ascii=False,indent=2),encoding='utf-8');print('STORY EVENTS',r['status'],len(r['errors']),'errors');return code
if __name__=='__main__':raise SystemExit(main())
