from unittest import TestCase
from app.domain.contracts import RECORDS, POLICY
from app.domain.cohorts import partition
from app.domain.engine import evaluate
from app.domain.workflow import apply

CTX = {'actor':'demo-viewer','role':'viewer','generation':1,'revision':1}
QUERY = {'household':'household-1','topic':'membership'}
WINDOW = {'guard_version':1,'docket':'week-13','start':0,'end':10080,'control_exposed':100,'control_complaints':1,'guided_exposed':100,'guided_complaints':12,'edition':1,'reviewer':'desk-7','verification':'deduplicated-households'}


class GuardTests(TestCase):
    def result(self, query=QUERY, rows=RECORDS):
        return evaluate(query, rows, POLICY, CTX)

    def test_live_change_recomputes_result(self):
        change = apply('verify_window', WINDOW, RECORDS, POLICY, CTX)
        self.assertEqual(self.result()['items'][0]['id'], 'FAQ-B')
        self.assertEqual(self.result(rows=[*RECORDS[:2], *change['changes']])['items'][0]['id'], 'FAQ-A')
        self.assertEqual(change['response']['statistics']['lift_bps'], 1100)

    def test_stable_household_assignment(self):
        self.assertEqual(partition('household-1', POLICY), partition('household-1', dict(POLICY)))
        self.assertEqual(self.result()['assigned_arm'], 'guided')

    def test_disclosure_excludes_navigation(self):
        key = next(f'disclosure-{i}' for i in range(100) if partition(f'disclosure-{i}', POLICY)[1]=='disclosure')
        result = self.result(dict(QUERY, household=key))
        self.assertEqual(result['served_arm'], 'control')
        self.assertEqual(result['reason'], 'disclosure-exclusive')

    def test_low_sample_does_not_trip(self):
        result = apply('verify_window', dict(WINDOW,guided_exposed=12), RECORDS, POLICY, CTX)
        self.assertEqual(result['response']['decision'], 'insufficient')
        self.assertFalse(result['response']['paused'])

    def test_reject_complaints_above_denominator(self):
        with self.assertRaises(ValueError):
            apply('verify_window', dict(WINDOW, guided_complaints=101), RECORDS, POLICY, CTX)

    def test_no_overlap_or_replay(self):
        guard = apply('verify_window', WINDOW, RECORDS, POLICY, CTX)['changes'][0]
        for docket in ('week-13','next'):
            with self.assertRaises(ValueError):
                apply('verify_window', dict(WINDOW, guard_version=2, docket=docket), [guard], POLICY, CTX)

    def test_resume_requires_clean_window(self):
        guard = apply('verify_window', WINDOW, RECORDS, POLICY, CTX)['changes'][0]
        with self.assertRaises(ValueError):
            apply('resume_guidance', {'guard_version':2,'ticket':'ok','window':'week-13'}, [guard], POLICY, CTX)
        probe = apply('start_probe', {'guard_version':2,'bucket_count':500,'ticket':'fix-17'}, [guard], POLICY, CTX)['changes'][0]
        probe_household = next(f'sample-{i}' for i in range(400) if 2000<=partition(f'sample-{i}',POLICY)[0]<2500)
        query = dict(QUERY,household=probe_household)
        self.assertEqual(self.result(query,[*RECORDS[:2],probe])['reason'],'half-open-probe')
        self.assertEqual(self.result(rows=[*RECORDS[:2],probe])['served_arm'],'control')
        with self.assertRaises(ValueError):
            apply('verify_window',dict(WINDOW,guard_version=3,docket='next',start=10080,end=20160,guided_complaints=1), [probe], POLICY, CTX)
        clean = apply('verify_window', dict(WINDOW,guard_version=3,docket='next',start=10080,end=20160,guided_complaints=1,probe_ticket='fix-17'), [probe], POLICY, CTX)['changes'][0]
        resumed = apply('resume_guidance', {'guard_version':4,'ticket':'ok','window':'next'}, [clean], POLICY, CTX)
        self.assertFalse(resumed['response']['paused'])

    def test_missing_guard_defaults_to_control(self):
        self.assertEqual(self.result(rows=RECORDS[:2])['items'][0]['id'], 'FAQ-A')

    def test_scope_and_dirty_identifier(self):
        self.assertEqual(self.result(dict(QUERY,topic='loan-price'))['items'], [])
        with self.assertRaises(ValueError):
            self.result(dict(QUERY,household=True))
