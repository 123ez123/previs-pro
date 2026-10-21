"""Explicit C1 cubic Hermite paths in metres/seconds. No aerodynamic or force simulation.
Analytic speed/acceleration extrema prevent hidden retiming to fit a declared limit.
"""
import math
import numpy as np

class Path3D:
 def __init__(self,event):
  self.knots=event.get('knots',[])
  if len(self.knots)<2:raise ValueError('path3d requires at least two knots')
  for k in self.knots:
   if not isinstance(k.get('dt'),(int,float)) or not math.isfinite(k['dt']):raise ValueError('invalid path3d time')
   for key in ['pos','velocity']:
    if not isinstance(k.get(key),list) or len(k[key])!=3 or any(type(v) not in [int,float] or not math.isfinite(v) for v in k[key]):raise ValueError('path3d requires finite pos and velocity vectors')
  if self.knots[0]['dt']!=0 or any(b['dt']<=a['dt'] for a,b in zip(self.knots,self.knots[1:])):raise ValueError('path3d times must start at zero and increase')
  self.duration=self.knots[-1]['dt'];self.segments=[]
  for a,b in zip(self.knots,self.knots[1:]):
   h=b['dt']-a['dt'];p=np.array(a['pos'],float);q=np.array(b['pos'],float);v=np.array(a['velocity'])*h;w=np.array(b['velocity'])*h
   self.segments.append((a['dt'],h,np.array([p,v,3*(q-p)-2*v-w,2*(p-q)+v+w])))
  self.metrics=self.extrema()
  for name,metric in [('speed_max_mps','speed_peak_mps'),('acceleration_max_mps2','acceleration_peak_mps2')]:
   if type(event.get(name)) not in [int,float] or not math.isfinite(event[name]) or event[name]<=0:raise ValueError('path3d requires explicit positive '+name)
   if self.metrics[metric]>event[name]+1e-7:raise ValueError(f'path3d {metric}={self.metrics[metric]:.4f} exceeds chosen {event[name]}')
 def segment(self,t):
  t=max(0,min(self.duration,t))
  a,h,c=next((s for s in self.segments if t<=s[0]+s[1]+1e-10),self.segments[-1]);return h,c,(t-a)/h
 def position(self,t):
  h,c,u=self.segment(t);return list(c[0]+u*c[1]+u*u*c[2]+u*u*u*c[3])
 def velocity(self,t):
  h,c,u=self.segment(t);return list((c[1]+2*u*c[2]+3*u*u*c[3])/h)
 def heading(self,t,fallback=0):
  v=self.velocity(t);return math.degrees(math.atan2(-v[0],v[1])) if math.hypot(*v[:2])>1e-5 else fallback
 def pitch(self,t):
  a,b=self.knots[0],self.knots[-1]
  for x,y in zip(self.knots,self.knots[1:]):
   if t<=y['dt']:a,b=x,y;break
  u=max(0,min(1,(t-a['dt'])/(b['dt']-a['dt'])));u=u*u*(3-2*u)
  return a.get('pitch_deg',0)+(b.get('pitch_deg',0)-a.get('pitch_deg',0))*u
 def extrema(self):
  vmax=amax=0
  for a,h,c in self.segments:
   v=np.array([c[1],2*c[2],3*c[3]])/h
   sq=np.zeros(5)
   for k in range(3):
    term=np.polynomial.polynomial.polymul(v[:,k],v[:,k]);sq[:len(term)]+=term
   roots=np.polynomial.polynomial.polyroots(np.polynomial.polynomial.polyder(sq));us=[0,1]+[float(r.real) for r in roots if abs(r.imag)<1e-8 and 0<r.real<1]
   vmax=max(vmax,max(math.sqrt(max(0,np.polynomial.polynomial.polyval(u,sq))) for u in us))
   amax=max(amax,np.linalg.norm(2*c[2]/h**2),np.linalg.norm((2*c[2]+6*c[3])/h**2))
  return dict(speed_peak_mps=float(vmax),acceleration_peak_mps2=float(amax),duration_sec=self.duration)
