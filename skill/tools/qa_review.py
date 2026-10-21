"""previs-pro QA summary: merges lint flags, frame-aim issues, speed measurements
into RUN/qa_summary.md (the visual self-review is written to RUN/qa_review.md by the agent).
usage: python qa_review.py PROJECT RUN"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from physics import parse_speed
import shot_review_policy
P, R = sys.argv[1:3]
rep = json.load(open(os.path.join(R, "qa_report.json"))); D = json.load(open(os.path.join(P, "director.json")))
lint = json.load(open(os.path.join(P, "lint_report.json"))) if os.path.exists(os.path.join(P, "lint_report.json")) else {"flags": []}
out = ["# QA 自动汇总", ""]
A = [s for s in rep["shots"] if s["issues"]]
out.append(f"## 取景/遮挡（自动修正后仍存在）: {len(A)} 镜")
for s in A: out.append(f"- {s['id']}: " + "; ".join(s["issues"][:3]) + (f"  (自动修正 {len(s['autofix'])} 次)" if s["autofix"] else ""))
out.append(""); out.append("## 速度测量（期望 vs 实测峰值）")
for sp in rep["speed"]:
    if sp.get("measured_peak") is None: continue
    e, m = sp["expected"], sp["measured_peak"]; dev = abs(m-e)/max(e, 1e-6)
    flag = "  <-- 偏差>25%" if dev > 0.25 and sp["kind"] == "peak" else ""
    nom = sp.get("table_nominal")
    out.append(f"- {sp['seq']} {sp['ent']} {sp.get('verb')}: 计划 {e:.2f} 实测 {m:.2f} 表值 {nom} ({sp['kind']}){flag}")
for k in ("action_window",):
    if rep.get(k): out.append(""); out.append("## 动作是否落在所属镜头内"); out += [f"- {x}" for x in rep[k]]
if rep.get("collisions"): out.append(""); out.append("## 车辆-人物碰撞（A 级）"); out += [f"- {x}" for x in rep["collisions"]]
# v4 must-fix sections + numbers
ei = rep.get("entity_intersections", []); ci = [s for s in rep["shots"] if s.get("cam_intersections")]
mf = [s for s in rep["shots"] if any(i.startswith("smooth:") for i in s["issues"])]
rr = rep.get("path_reroutes", [])
out.append(""); out.append("## v4 必修：穿模 / 摄影机穿模 / 运镜平滑")
out.append(f"- 实体穿模事件: {len(ei)}"); out += [f"  - {x['shot']} {x['ent']} 穿过 {x['hit']} t={x['t0']}-{x['t1']} ({x['frames']} 帧)" for x in ei]
out.append(f"- 摄影机穿模镜头: {len(ci)}"); out += [f"  - {s['id']}: {s['cam_intersections']}" for s in ci]
out.append(f"- 运镜平滑问题镜头（自动平滑后仍存在）: {len(mf)}"); out += [f"  - {s['id']}: " + "; ".join(i for i in s["issues"] if i.startswith("smooth:")) for s in mf]
out.append(f"- 运镜平滑原始标记（平滑前已被自动修正的不计）: {sum(1 for s in rep['shots'] if s.get('cam_motion_flags'))} 镜")
out.append(f"- 路径规划: {len(rr)} 条"); out += [f"  - {x}" for x in rr]
cnt = lint.get("counts", {})
out.append(""); out.append(f"## 主观性统计: {cnt}")
if shot_review_policy.story_first(P):
    advice=[f for f in lint['flags'] if f['code'] in shot_review_policy.CRAFT_SUGGESTIONS]
    out.append(f"## 拍法统计提示（非必修）: {len(advice)}")
    out += [f"- {f['shot']} {f['code']}: {f['msg']}；依据故事和实际画面复核，不强制补拍法。" for f in advice]
    out.append('设计结构与实际情绪/美感分别审核；无POV或近景不自动等于观众缺乏体验。')
    out.append(f"## Lint 结构/执行待处理: {len(shot_review_policy.blocking_flags(P,lint['flags']))}")
else:
    A_sub = [f for f in lint["flags"] if f["code"] in ("emotional_beat_no_cu_pov", "scene_no_pov") and not f["justified"]]
    out.append(f"- A 级主观性标记（未说明）: {len(A_sub)}"); out += [f"  - {f['shot']} {f['code']}: {f['msg']}" for f in A_sub]
    out.append(""); out.append(f"## Lint 未说明的健康标记: {len([f for f in lint['flags'] if not f['justified']])}")
open(os.path.join(R, "qa_summary.md"), "w").write("\n".join(out)); print("\n".join(out[:80]))
