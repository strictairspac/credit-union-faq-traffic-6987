import math
import time
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from threading import Barrier, Thread

from app.domain.contracts import POLICY
from tests.support import CatalogCase, PUBLISHER, VIEWER

SHIFT_POLICY = {**POLICY, "shift": "handover"}


class HandoverTests(CatalogCase):
    def publish_pair(self, previous_receptions=1103, current_receptions=1102):
        old = self.seed()
        staged = self.edit("stage", {"policy": SHIFT_POLICY}, "stage-shift")
        new = self.edit("publish", {"revision": staged["revision"],
                                    "expected_generation": old}, "publish-shift")["generation"]
        with self.catalog.store.transaction(write=True) as db:
            for generation, count, prefix in ((old, previous_receptions, "prev"),
                                              (new, current_receptions, "cur")):
                for index in range(count):
                    db.execute(
                        "INSERT INTO impressions(id,actor,generation,ids) VALUES (?,?,?,?)",
                        (f"{prefix}-{index:05d}", VIEWER.name, generation, '["FAQ-B"]'))
        return old, new

    def receipt(self, impression, event):
        return self.catalog.add_feedback(
            VIEWER, {"impression_id": impression, "item_id": "FAQ-B", "event": event})

    def handover(self, generation):
        return self.catalog.measurements(PUBLISHER, generation)["shift_handover"]

    def staffed_pair(self):
        old, new = self.publish_pair()
        self.receipt("prev-00000", "completed")
        self.receipt("prev-00001", "selected")
        self.receipt("cur-00000", "completed")
        return old, new

    def test_rate_delta_is_exact_and_recommends_previous(self):
        old, new = self.staffed_pair()
        measured = self.catalog.measurements(PUBLISHER, new)
        handover = measured["shift_handover"]
        self.assertEqual(handover["previous"]["receptions"], 1103)
        self.assertEqual(handover["current"]["receptions"], 1102)
        self.assertEqual(handover["previous"]["completed"], 1)
        self.assertEqual(handover["current"]["completed"], 1)
        # 本版比上版高出的办结率差，与实际凭条相差不超过 0.05 个百万分点
        expected = float((Fraction(1, 1102) - Fraction(1, 1103)) * 1_000_000)
        self.assertAlmostEqual(handover["completion_rate_delta_ppm"], expected, delta=0.05)
        self.assertGreater(handover["completion_rate_delta_ppm"], 0)
        # 成效查询原有的办结率差也不再被舍成零
        legacy = measured["delta"]["event_impression_rates"]["completed"]
        self.assertNotEqual(legacy, 0)
        self.assertAlmostEqual(legacy, float(Fraction(1, 1102) - Fraction(1, 1103)), delta=5e-7)
        self.assertEqual(handover["recommendation"], "上版")
        self.assertEqual(handover["scenarios"], {"if_completed": "本版", "if_abandoned": "上版"})

    def test_pending_receipt_visible_then_settled_by_completion(self):
        old, new = self.staffed_pair()
        before = self.handover(new)
        self.assertEqual(before["previous"]["pending"], 1)
        cases = {row["impression"]: row for row in before["previous"]["case_receptions"]}
        self.assertEqual(cases["prev-00001"]["status"], "待回传")
        self.assertIsNone(cases["prev-00001"]["outcome"])
        self.receipt("prev-00001", "completed")
        after = self.handover(new)
        self.assertEqual(after["recommendation"], "本版")
        self.assertEqual(after["previous"]["completed"], 2)
        self.assertEqual(after["previous"]["pending"], 0)
        self.assertEqual(after["previous"]["settled"], 2)
        cases = {row["impression"]: row for row in after["previous"]["case_receptions"]}
        self.assertEqual(cases["prev-00001"]["status"], "已结清")
        self.assertEqual(cases["prev-00001"]["outcome"], "completed")
        # 同一次查询内办结率与结清说明来自同一快照
        prev, cur = after["previous"], after["current"]
        expected = float((Fraction(cur["completed"], cur["receptions"])
                          - Fraction(prev["completed"], prev["receptions"])) * 1_000_000)
        self.assertAlmostEqual(after["completion_rate_delta_ppm"], expected, delta=0.05)

    def test_abandoned_receipt_keeps_support_on_previous(self):
        old, new = self.staffed_pair()
        self.receipt("prev-00001", "rejected")
        handover = self.handover(new)
        self.assertEqual(handover["recommendation"], "上版")
        self.assertEqual(handover["previous"]["completed"], 1)
        self.assertEqual(handover["previous"]["abandoned"], 1)
        self.assertEqual(handover["previous"]["settled"], 2)
        cases = {row["impression"]: row for row in handover["previous"]["case_receptions"]}
        self.assertEqual(cases["prev-00001"]["status"], "已结清")
        self.assertEqual(cases["prev-00001"]["outcome"], "rejected")

    def test_interrupted_retry_does_not_double_count_completion(self):
        old, new = self.staffed_pair()
        first = self.receipt("prev-00001", "completed")
        retry = self.receipt("prev-00001", "completed")
        self.assertTrue(first["recorded"])
        self.assertFalse(retry["recorded"])
        handover = self.handover(new)
        self.assertEqual(handover["previous"]["completed"], 2)
        self.assertEqual(handover["recommendation"], "本版")

    def test_late_receipt_stays_with_original_generation(self):
        old, new = self.staffed_pair()
        self.receipt("prev-00001", "completed")  # 本版在线时回传上版的凭条
        handover = self.handover(new)
        self.assertEqual(handover["previous"]["completed"], 2)
        self.assertEqual(handover["current"]["completed"], 1)
        old_measured = self.catalog.measurements(PUBLISHER, old)
        self.assertEqual(old_measured["events"], {"completed": 2, "selected": 1})
        self.assertIsNone(old_measured["shift_handover"])

    def test_only_calls_with_materials_count_as_receptions(self):
        old, new = self.publish_pair(3, 2)
        with self.catalog.store.transaction(write=True) as db:
            db.execute("INSERT INTO impressions(id,actor,generation,ids) VALUES (?,?,?,?)",
                       ("prev-empty", VIEWER.name, old, "[]"))
        handover = self.handover(new)
        self.assertEqual(handover["previous"]["receptions"], 3)
        self.assertEqual(handover["current"]["receptions"], 2)

    def test_first_release_has_no_handover(self):
        generation = self.seed()
        self.assertIsNone(self.catalog.measurements(PUBLISHER, generation)["shift_handover"])

    def test_no_receptions_defaults_to_current(self):
        old, new = self.publish_pair(0, 0)
        handover = self.handover(new)
        self.assertEqual(handover["recommendation"], "本版")
        self.assertIsNone(handover["completion_rate_delta_ppm"])
        self.assertEqual(handover["previous"]["receptions"], 0)

    def test_repeated_queries_consistent_and_receipt_invalidates(self):
        old, new = self.staffed_pair()
        first = self.handover(new)
        self.assertEqual(first, self.handover(new))
        self.receipt("prev-00001", "completed")
        updated = self.handover(new)
        self.assertEqual(first["previous"]["completed"], 1)
        self.assertEqual(updated["previous"]["completed"], 2)
        self.assertEqual(updated["recommendation"], "本版")

    def test_backfill_never_produces_mixed_snapshots(self):
        old, new = self.publish_pair(60, 60)
        for index in range(20):
            self.receipt(f"prev-{index + 1:05d}", "selected")

        def backfill():
            for index in range(20):
                self.receipt(f"prev-{index + 1:05d}", "completed")

        writer = Thread(target=backfill)
        writer.start()
        for _ in range(40):
            handover = self.handover(new)
            for side in (handover["previous"], handover["current"]):
                self.assertEqual(side["settled"], side["completed"] + side["abandoned"])
                statuses = [row["status"] for row in side["case_receptions"]]
                self.assertEqual(statuses.count("待回传"), side["pending"])
                self.assertEqual(statuses.count("已结清"), side["settled"])
                if side["receptions"]:
                    rate = side["completed"] / side["receptions"] * 1_000_000
                    self.assertAlmostEqual(side["completion_rate_ppm"], rate, delta=0.05)
        writer.join(10)
        self.assertFalse(writer.is_alive())

    def test_eight_desks_p95_latency_stays_within_20ms(self):
        old, new = self.staffed_pair()
        for _ in range(3):
            self.handover(new)  # 暖机：交班前服务台已在查同一对版次
        barrier = Barrier(8)

        def desk(_):
            barrier.wait(timeout=5)
            samples = []
            for _ in range(10):
                start = time.perf_counter()
                self.handover(new)
                samples.append(time.perf_counter() - start)
            return samples

        with ThreadPoolExecutor(max_workers=8) as pool:
            samples = [sample for chunk in pool.map(desk, range(8)) for sample in chunk]
        samples.sort()
        p95 = samples[math.ceil(0.95 * len(samples)) - 1]
        self.assertLessEqual(p95, 0.020)
