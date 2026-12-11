from dataclasses import asdict
from .cohorts import Window, bounded_int, identifier


def apply(command, payload, records, policy, context):
    guards = [row for row in records if row.get('id') == 'GUARD' and row.get('kind') == 'guard']
    if len(guards) != 1:
        raise ValueError('流量守护记录缺失')
    guard = guards[0]
    if type(payload.get('guard_version')) is not int or payload['guard_version'] != guard['version']:
        raise ValueError('流量守护已变更')
    windows = guard['windows']
    if command == 'verify_window':
        window = Window.parse(payload)
        if window.edition != policy['edition']:
            raise ValueError('统计窗口的实验版次不一致')
        if any(row['docket'] == window.docket for row in windows):
            raise ValueError('统计单已登记')
        if any(row['edition'] == window.edition and window.start < row['end'] and row['start'] < window.end for row in windows):
            raise ValueError('统计窗口重叠')
        previous = [row for row in windows if row['edition'] == window.edition]
        if previous and window.start < max(row['end'] for row in previous):
            raise ValueError('统计须按窗口顺序登记')
        if guard['paused'] and (not guard.get('probe_ticket') or
                payload.get('probe_ticket') != guard['probe_ticket'] or
                guard.get('probe_edition') != window.edition):
            raise ValueError('熔断后的统计须绑定限量试开凭证')
        decision, evidence = window.decision(policy)
        paused = guard['paused'] or decision == 'complaint-lift'
        entry = {**asdict(window), 'decision': decision, 'probe_ticket':guard.get('probe_ticket'), **evidence}
        updated = {**guard,'version':guard['version']+1,'paused':paused,
                   'reason':'complaint-lift' if paused else '', 'windows':[*windows,entry]}
        if guard['paused'] and decision != 'insufficient':
            updated.update(probe_end=0, probe_ticket=None,
                           probe_passed=window.docket if decision == 'within-limit' else None)
        elif decision == 'complaint-lift':
            updated.update(probe_end=0,probe_ticket=None,probe_passed=None)
        return {'changes':[updated], 'response':{'paused':paused,'decision':decision,'statistics':evidence}}
    if command == 'start_probe':
        if not guard['paused'] or guard.get('probe_ticket'):
            raise ValueError('仅可对已熔断且暂无试开的实验登记探针')
        width = bounded_int(payload.get('bucket_count'), '半开家庭桶数', 1, 500)
        end = policy['disclosure_end'] + width
        if end > policy['guided_end']:
            raise ValueError('试开桶超出原引导组范围')
        ticket = identifier(payload.get('ticket'), '整改凭证')
        if any(row.get('probe_ticket') == ticket for row in windows):
            raise ValueError('整改凭证不能重用')
        updated = {**guard,'version':guard['version']+1,'probe_ticket':ticket,
                   'probe_end':end,'probe_edition':policy['edition'],'probe_passed':None}
        return {'changes':[updated], 'response':{'paused':True,'probe_end':end,'ticket':ticket}}
    if command == 'resume_guidance':
        ticket = identifier(payload.get('ticket'), '复核单号')
        if not guard['paused'] or not windows or windows[-1]['decision'] != 'within-limit':
            raise ValueError('最近复核窗口尚不支持恢复')
        if (windows[-1]['edition'] != policy['edition'] or payload.get('window') != windows[-1]['docket']
                or guard.get('probe_passed') != windows[-1]['docket']):
            raise ValueError('须引用当前实验的最新复核窗口')
        updated = {**guard,'version':guard['version']+1,'paused':False,'reason':'','resume_ticket':ticket,'probe_passed':None}
        return {'changes':[updated], 'response':{'paused':False,'ticket':ticket}}
    raise ValueError('未知流量操作')
