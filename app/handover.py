"""交班机动席的版次支援建议。

接待只计查到材料的来电（非空曝光）。办结凭条为 completed，放弃凭条为
rejected；已选好材料（selected）而凭条未到的接待记为待回传，凭条收妥后记
为已结清。建议支援办结率较低的一版；办结率差用精确分数比较，并以百万分点
呈现，与实际接待、办结凭条的误差不超过 0.05 个百万分点。
"""
from fractions import Fraction

PREVIOUS = "上版"
CURRENT = "本版"
PENDING = "待回传"
SETTLED = "已结清"

MAX_CASE_RECEPTIONS = 50


def _ppm(rate):
    """把精确办结率（Fraction）渲染成百万分点，保留四位小数。"""
    if rate is None:
        return None
    return float(Fraction(round(rate * 10_000_000_000), 10_000))


def _recommendation(previous_rate, current_rate):
    """支援办结率较低的一版；某版没有接待或两版持平，默认本版。"""
    if previous_rate is None:
        return CURRENT
    if current_rate is None:
        return PREVIOUS
    return PREVIOUS if previous_rate < current_rate else CURRENT


def _projected_completion(side):
    """假设待回传接待全部办结后的办结率。"""
    if not side["receptions"]:
        return None
    return Fraction(side["completed"] + side["pending"], side["receptions"])


def _case_receptions(selected, completed, abandoned):
    rows = []
    for key in sorted(selected | completed | abandoned):
        if key in completed:
            status, outcome = SETTLED, "completed"
        elif key in abandoned:
            status, outcome = SETTLED, "rejected"
        else:
            status, outcome = PENDING, None
        rows.append({"impression": key, "status": status, "outcome": outcome})
    return rows[:MAX_CASE_RECEPTIONS]


def _side(stats):
    nonempty = stats["nonempty"]
    responders = stats["responders"]
    completed = set(responders.get("completed", ())) & nonempty
    abandoned = set(responders.get("rejected", ())) & nonempty
    selected = set(responders.get("selected", ())) & nonempty
    settled = completed | abandoned
    pending = selected - settled
    receptions = len(nonempty)
    rate = Fraction(len(completed), receptions) if receptions else None
    return {"receptions": receptions, "completed": len(completed),
            "abandoned": len(abandoned), "settled": len(settled), "pending": len(pending),
            "rate": rate, "cases": _case_receptions(selected, completed, abandoned)}


def _public_side(generation, side):
    return {"generation": generation, "receptions": side["receptions"],
            "completed": side["completed"], "abandoned": side["abandoned"],
            "settled": side["settled"], "pending": side["pending"],
            "completion_rate_ppm": _ppm(side["rate"]),
            "case_receptions": side["cases"]}


def support(previous_stats, current_stats):
    """在同一事务快照上比较上版与本版，给出机动席支援建议。"""
    previous, current = _side(previous_stats), _side(current_stats)
    prev_rate, cur_rate = previous["rate"], current["rate"]
    delta = None
    if prev_rate is not None and cur_rate is not None:
        delta = _ppm(cur_rate - prev_rate)
    return {"previous": _public_side(previous_stats["generation"], previous),
            "current": _public_side(current_stats["generation"], current),
            "completion_rate_delta_ppm": delta,
            "recommendation": _recommendation(prev_rate, cur_rate),
            "scenarios": {"if_completed": _recommendation(_projected_completion(previous),
                                                          _projected_completion(current)),
                          "if_abandoned": _recommendation(prev_rate, cur_rate)}}
