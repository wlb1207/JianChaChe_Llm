"""Native assembly quantity checks for fixed end members identified in the source DWG BOM."""
from pathlib import Path
import hashlib
import json

RULES = Path(__file__).with_name('drawing_bom_rules.json')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_rules():
    return json.loads(RULES.read_bytes())


def check_bom_audit(audit):
    if not isinstance(audit, dict):
        return ['CAD_DRAWING_BOM_EVIDENCE_MISSING']
    rules = load_rules()
    issues = []
    if (audit.get('rules_sha256') != sha(RULES)
            or audit.get('source_sha256') != rules['source_sha256']):
        issues.append('CAD_DRAWING_BOM_REFERENCE_MISMATCH')
    try:
        if sha(rules['source_snapshot']) != rules['source_sha256']:
            issues.append('CAD_DRAWING_BOM_SNAPSHOT_CHANGED')
    except OSError:
        issues.append('CAD_DRAWING_BOM_SNAPSHOT_MISSING')
    checks = {r.get('id'): r for r in audit.get('checks', []) if isinstance(r, dict)}
    for rule in rules['rules']:
        item = checks.get(rule['id'], {})
        groups = item.get('actual_groups', {})
        if (item.get('expected_quantity_per_group') != rule['quantity_per_group']
                or not isinstance(groups, dict) or len(groups) != rule['group_count']
                or any(type(v) is not int or v != rule['quantity_per_group'] for v in groups.values())):
            issues.append('CAD_DRAWING_BOM_QUANTITY_MISMATCH:' + rule['id'])
    if audit.get('status') != 'VERIFIED' and not issues:
        issues.append('CAD_DRAWING_BOM_NOT_VERIFIED')
    return issues


def build_bom_audit(root, records):
    root = Path(root).resolve()
    rules = load_rules()
    checks = []
    for rule in rules['rules']:
        wanted = (root / rule['relative_part']).resolve()
        groups = {}
        members = []
        for row in records:
            if row['suppression_state'] == 0 or Path(row['path']).resolve() != wanted:
                continue
            parent = row['name'].rsplit('/', 1)[0]
            groups[parent] = groups.get(parent, 0) + 1
            members.append(row['name'])
        checks.append({'id': rule['id'], 'expected_quantity_per_group': rule['quantity_per_group'],
                       'actual_groups': groups, 'members': members,
                       'label_handle': rule['label_handle'], 'quantity_handle': rule['quantity_handle']})
    result = {'status': 'VERIFIED', 'rules_sha256': sha(RULES),
              'source_sha256': rules['source_sha256'], 'source_snapshot': rules['source_snapshot'],
              'scope': rules['scope'], 'checks': checks}
    issues = check_bom_audit(result)
    if issues:
        result.update(status='FAILED', issues=issues)
    return result
