"""Phase 4.6: bounded evidence, conservative quality checks and local references."""
import re
from advanced_ai import text

COMPONENTS = {
 'hood':'Hood', 'hood_hardware':'Hood hinges / latch', 'front_bumper':'Front bumper cover / fascia',
 'front_grille':'Front grille', 'front_trim':'Front bumper trim / lower grilles', 'front_absorber':'Front absorber',
 'front_reinforcement':'Front reinforcement', 'front_mounts':'Front bumper / lamp brackets and clips',
 'left_headlight':'Left headlight', 'right_headlight':'Right headlight', 'front_aux_lamps':'Front auxiliary lamps',
 'left_fender':'Left front fender', 'right_fender':'Right front fender', 'left_liner':'Left wheel liner', 'right_liner':'Right wheel liner',
 'left_mirror':'Left mirror', 'right_mirror':'Right mirror', 'left_front_door':'Left front door', 'right_front_door':'Right front door',
 'left_rear_door':'Left rear door', 'right_rear_door':'Right rear door', 'left_quarter':'Left quarter panel', 'right_quarter':'Right quarter panel',
 'left_rocker':'Left rocker / running board', 'right_rocker':'Right rocker / running board', 'glass':'Glass / roof',
 'rear_bumper':'Rear bumper / mounts', 'rear_lamps':'Rear lamps', 'rear_gate':'Trunk / liftgate',
 'wheels':'Wheels / tires', 'panel_gaps':'Panel gaps', 'rails':'Frame rails / structural members', 'aprons':'Aprons / inner panels',
 'core_support':'Core support', 'cooling':'Cooling / A/C components', 'suspension':'Suspension / steering',
 'adas':'ADAS sensors / cameras', 'wiring':'Wiring / connectors', 'restraints':'Restraints / airbags', 'other':'Other reported component'
}
PHOTO_STATUSES = ('visible damage','no apparent damage','inspection required','not visible')
NOTE_STATUSES = ('visible damage','reported damage','inspection required','not mentioned')
TIME_SOURCES = ('Manual / unverified','Gemini estimate','Database reference','Documented labor time','Prior documented time')

def clean_checklist(raw, photo=False):
    allowed=PHOTO_STATUSES if photo else NOTE_STATUSES
    default='not visible' if photo else 'not mentioned'
    entries={}
    if isinstance(raw,list):
        for row in raw[:100]:
            if not isinstance(row,dict): continue
            key=row.get('id'); status=row.get('status')
            if not isinstance(key,str) or key not in COMPONENTS or status not in allowed: continue
            evidence=text(row.get('evidence'),240)
            if status in ('visible damage','reported damage','inspection required') and not evidence: continue
            # Conflicting duplicate results need inspection rather than a confident conclusion.
            if key in entries and entries[key]['status']!=status:
                status='inspection required'; evidence='Conflicting AI findings; inspect manually.'
            entries[key]={'id':key,'component':COMPONENTS[key],'status':status,'evidence':evidence}
    return [entries.get(k,{'id':k,'component':v,'status':default,'evidence':'Not assessed by model.'}) for k,v in COMPONENTS.items()]

def norm(value):
    return re.sub(r'[^a-z0-9]+',' ',str(value).lower()).strip()

def compact_checklist(rows):
    return [r for r in rows if r['status'] in ('visible damage','reported damage','inspection required')]

def attach_component_ids(plan, raw):
    for group,key in (('parts','part_name'),('operations','description')):
        for row in plan[group]:
            matches=[r for r in raw.get(group,[]) if isinstance(r,dict) and r.get(key)==row[key]]
            cid=matches[0].get('component_id') if len(matches)==1 else None
            row['component_id']=cid if isinstance(cid,str) and cid in COMPONENTS else ''
            if group=='operations': row['time_source']='Gemini estimate'; row['time_reference']=''
    return plan

def reconcile_scope(plan, checklist):
    flags=[]
    status={r['id']:r['status'] for r in checklist}
    for group,key in (('parts','part_name'),('operations','description')):
        for row in plan[group]:
            cid=row.get('component_id','')
            directions = _side_words(row[key])
            if ((cid.startswith('left_') and directions == {'right'}) or (cid.startswith('right_') and directions == {'left'})):
                row['excluded']=True
                flags.append(f"Side conflict, unchecked: {row[key]}. Component ID and line wording disagree; verify actual vehicle side.")
            elif cid and status.get(cid) in ('inspection required','not mentioned'):
                row['excluded']=True
                flags.append(f"Unconfirmed scope, unchecked: {row[key]}. Confirm separately before charging.")
            elif not cid:
                row['excluded']=True
                flags.append(f"No component link, unchecked: {row[key]}. Verify scope manually.")
    covered={r.get('component_id') for g in ('parts','operations') for r in plan[g] if not r.get('excluded')}
    for row in checklist:
        if row['status'] in ('visible damage','reported damage') and row['id'] not in covered:
            flags.append(f"Damage finding has no selected repair line: {row['component']}. Evaluate repair, replacement or inspection; do not automatically bill.")
    return flags

def clean_quality(raw):
    if not isinstance(raw,dict) or not isinstance(raw.get('findings'),list): raise ValueError('Missing QC findings')
    findings=[]
    for row in raw['findings'][:35]:
        if not isinstance(row,dict): continue
        issue=text(row.get('issue'),350); action=text(row.get('action'),350)
        if issue and action: findings.append({'issue':issue,'action':action})
    return findings

