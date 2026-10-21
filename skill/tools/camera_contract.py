"""Explicit camera adjustment bounds and pre-render numerical properties.

Contracts protect intent; they do not waive collision, visibility or G13 checks.
No contract retains legacy policy. An attached contract is closed by default.
"""
import copy
import math

SOFT_FIELDS = {'smooth', 'distance_mul', 'lens_mm', 'azimuth', 'elev', 'screen_x', 'height'}
FLAGS = {'allow_collision_push', 'allow_auto_creep', 'allow_auto_drift', 'allow_hide_wild', 'allow_exposure_lift'}


def finite(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def allowed(dp, feature):
    return dp.get('camera_contract', {}).get('adjustment', {}).get(feature, 'camera_contract' not in dp)


def validate(dp):
    if 'camera_contract' not in dp:
        return []
    c = dp['camera_contract']; errors = []
    if not isinstance(c, dict) or c.get('version') != 1:
        return ['camera_contract.version must be 1']
    if not isinstance(c.get('reason'), str) or not c['reason'].strip():
        errors.append('camera_contract requires a story/design reason')
    adj = c.get('adjustment', {})
    if not isinstance(adj, dict):
        return errors + ['adjustment must be an object']
    if set(adj) - FLAGS - {'allowed_fields'}:
        errors.append('unknown camera adjustment setting')
    for k in FLAGS & set(adj):
        if not isinstance(adj[k], bool): errors.append(k+' must be boolean')
    fields = adj.get('allowed_fields', {})
    if not isinstance(fields, dict): return errors + ['allowed_fields must be object']
    for k, span in fields.items():
        if k not in SOFT_FIELDS or not isinstance(span, list) or len(span) != 2 or not all(finite(x) for x in span) or span[0] > span[1]:
            errors.append('invalid adjustable field/range: '+k)
    if not isinstance(c.get('limits', {}), dict): return errors + ['limits must be an object']
    for key, value in c.get('limits', {}).items():
        if key not in {'path_length_max_m', 'speed_max_mps', 'aim_error_max_deg', 'target_scale_ratio_max', 'height_range_m'}:
            errors.append('unknown camera limit: '+key)
        elif key == 'height_range_m':
            if not isinstance(value, list) or len(value) != 2 or not all(finite(x) for x in value) or value[0] > value[1]: errors.append('invalid height range')
        elif not finite(value) or value < (1 if key == 'target_scale_ratio_max' else 0):
            errors.append('invalid camera limit: '+key)
    stages = c.get('stages', [])
    if not isinstance(stages, list): return errors + ['stages must be list']
    for s in stages:
        if not isinstance(s, dict): errors.append('invalid stage'); continue
        span = s.get('u')
        if not isinstance(span, list) or len(span) != 2 or not all(finite(x) for x in span) or not 0 <= span[0] <= span[1] <= 1: errors.append('invalid stage u')
        if not isinstance(s.get('description'), str) or not s['description'].strip(): errors.append('stage requires observable framing description')
        if not isinstance(s.get('required_visible', []), list): errors.append('required_visible must be list')
        if not finite(s.get('min_visible_fraction', 1)) or not 0 <= s.get('min_visible_fraction', 1) <= 1: errors.append('invalid visible fraction')
    return errors


def adjustment_violations(original, candidate):
    if 'camera_contract' not in original: return []
    fields = original['camera_contract'].get('adjustment', {}).get('allowed_fields', {})
    denied = []
    for k in set(original) | set(candidate):
        if k.startswith('_') or original.get(k) == candidate.get(k): continue
        value = candidate.get(k); span = fields.get(k)
        if not span or not finite(value) or not span[0] <= value <= span[1]: denied.append(k)
    return sorted(denied)


def rotation_matrix(rot):
    x, y, z = rot
    cx, sx, cy, sy, cz, sz = math.cos(x), math.sin(x), math.cos(y), math.sin(y), math.cos(z), math.sin(z)
    return [[cz*cy, cz*sy*sx-sz*cx, cz*sy*cx+sz*sx], [sz*cy, sz*sy*sx+cz*cx, sz*sy*cx-cz*sx], [-sy, cy*sx, cy*cx]]


def project(frame, point):
    m = rotation_matrix(frame['rot']); d = [point[i]-frame['pos'][i] for i in range(3)]
    local = [sum(m[i][j]*d[i] for i in range(3)) for j in range(3)]; depth = -local[2]
    if depth <= 0: return None
    return [.5+local[0]*frame['lens']/(36*depth), .5+local[1]*frame['lens']/(20.25*depth)]


def stage_at(dp, u):
    return next((s for s in dp.get('camera_contract', {}).get('stages', []) if s['u'][0] <= u <= s['u'][1]), {})


def evaluate(dp, frames, fps=24, scene=None, qid=None, t0=0):
    """Target-plane scale is f/d, NOT a proof of character pose/occlusion."""
    errors = []; metrics = {}; stages = []
    if not frames: return dict(errors=['empty camera trajectory'], metrics={}, stages=[])
    for k, f in enumerate(frames):
        if not all(finite(x) for x in f['pos']+f['aim']+f['rot']+[f['lens']]) or f['lens'] <= 0:
            return dict(errors=[f'nonfinite/invalid camera frame {k}'], metrics={}, stages=[])
    distances = [math.dist(a['pos'], b['pos']) for a, b in zip(frames, frames[1:])]
    aims = []; scales = []
    for f in frames:
        m = rotation_matrix(f['rot']); v = [f['aim'][i]-f['pos'][i] for i in range(3)]; d = math.sqrt(sum(x*x for x in v))
        if d < 1e-9: errors.append('camera coincides with target'); continue
        dot = sum(-m[i][2]*v[i]/d for i in range(3)); aims.append(math.degrees(math.acos(max(-1, min(1, dot)))))
        scales.append(f['lens']/d)
    metrics = dict(path_length_m=sum(distances), speed_peak_mps=max(distances, default=0)*fps,
                   aim_error_max_deg=max(aims, default=0), target_scale_ratio=max(scales)/min(scales) if scales else None,
                   height_range_m=[min(f['pos'][2] for f in frames), max(f['pos'][2] for f in frames)])
    for key, bound in dp.get('camera_contract', {}).get('limits', {}).items():
        if key == 'height_range_m':
            if metrics[key][0] < bound[0]-1e-6 or metrics[key][1] > bound[1]+1e-6: errors.append('camera exceeds height range')
        else:
            field = {'path_length_max_m':'path_length_m', 'speed_max_mps':'speed_peak_mps', 'target_scale_ratio_max':'target_scale_ratio'}.get(key, key)
            if metrics[field] is not None and metrics[field] > bound+1e-6: errors.append(f'{key} exceeded: {metrics[field]:.6g} > {bound}')
    if scene is not None:
        for stage in dp.get('camera_contract', {}).get('stages', []):
            indexes = [k for k in range(len(frames)) if stage['u'][0] <= k/max(1, len(frames)-1) <= stage['u'][1]]
            for ref in stage.get('required_visible', []):
                visible = 0
                for k in indexes:
                    xy = project(frames[k], scene.point(qid, ref, t0+k/fps))
                    visible += int(xy is not None and all(0 <= x <= 1 for x in xy))
                frac = visible/max(1, len(indexes)); stages.append(dict(description=stage['description'], ref=ref, frames=len(indexes), inside_fraction=frac))
                if not indexes or frac+1e-9 < stage.get('min_visible_fraction', 1): errors.append(f'stage anchor outside image: {ref} ({visible}/{len(indexes)})')
    return dict(errors=errors, metrics=metrics, stages=stages, scope='numerical_camera_and_anchor_projection_not_occlusion_or_aesthetics')


def propose(original, legacy_function, snapshot_hidden, restore_hidden):
    """Run a legacy proposal in isolation; reject atomic proposals that exceed scope."""
    nd, changes = legacy_function(copy.deepcopy(original))
    denied = adjustment_violations(original, nd) if nd else []
    if denied:
        restore_hidden(snapshot_hidden)
        return None, [], dict(fields=denied, proposal=changes, values={k:nd.get(k) for k in denied})
    return nd, changes, None
