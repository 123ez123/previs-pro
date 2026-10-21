"""Explicit project-local palm proxy dimensions; unchanged sphere default.
Dimensions/offsets are authored model dimensions in metres, not anthropometric data.
"""
import math
def spec(actor,side):
    data=actor.get('hand_proxy',{})
    if isinstance(data,dict) and ('L' in data or 'R' in data):data=data.get(side,{})
    if not data:return None
    if not isinstance(data,dict) or data.get('shape')!='palm':raise ValueError('hand_proxy requires explicit shape=palm')
    for k in ('size','offset'):
        v=data.get(k)
        if not isinstance(v,list) or len(v)!=3 or not all(type(x) in (int,float) and math.isfinite(x) for x in v):raise ValueError('invalid hand_proxy '+k)
    if min(data['size'])<=0:raise ValueError('hand_proxy size must be positive')
    return data
