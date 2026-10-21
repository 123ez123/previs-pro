"""Versioned story-first review policy. Craft counts are observations, never quality proof.

Only explicitly enabled projects change policy. Structural/physical/unknown flags and
explicit project spec quantities remain blocking; visual review is still required.
"""
import json
from pathlib import Path

CRAFT_SUGGESTIONS=frozenset({
 'flat_medium_run','repetitive','speaker_gets_shot','no_offscreen_dialogue',
 'long_static_empty','dp_same_lens_height','dp_all_frontal',
 'emotional_beat_no_cu_pov','peak_not_pushed_closer','scene_no_pov',
 'few_close_shots','no_insert','objective_streak','no_reaction_close',
 'rhythm_flat','uniform_density',
})

def story_first(project):
 path=Path(project)/'agent_contract.json'
 if not path.exists():return False
 contract=json.loads(path.read_text(encoding='utf-8-sig'))
 policy=contract.get('shot_review_policy')
 if policy is None:return False
 if contract.get('version')!=2 or policy!='story_first_v1':
  raise ValueError('unsupported shot_review_policy; require version=2 and story_first_v1')
 return True

def blocking_flags(project,flags):
 modern=story_first(project)
 return [f for f in flags if not f.get('justified') and not (modern and f.get('code') in CRAFT_SUGGESTIONS)]
