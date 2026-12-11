from collections import Counter, OrderedDict, defaultdict
from threading import Lock

from app import feedback, handover, releases
from app.errors import BusinessError, Conflict
from app.jsoncodec import integer, load

# 办结率差须分辨到百万分之一以内，六位小数会把相邻两版的差异舍成零。
RATE_DECIMALS = 9


def _invalid(generation):
    return Conflict("Stored observations failed validation", details={"generation": generation})


def _observed_items(db, generation):
    exposure_items = {}
    rows = db.execute("SELECT id, ids FROM impressions WHERE generation=? ORDER BY id", (generation,))
    for row in rows:
        try:
            items = load(row["ids"])
        except BusinessError as error:
            raise _invalid(generation) from error
        if (not isinstance(items, list)
                or any(not isinstance(item, str) or not item.strip() or len(item) > 1024
                       or any(ord(letter) < 32 for letter in item) for item in items)
                or len(set(items)) != len(items)):
            raise _invalid(generation)
        exposure_items[row["id"]] = set(items)
    return exposure_items


def _response_counts(db, generation, exposures):
    responders = defaultdict(set)
    counts = Counter()
    rows = db.execute(
        "SELECT impression,item,event FROM responses JOIN impressions ON impressions.id=responses.impression "
        "WHERE impressions.generation=? ORDER BY impression,item,event", (generation,))
    for row in rows:
        key, item, event = row["impression"], row["item"], row["event"]
        if event not in feedback.EVENTS or item not in exposures[key]:
            raise _invalid(generation)
        responders[event].add(key)
        counts[event] += 1
    return counts, responders


def _rate(numerator, denominator):
    return round(numerator / denominator, RATE_DECIMALS) if denominator else None


def _summarize(db, release):
    generation = release["generation"]
    exposure_items = _observed_items(db, generation)
    counts, responders = _response_counts(db, generation, exposure_items)
    impressions = len(exposure_items)
    nonempty = {key for key, items in exposure_items.items() if items}
    distinct = len({item for items in exposure_items.values() for item in items})
    summary = {"generation": generation, "impressions": impressions, "events": dict(counts),
               "exposures": sum(map(len, exposure_items.values())),
               "nonempty_impressions": len(nonempty),
               "distinct_exposed_items": distinct,
               "event_impression_rates": {event: _rate(len(responders[event]), len(nonempty))
                                          for event in sorted(feedback.EVENTS)},
               "empty_result_rate": _rate(impressions - len(nonempty), impressions)}
    stats = {"generation": generation, "nonempty": nonempty, "responders": responders}
    return summary, stats


def _delta(current, previous):
    old_rates, new_rates = previous["event_impression_rates"], current["event_impression_rates"]
    return {
        "impressions": current["impressions"] - previous["impressions"],
        "exposures": current["exposures"] - previous["exposures"],
        "events": {event: current["events"].get(event, 0) - previous["events"].get(event, 0)
                   for event in sorted(feedback.EVENTS)},
        "event_impression_rates": {event: (round(new - old_rates[event], RATE_DECIMALS)
                                           if new is not None and old_rates[event] is not None else None)
                                   for event, new in new_rates.items()},
    }


def _compute(db, generation):
    release = releases.get_release(db, generation)
    current, current_stats = _summarize(db, release)
    parent = release["parent"]
    previous = previous_stats = None
    if parent is not None:
        previous, previous_stats = _summarize(db, releases.get_release(db, parent))
    return {**current, "previous": previous,
            "delta": _delta(current, previous) if previous is not None else None,
            "shift_handover": handover.support(previous_stats, current_stats)
            if previous_stats is not None else None}


def _observation_marker(db):
    # 曝光与凭条只增不改，最大 rowid 即观测内容的水位；与计算同事务读取保证一致。
    row = db.execute(
        "SELECT (SELECT MAX(rowid) FROM impressions), (SELECT MAX(rowid) FROM responses)").fetchone()
    return row[0], row[1]


class MeasurementsCache:
    """按观测水位缓存成效查询结果；凭条写入抬高水位即自动失效。"""

    def __init__(self, capacity=64):
        self.capacity = capacity
        self.entries = OrderedDict()
        self.lock = Lock()

    def get(self, key):
        with self.lock:
            try:
                value = self.entries.pop(key)
            except KeyError:
                return None
            self.entries[key] = value
            return value

    def put(self, key, value):
        with self.lock:
            self.entries.pop(key, None)
            self.entries[key] = value
            while len(self.entries) > self.capacity:
                self.entries.popitem(last=False)


def measurements(db, generation, cache=None):
    integer(generation, "generation", 1)
    key = (generation, *_observation_marker(db))
    if cache is not None:
        cached = cache.get(key)
        if cached is not None:
            return cached
    result = _compute(db, generation)
    if cache is not None:
        cache.put(key, result)
    return result
