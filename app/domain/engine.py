from .cohorts import partition


def evaluate(query, records, policy, context):
    bucket, experiment, intended = partition(query.get('household'), policy)
    topic = query.get('topic')
    if not isinstance(topic, str) or len(topic) > 80:
        raise ValueError('公共话题须为文本')
    if topic != 'membership':
        return {'items': [], 'status': 'out-of-scope'}
    guards = [row for row in records if row.get('kind') == 'guard' and row.get('id') == 'GUARD']
    guard = guards[0] if len(guards) == 1 else {}
    paused = guard.get('paused') is not False
    reason = ('disclosure-exclusive' if experiment == 'disclosure' else
              guard.get('reason') or 'guard-unavailable' if paused else 'cohort')
    probe_end = guard.get('probe_end', 0)
    probing = (paused and intended == 'guided' and type(probe_end) is int and bucket < probe_end
               and guard.get('probe_edition') == policy['edition']
               and guard.get('probe_ticket') is not None)
    if probing:
        reason = 'half-open-probe'
    arm = intended if probing or not paused else 'control'
    entries = [row for row in records if row.get('kind') == 'entry' and row.get('enabled') is True and row.get('arm') == arm]
    if len(entries) != 1 or not isinstance(entries[0].get('route'), list) or not all(isinstance(step, str) for step in entries[0]['route']):
        return {'items': [], 'status': 'desk-required', 'reason': 'entry-invalid'}
    entry = entries[0]
    return {'items':[{'id':entry['id'],'route':entry['route'],'text':entry.get('text','')}],
            'status':'ok','bucket':bucket,'experiment':experiment,'assigned_arm':intended,
            'served_arm':arm,'reason':reason,'guard_version':guard.get('version'), 'edition':policy['edition']}
