"""Pin a portal subject to a registered member, independently of later name changes."""
import json
import re

from .core import child, locked, now, read_text, write_json
from .members import name_key, registered_members


def resolve(cfg, identity):
    if not identity or not re.fullmatch(r'[0-9a-f]{64}', identity.get('subject', '')):
        return None
    subject = identity['subject']
    members = {m['id']: m for m in registered_members(cfg)}
    path = child(cfg['roots']['state'], 'member-subjects.json')
    with locked(cfg, 'member-subjects'):
        try:
            state = json.loads(read_text(path, 500_000))
        except FileNotFoundError:
            state = {'schema_version': 1, 'bindings': {}}
        bindings = state['bindings']
        configured = cfg.get('member_reports', {}).get('subject_bindings', {})
        if subject in configured:
            return members.get(configured[subject])
        if subject in bindings:
            return members.get(bindings[subject]['member_id'])
        # This is the existing trusted portal name check, used only for the initial pin.
        # Never use the member_id supplied by the browser to choose an identity.
        name = name_key(identity.get('name', ''))
        matches = [m for m in members.values() if name and name_key(m['name']) == name]
        if len(matches) != 1:
            return None
        uid = matches[0]['id']
        if any(b['member_id'] == uid for b in bindings.values()) or uid in configured.values():
            return None
        bindings[subject] = {'member_id': uid, 'bound_at': now(cfg).isoformat(),
                             'basis': 'trusted_portal_unique_name'}
        write_json(path, state)
        return matches[0]
