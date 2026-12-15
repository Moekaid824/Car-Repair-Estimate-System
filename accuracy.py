"""Phase 4.5: conservative, advisory estimate checks. No external price claims."""
import re
from advanced_ai import text


def valid_vin(vin):
    return isinstance(vin, str) and bool(re.fullmatch(r'[A-HJ-NPR-Z0-9]{17}', vin))


def identity_matches(vehicle, decoded):
    def norm(value):
        return re.sub(r'[^a-z0-9]', '', str(value).lower())
    return all(norm(vehicle['vehicle_'+k]) == norm(decoded[k]) for k in ('year','make','model'))


def clean_accuracy(raw):
    result = {'scope_review': [], 'possible_omissions': [], 'possible_overlaps': []}
    scope = raw.get('scope_review')
    if isinstance(scope, list):
        for row in scope[:40]:
            if not isinstance(row, dict): continue
            component = text(row.get('component'), 160)
            evidence, action = row.get('evidence'), row.get('action')
            if not component or evidence not in ('visible','reported','suspected') or action not in ('repair','replace','inspect'): continue
            result['scope_review'].append({'component':component,'evidence':evidence,'action':'inspect' if evidence=='suspected' else action,'reason':text(row.get('reason'),350)})
    for key in ('possible_omissions','possible_overlaps'):
        if isinstance(raw.get(key), list):
            result[key] = [text(v,350) for v in raw[key][:20] if text(v,350)]
    return result


def clean_photo_identity(raw):
    return {k:text(raw.get(k),350) for k in ('vehicle_observation','identity_warning')}


def review_plan(plan):
    flags=[]
    parts, ops=plan['parts'], plan['operations']
    def normalized(v): return re.sub(r'[^a-z0-9]+',' ',v.lower()).strip()
    for rows,key,label in ((parts,'part_name','part'),(ops,'description','operation')):
        seen=set()
        for row in rows:
            name=normalized(row[key]); sig=(name,row.get('category',''))
            if sig in seen: flags.append(f'Possible duplicate {label}: {row[key]}. Check quantity and labor overlap.')
            seen.add(sig)
    for row in parts:
        if row['part_cost'] <= 0: flags.append(f'Price missing: {row["part_name"]}.')
        if row['part_type']=='Unspecified': flags.append(f'Confirm part classification and fitment: {row["part_name"]}.')
    for row in ops:
        if row['hours'] <= 0: flags.append(f'Labor time missing: {row["description"]}.')
        name=normalized(row['description'])
        if 'scan' in name and ('calibrat' in name or ('pre' in name and 'post' in name)):
            flags.append(f'Separate scan and calibration / pre- and post-scan operations where required: {row["description"]}.')
    paint=sum(o['hours'] for o in ops if o['category']=='Paint')
    materials=sum(o['hours'] for o in ops if o['category']=='Paint materials')
    if paint and not materials: flags.append('Paint labor has no paint materials allowance. Verify billing basis.')
    if materials and not paint: flags.append('Paint materials without paint labor. Verify billing basis.')
    if plan.get('extra_costs') and not plan.get('extra_cost_notes'): flags.append('Itemize extra costs before finalizing.')
    flags.append('Check included operations and component overlap against a licensed labor guide; duplicate matching is not exhaustive.')
    return flags[:80]
