"""Blender-only, actual opaque mesh occlusion for declared prop-event windows.
Owners' hands/arms remain occluders. Approximate surface quadrature, not perception.
"""
from collections import Counter
import math
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from bpy_extras.object_utils import world_to_camera_view
import story_events

def measure(scene,camera,obj,n=8):
    mw=obj.matrix_world;origin=camera.matrix_world.translation
    verts=[];polys=[];owners=[]
    dg=bpy.context.evaluated_depsgraph_get()
    for o in scene.objects:
        if o.type!='MESH' or o.hide_render:continue
        ev=o.evaluated_get(dg);mesh=ev.to_mesh();base=len(verts)
        verts.extend(ev.matrix_world@v.co for v in mesh.vertices)
        polys.extend(tuple(base+i for i in p.vertices) for p in mesh.polygons);owners.extend([o.name]*len(mesh.polygons));ev.to_mesh_clear()
    bvh=BVHTree.FromPolygons(verts,polys,all_triangles=False,epsilon=1e-7)
    total=visible=0.;blocked=Counter()
    for face in obj.data.polygons:
        pv=[mw@obj.data.vertices[i].co for i in face.vertices]
        normal=(mw.to_3x3().inverted().transposed()@face.normal).normalized();center=sum(pv,Vector())/len(pv)
        if normal.dot(origin-center)<=0:continue
        samples=[]
        if len(pv)==4:
            area=(pv[1]-pv[0]).cross(pv[3]-pv[0]).length
            samples=[(pv[0]+(pv[1]-pv[0])*((i+.5)/n)+(pv[3]-pv[0])*((j+.5)/n),area/n**2) for i in range(n) for j in range(n)]
        elif len(pv)==3:
            area=(pv[1]-pv[0]).cross(pv[2]-pv[0]).length/2
            for i in range(n):
                for j in range(n):
                    a=(i+.5)/n;b=(j+.5)/n
                    if a+b>1:a,b=1-a,1-b
                    samples.append((pv[0]+a*(pv[1]-pv[0])+b*(pv[2]-pv[0]),area/n**2))
        else:raise ValueError('event visibility supports triangle/planar quad meshes only')
        for p,area in samples:
            delta=p-origin;dist=delta.length
            if dist<1e-8:raise ValueError('camera coincides with prop surface')
            wt=area*max(0,normal.dot(-delta.normalized()))/dist**2;total+=wt
            uv=world_to_camera_view(scene,camera,p)
            if not (uv.z>camera.data.clip_start and 0<=uv.x<=1 and 0<=uv.y<=1):name='OUTSIDE_FRAME'
            else:
                hit=bvh.ray_cast(origin,delta.normalized(),dist+1e-4);name=owners[hit[2]] if hit[2] is not None else 'NO_HIT'
            if name==obj.name:visible+=wt
            else:blocked[name]+=wt
    q=world_to_camera_view(scene,camera,mw.translation);bb=[world_to_camera_view(scene,camera,mw@Vector(v)) for v in obj.bound_box]
    sx=scene.render.resolution_x*scene.render.resolution_percentage/100;sy=scene.render.resolution_y*scene.render.resolution_percentage/100
    if not total:raise ValueError('no measurable front-facing prop surface')
    return dict(anchor_inside=bool(q.z>camera.data.clip_start and 0<=q.x<=1 and 0<=q.y<=1),visible_fraction=visible/total,amodal_width_px=(max(x.x for x in bb)-min(x.x for x in bb))*sx,amodal_height_px=(max(x.y for x in bb)-min(x.y for x in bb))*sy,occluders={k:v/total for k,v in blocked.most_common()})

def capture(project,scene,timing,cameras,apply_hidden,selected):
    out=dict(scope='actual_opaque_mesh_surface_quadrature',source_sha256=story_events.hashes(project),checks=[],errors=[],formal_pass=False,limitations=['single opaque convex prop mesh; no transparency, readability or artistic certification','eight-by-eight surface quadrature; validate important decisions against actual encoded frames'])
    try:
        data=story_events.read(__import__('pathlib').Path(project)/'story_events.json')
        for e in data['events']:
            for check in e.get('visibility',[]):
                rows=[];run=best=0;previous=None
                for sh in timing['shots']:
                    if sh['seq']!=e['seq']:continue
                    for k in range(sh['frames']):
                        t=sh['start']+k/timing['fps']
                        if not check['window'][0]<=t<check['window'][1]:continue
                        if sh['id'] not in selected or sh['id'] not in cameras:raise ValueError('selected shots do not cover event '+e['id'])
                        f=sh['gstart']+k;scene.frame_set(f);apply_hidden(sh['id']);scene.camera=cameras[sh['id']];bpy.context.view_layer.update()
                        obj=bpy.data.objects.get(check['ref'][5:])
                        if obj is None or obj.hide_render:raise ValueError('required event prop is absent/hidden')
                        m=measure(scene,scene.camera,obj);ok=m['anchor_inside'] and m['visible_fraction']>=check['min_fraction'] and m['amodal_width_px']>=check.get('min_width_px',0) and m['amodal_height_px']>=check.get('min_height_px',0)
                        run=run+1 if ok and (previous is None or f==previous+1) else (1 if ok else 0);best=max(best,run);previous=f
                        rows.append(dict(frame=f,time_sec=t,shot=sh['id'],meets_condition=ok,**m))
                passed=best>=check['min_run_frames'];row=dict(event=e['id'],check=check['id'],passed=passed,longest_run_frames=best,required_run_frames=check['min_run_frames'],frames=rows);out['checks'].append(row)
                if not passed:
                    first=next((r for r in rows if not r['meets_condition']),None)
                    out['errors'].append(story_events.issue('VISIBILITY',e['id'],f'{check["id"]}: longest visible run {best} < {check["min_run_frames"]} frames; inspect per-frame occluders',first['time_sec'] if first else check['window'][0]))
    except (OSError,ValueError,KeyError,TypeError,IndexError) as exc:out['errors'].append(story_events.issue('GEOMETRY_INCOMPLETE',None,str(exc)))
    return out
