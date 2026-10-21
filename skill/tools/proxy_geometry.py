"""Optional data-defined creature proxies. Metres, +Y forward, local XYZ degrees.
Parts and anchors share one evaluator with Blender; this is a spatial proxy, not anatomy simulation.
"""
import math
import numpy as np

def validate(spec):
 errors=[];seen={'root'}
 for c in spec.get('components',[]):
  if c.get('id') in seen or not c.get('id'):errors.append('duplicate/missing component')
  if c.get('parent','root') not in seen:errors.append('parent must precede child')
  if c.get('shape') not in ['box','ellipsoid','joint']:errors.append('unsupported component shape')
  for k in ['pos','size'] if c.get('shape')!='joint' else ['pos']:
   v=c.get(k)
   if not isinstance(v,list) or len(v)!=3 or any(type(x) not in [float,int] or not math.isfinite(x) or (k=='size' and x<=0) for x in v):errors.append('invalid '+k)
  seen.add(c.get('id'))
 if not spec.get('components') or not spec.get('anchors'):errors.append('proxy needs components and anchors')
 for ref in spec.get('anchors',{}).values():
  if not isinstance(ref,dict) or ref.get('part','root') not in seen:errors.append('unknown anchor component')
 return errors

def transform(pos,rot):
 x,y,z=map(math.radians,rot);cx,sx,cy,sy,cz,sz=math.cos(x),math.sin(x),math.cos(y),math.sin(y),math.cos(z),math.sin(z)
 out=np.eye(4);out[:3,:3]=np.array([[cz,-sz,0],[sz,cz,0],[0,0,1]])@np.array([[cy,0,sy],[0,1,0],[-sy,0,cy]])@np.array([[1,0,0],[0,cx,-sx],[0,sx,cx]]);out[:3,3]=pos;return out

def local_state(c,t):
 pos=list(c['pos']);rot=list(c.get('rot',[0,0,0]))
 for m in c.get('motions',[]):
  u=t-m.get('start',0);dur=m.get('duration',1e9)
  if m.get('type')=='osc':w=math.sin(2*math.pi*m['hz']*u+m.get('phase',0)) if 0<=u<=dur else 0
  else:
   w=max(0,min(1,u/dur));w=w*w*w*(w*(w*6-15)+10)
  if m.get('rot_deg'):
   rot=[a+w*b for a,b in zip(rot,m['rot_deg'])]
  if m.get('offset'):pos=[a+w*b for a,b in zip(pos,m['offset'])]
 return pos,rot

def matrices(spec,t,root=(0,0,0),yaw=0,pitch=0,roll=0):
 out={'root':transform(root,[pitch,roll,yaw])}
 for c in spec['components']:
  pos,rot=local_state(c,t);out[c['id']]=out[c.get('parent','root')]@transform(pos,rot)
 return out

def points(spec,t,root,yaw,pitch=0,roll=0):
 M=matrices(spec,t,root,yaw,pitch,roll);out={}
 for name,r in spec['anchors'].items():out[name]=list((M[r.get('part','root')]@np.array(r.get('offset',[0,0,0])+[1]))[:3])
 out['_R']={k:list(map(list,m[:3,:3])) for k,m in M.items()};out['_R']['body']=out['_R']['root']
 for name,r in spec['anchors'].items():out['_R'][name]=out['_R'][r.get('part','root')]
 return out

def build(name,spec,color,material):
 import bpy
 errors=validate(spec)
 if errors:raise ValueError('proxy_geometry: '+str(errors))
 root=bpy.data.objects.new(name+'_root',None);bpy.context.collection.objects.link(root);nodes={'root':root}
 for c in spec['components']:
  if c['shape']=='joint':o=bpy.data.objects.new(name+'_'+c['id'],None);bpy.context.collection.objects.link(o)
  elif c['shape']=='box':bpy.ops.mesh.primitive_cube_add(size=1);o=bpy.context.object
  else:bpy.ops.mesh.primitive_uv_sphere_add(segments=12,ring_count=6,radius=.5);o=bpy.context.object
  o.name=name+'_'+c['id'];o.parent=nodes[c.get('parent','root')];o.location=c['pos'];o.rotation_euler=list(map(math.radians,c.get('rot',[0,0,0])))
  if c['shape']!='joint':o.scale=c['size'];o.data.materials.append(material(c.get('color',color),c.get('emit',0)))
  nodes[c['id']]=o
 return nodes

def key(nodes,spec,root,yaw,pitch,roll,t,frame):
 r=nodes['root'];r.location=root;r.rotation_euler=list(map(math.radians,[pitch,roll,yaw]));r.keyframe_insert('location',frame=frame);r.keyframe_insert('rotation_euler',frame=frame)
 for c in spec['components']:
  pos,rot=local_state(c,t);o=nodes[c['id']];o.location=pos;o.rotation_euler=list(map(math.radians,rot));o.keyframe_insert('location',frame=frame);o.keyframe_insert('rotation_euler',frame=frame)