def apply_history(conn, plan, vin, vehicle):
    """Only exact VIN + identity + line description + category/quantity matches.
    Historical quotes/times are never promoted to current verified sources."""
    params=(vin,vehicle['vehicle_year'],vehicle['vehicle_make'],vehicle['vehicle_model'])
    where='UPPER(e.snapshot_vin)=? AND e.snapshot_year=? AND LOWER(e.snapshot_make)=LOWER(?) AND LOWER(e.snapshot_model)=LOWER(?)'
    parts=conn.execute(f'''SELECT p.*,e.id AS old_estimate FROM parts p JOIN estimates e ON p.estimate_id=e.id JOIN vehicles v ON e.vehicle_id=v.id WHERE {where} AND p.price_source='Supplier quote' AND p.part_cost>0 AND p.supplier<>'' AND p.quote_reference<>'' ORDER BY e.id DESC,p.id DESC''',params).fetchall()
    ops=conn.execute(f'''SELECT o.*,e.id AS old_estimate FROM labor_operations o JOIN estimates e ON o.estimate_id=e.id JOIN vehicles v ON e.vehicle_id=v.id WHERE {where} AND o.time_source='Documented labor time' AND o.hours>0 AND o.time_reference<>'' ORDER BY e.id DESC,o.id DESC''',params).fetchall()
    reused=[]
    for p in plan['parts']:
        if p.get('excluded') or p['part_type']=='Unspecified': continue
        match=next((r for r in parts if norm(r['part_name'])==norm(p['part_name']) and r['part_type']==p['part_type'] and r['quantity']==p['quantity']),None)
        if match:
            p.update(part_cost=match['part_cost'],price_source='Prior supplier quote',part_number=match['part_number'],supplier=match['supplier'],quote_reference=match['quote_reference'])
            reused.append(f"{p['part_name']}: prior quote from estimate #{match['old_estimate']}; reconfirm price and fitment.")
    for o in plan['operations']:
        if o.get('excluded'): continue
        match=next((r for r in ops if norm(r['description'])==norm(o['description']) and r['category']==o['category']),None)
        if match:
            o.update(hours=match['hours'],time_source='Prior documented time',time_reference=match['time_reference'])
            reused.append(f"{o['description']}: prior documented time from estimate #{match['old_estimate']}; verify applicability.")
    return reused


# Observed photo region: corner choices retain the same lateral safeguards as side views.
# Centered end views do not establish a single lateral side; both may be visible.
PHOTO_LOCATIONS = {
    'front_left': ('left', 'Front-left corner (vehicle driver side in the US). Prioritize front and left-front components.'),
    'front_center': ('both', 'Front middle / centered front view. Prioritize the hood, grille, front bumper and lighting. The front view may show both sides; label a side only when the orientation and evidence are clear.'),
    'front_right': ('right', 'Front-right corner (vehicle passenger side in the US). Prioritize front and right-front components.'),
    'rear_left': ('left', 'Rear-left corner (vehicle driver side in the US). Prioritize the left rear quarter panel, rear lamps, bumper, trunk/liftgate, fuel door, rear glass, wheel opening and adjacent gaps.'),
    'rear_center': ('both', 'Rear middle / centered rear view. Prioritize the rear bumper, trunk/liftgate, rear body panel, rear lamps, rear glass and mounts. Both sides may be visible; label a side only when orientation and evidence are clear.'),
    'rear_right': ('right', 'Rear-right corner (vehicle passenger side in the US). Prioritize the right rear quarter panel, rear lamps, bumper, trunk/liftgate, rear glass, wheel opening and adjacent gaps.'),
    'left': ('left', 'Vehicle left / driver side (US).'),
    'right': ('right', 'Vehicle right / passenger side (US).'),
    'both': ('both', 'Both vehicle sides or multiple confirmed regions.'),
    'unknown': ('unknown', 'Unknown orientation; use side-neutral visible findings only.'),
}

# Phase 4.6.1: do not let an image-viewer left/right reversal silently enter repair notes.
def _side_words(value):
    value = str(value or '').lower()
    # Vehicle direction words only; avoid matching 'left' as a verb where possible.
    result = set()
    if re.search(r"\b(?:left(?:[- ](?:front|rear|side|hand|headlight|tail[- ]?light|tail[- ]?lamp|fender|mirror|door|wheel|liner|bumper|lamp|quarter|rocker|suspension|hood|section|quadrant|edge|area|rail|apron|fuel[- ]?(?:door|filler)|trunk|liftgate|exhaust))|(?:front|rear)[- ]left|driver(?:['’]s|[- ]side| side))\b", value): result.add('left')
    if re.search(r"\b(?:right(?:[- ](?:front|rear|side|hand|headlight|tail[- ]?light|tail[- ]?lamp|fender|mirror|door|wheel|liner|bumper|lamp|quarter|rocker|suspension|hood|section|quadrant|edge|area|rail|apron|fuel[- ]?(?:door|filler)|trunk|liftgate|exhaust))|(?:front|rear)[- ]right|passenger(?:['’]s|[- ]side| side))\b", value): result.add('right')
    return result


def description_side_conflicts(original, revised):
    # Conservative: reject a rewrite that introduces or removes directional evidence.
    return _side_words(original) != _side_words(revised)


def photo_side_conflicts(analysis, side):
    anchor = PHOTO_LOCATIONS.get(side, ('unknown', ''))[0]
    if anchor == 'both': return []
    prohibited = {'left','right'} - ({anchor} if anchor in ('left','right') else set())
    conflicts = []
    for row in analysis.get('components', []):
        if row.get('status') != 'visible damage': continue
        cid = row.get('id','')
        directions = _side_words(row.get('evidence',''))
        if cid.startswith('left_'): directions.add('left')
        if cid.startswith('right_'): directions.add('right')
        if directions & prohibited: conflicts.append(row.get('component',cid))
    for line in analysis.get('visible_damage', []) + [analysis.get('description','')]:
        if _side_words(line) & prohibited:
            conflicts.append('Visible damage description contains an unconfirmed side')
    return list(dict.fromkeys(conflicts))
