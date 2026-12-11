import hashlib
import re
from dataclasses import dataclass


def identifier(value, name):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,79}', value):
        raise ValueError(f'{name}必须是匿名标识')
    return value


def bounded_int(value, name, low=0, high=1000000):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f'{name}超出范围')
    return value


def partition(household, policy):
    household = identifier(household, '家庭')
    salt = identifier(policy['salt'], '分流种子')
    disclosure = bounded_int(policy['disclosure_end'], '披露边界', 0, 10000)
    guided = bounded_int(policy['guided_end'], '引导边界', disclosure, 10000)
    encoded = f'{household}|{salt}'.encode()
    bucket = int.from_bytes(hashlib.sha256(encoded).digest()[:8], 'big') % 10000
    if bucket < disclosure:
        experiment, arm = 'disclosure', 'control'
    elif bucket < guided:
        experiment, arm = 'navigation', 'guided'
    else:
        experiment, arm = 'navigation', 'control'
    return bucket, experiment, arm


@dataclass(frozen=True)
class Window:
    docket: str
    start: int
    end: int
    control_exposed: int
    control_complaints: int
    guided_exposed: int
    guided_complaints: int
    edition: int
    reviewer: str

    @classmethod
    def parse(cls, raw):
        start = bounded_int(raw.get('start'), '起始分钟')
        end = bounded_int(raw.get('end'), '终止分钟', start + 1)
        counts = []
        for arm in ('control', 'guided'):
            exposure = bounded_int(raw.get(f'{arm}_exposed'), '曝光家庭数', 1)
            complaints = bounded_int(raw.get(f'{arm}_complaints'), '投诉家庭数', 0, exposure)
            counts.extend((exposure, complaints))
        if raw.get('verification') != 'deduplicated-households':
            raise ValueError('客服统计须按家庭去重并复核')
        return cls(identifier(raw.get('docket'), '统计单号'), start, end, *counts,
                   bounded_int(raw.get('edition'), '实验版次', 1), identifier(raw.get('reviewer'), '复核员'))

    def decision(self, policy):
        minimum = bounded_int(policy['min_exposed'], '最小曝光样本', 1)
        a, b = self.control_exposed, self.guided_exposed
        c, d = self.control_complaints, self.guided_complaints
        evidence = {'control': [c, a], 'guided': [d, b],
                    'control_bps': 10000*c//a, 'guided_bps': 10000*d//b,
                    'lift_bps': 10000*(d*a-c*b)//(a*b)}
        if min(a, b) < minimum:
            return 'insufficient', evidence
        lift = bounded_int(policy['lift_bps'], '投诉率差阈值', 0, 10000)
        limit = bounded_int(policy['complaint_limit_bps'], '投诉率阈值', 0, 10000)
        exceeded = 10000*d >= limit*b and 10000*(d*a-c*b) >= lift*a*b
        return ('complaint-lift' if exceeded else 'within-limit'), evidence
