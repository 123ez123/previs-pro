"""RunningHub text-to-image client (scene concept art). Key read from file / env RH_API_KEY; never printed.
Usage: python rh_image.py "prompt" out.png [--endpoint rhart-image-g-2-official/text-to-image] [--ratio 16:9]"""
import json, os, sys, time, urllib.request, argparse
def key():
    k=os.environ.get("RH_API_KEY")
    if not k:
        p=os.path.expanduser("~/.config/runninghub/api_key"); k=open(p).read().strip()
    return k
BASE=os.environ.get("RH_API_BASE_URL","https://www.runninghub.ai/openapi/v2")
def post(url,body):
    k=key(); body=dict(body); body["apikey"]=k
    req=urllib.request.Request(url,data=json.dumps(body).encode(),headers={"Content-Type":"application/json","Authorization":"Bearer "+k})
    return json.loads(urllib.request.urlopen(req,timeout=60).read())
def run(prompt,out,endpoint,ratio,quality="medium"):
    r=post(f"{BASE}/{endpoint}",{"prompt":prompt,"aspectRatio":ratio,"resolution":"1k","quality":quality})
    tid=r.get("taskId") or (r.get("data") or {}).get("taskId")
    if not tid: raise SystemExit("submit failed: "+json.dumps(r,ensure_ascii=False)[:400])
    for _ in range(120):
        time.sleep(5); q=post(f"{BASE}/query",{"taskId":tid}); st=q.get("status")
        if st=="SUCCESS":
            url=(q.get("results") or [{}])[0].get("url"); urllib.request.urlretrieve(url,out); return out
        if st in("FAILED","ERROR"): raise SystemExit("task failed: "+json.dumps(q,ensure_ascii=False)[:400])
    raise SystemExit("timeout")
if __name__=="__main__":
    a=argparse.ArgumentParser(); a.add_argument("prompt"); a.add_argument("out")
    a.add_argument("--endpoint",default="rhart-image-g-2-official/text-to-image"); a.add_argument("--ratio",default="16:9")
    x=a.parse_args(); print(run(x.prompt,x.out,x.endpoint,x.ratio))
