"""Build my summer (LOGIC_JS in pipeline/camps.py), tested on the real camp list
with made up families. Every plan the builder returns goes through
tests/camp_build_check.py, an independent checker that shares no code with it.

    python -m unittest tests.test_camp_build
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pipeline import camps  # noqa: E402
import camp_build_check as check  # noqa: E402

DATA = camps.load_camps(os.path.join(ROOT, 'data', 'phoenixville', 'camps.json'))
ALL = list(range(DATA['grid_weeks']))
NEAR_TOWNS = ['Phoenixville', 'Spring City', 'Eagleville', 'West Norriton']


def req(kids, weeks=ALL, day='full', budget=None, miles=None, towns=None, together=False, cap=None):
    return {'kids': kids, 'weeks': weeks, 'day': day, 'budget': budget, 'miles': miles,
            'towns': towns, 'together': together, 'cap': cap}


def mondays(*indexes):
    grid = check.grid_mondays(DATA)
    return [grid[i] for i in indexes]


# Made up families only. Each: name, request, the parent's own picks, what should happen.
FAMILIES = [
    ('one child, every week, no limits', req([8]), {}, 'fits'),
    ('two children, budget and a drive limit', req([6, 9], budget=9000, miles=12), {}, 'fits'),
    ('two children kept together on a tight budget', req([4, 10], budget=4000, miles=5, together=True), {}, 'partly'),
    ('three children together, eight miles', req([5, 8, 11], budget=9000, miles=8, together=True), {}, 'fits'),
    ('four children, either day, together', req([3, 6, 9, 12], day='either', together=True), {}, 'partly'),
    ('half day near home, two weeks at most per camp', req([5, 7], weeks=list(range(2, 9)), day='half',
                                                          towns=['Phoenixville'], cap=2), {}, 'partly'),
    ('the season total is small', req([8], budget=300), {}, 'partly'),
    ('a whole session camp is the cheap way', req([6], weeks=list(range(1, 8)), budget=1000, towns=NEAR_TOWNS), {}, 'fits'),
    ('only a camp sold in two week blocks takes a 3 year old late in summer', req([3], weeks=[8, 9]), {}, 'fits'),
    ('that camp for one week only', req([3], weeks=[9]), {}, 'none'),
    ('too old for anything near', req([17], weeks=[0, 4, 10], miles=3), {}, 'none'),
    ('no camp takes a 3 year old the last week', req([3], weeks=[10]), {}, 'none'),
    ('own picks stay put', req([7, 11], budget=7000),
     {'camp-black-rock': mondays(0), 'phoenixville-ymca': mondays(3, 4)}, 'fits'),
    ('own pick no child can use', req([15], weeks=[8, 9]), {'ultimate-warrior': mondays(9)}, 'fits'),
    ('own picks already over budget', req([8], weeks=[0, 1, 2, 3, 4], budget=500),
     {'hideaway-day-camp': mondays(1, 2, 3)}, 'partly'),
    ('siblings at one camp with a per camp limit', req([6, 9], weeks=list(range(1, 9)), together=True, cap=3,
                                                       budget=6000, miles=8), {}, 'fits'),
]

# For the exact comparison: no hand picks, no siblings rule, no per camp limit, and no camp
# sold in blocks of weeks within reach (the oracle does not model those).
ORACLE = [
    ('one child within four miles', req([8], miles=4)),
    ('two children, budget, within four miles', req([6, 9], budget=5000, miles=4)),
    ('two children, half day or full, small budget', req([5, 10], weeks=list(range(1, 9)), day='either', budget=3000, miles=4)),
    ('whole sessions in reach, one child', req([7], weeks=list(range(1, 8)), budget=900, towns=NEAR_TOWNS)),
    ('whole sessions in reach, three children', req([5, 8, 11], budget=8000, towns=NEAR_TOWNS)),
    ('no budget, a 3 and a 12 year old, either day', req([3, 12], day='either',
                                                        towns=['Phoenixville', 'Collegeville', 'Chesterbrook', 'Devon'])),
]

HARNESS = r"""
var D = __D__, CASES = __CASES__, out = [];
CASES.forEach(function(c){
  var t0 = Date.now(), res = buildSummer(D, c.req, c.hand), ex = c.explain ? explain(D, c.req, c.hand, res, 60) : [];
  var item = {name: c.name, res: res, ex: ex, ms: Date.now() - t0, tries: []};
  ex.forEach(function(x){
    x.tries.forEach(function(t){
      var r2 = buildSummer(D, withChange(c.req, t.ch), c.hand);
      item.tries.push({k: x.k, w: x.w, label: t.label, req: withChange(c.req, t.ch), res: r2});
    });
  });
  out.push(item);
});
console.log(JSON.stringify(out));
"""


def run_cases(cases):
    node = shutil.which('node')
    if not node:
        raise unittest.SkipTest('node not installed')
    d = camps.client_data(DATA)
    js = camps.LOGIC_JS + HARNESS.replace('__D__', json.dumps(d)).replace('__CASES__', json.dumps(cases))
    tmp = tempfile.mkdtemp()
    try:
        path = os.path.join(tmp, 'build.js')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(js)
        run = subprocess.run([node, path], capture_output=True, text=True, timeout=300)
        if run.returncode != 0:
            raise AssertionError(run.stderr)
        return json.loads(run.stdout)
    finally:
        shutil.rmtree(tmp)


class Families(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cases = [{'name': n, 'req': r, 'hand': h, 'explain': True} for n, r, h, _ in FAMILIES]
        cls.out = {o['name']: o for o in run_cases(cases)}

    def test_every_plan_passes_the_checker(self):
        for name, r, hand, _ in FAMILIES:
            res = self.out[name]['res']
            self.assertEqual(check.check(DATA, r, hand, res), [], name)

    def test_the_search_finishes(self):
        for name, *_ in FAMILIES:
            self.assertTrue(self.out[name]['res']['exact'], name)

    def test_fits_partly_fits_and_cannot_fit(self):
        for name, r, hand, expect in FAMILIES:
            res = self.out[name]['res']
            if expect == 'fits':
                self.assertEqual(res['filled'], res['slots'], name)
            elif expect == 'partly':
                self.assertTrue(0 < res['filled'] < res['slots'] or res['floating'] or res['handCost'],
                                (name, res['filled'], res['slots']))
                self.assertLess(res['filled'], res['slots'], name)
            else:
                self.assertEqual(res['filled'], 0, name)

    def test_every_open_week_says_why(self):
        for name, r, hand, _ in FAMILIES:
            o = self.out[name]
            opened = {(k, w) for k in range(len(r['kids'])) for w in r['weeks'] if o['res']['plan'][k][w] is None}
            explained = {(x['k'], x['w']) for x in o['ex']}
            self.assertEqual(opened, explained, name)
            for x in o['ex']:
                self.assertTrue(x['why'], (name, x))

    def test_every_change_offered_fills_the_week_it_names(self):
        tried = 0
        for name, r, hand, _ in FAMILIES:
            base = self.out[name]['res']
            for t in self.out[name]['tries']:
                tried += 1
                self.assertIsNotNone(t['res']['plan'][t['k']][t['w']], (name, t['label']))
                self.assertGreaterEqual(t['res']['filled'], base['filled'], (name, t['label']))
                self.assertEqual(check.check(DATA, t['req'], hand, t['res']), [], (name, t['label']))
        self.assertGreater(tried, 10)

    def test_facts_named_as_reasons_are_true(self):
        for name, r, hand, _ in FAMILIES:
            for x in self.out[name]['ex']:
                age, w = r['kids'][x['k']], x['w']
                takers = [c for c in DATA['camps'] if check.ages_for(c, None) is not None
                          and w in check.weeks_run(c, DATA)
                          and any(check.offers(c, d) and check.takes(c, d, age) for d in ('full', 'half'))]
                for line in x['why']:
                    if line.startswith('No camp on the grid'):
                        self.assertEqual(takers, [], (name, line))
                    if 'sell whole sessions or blocks' in line:
                        self.assertTrue(takers and all(c.get('whole_session') or (c.get('min_weeks') or 1) > 1
                                                       for c in takers), (name, line))

    def test_specific_answers(self):
        o = self.out
        # Weeks the parent picked stay, and the build works around them.
        own = o['own picks stay put']['res']
        self.assertEqual(own['plan'][0][0], {'id': 'camp-black-rock', 'day': 'full', 'hand': True})
        # A pick that takes none of the ages entered floats: kept, costed, given to nobody.
        self.assertEqual(o['own pick no child can use']['res']['floating'],
                         [{'id': 'ultimate-warrior', 'iso': mondays(9)[0]}])
        # Picks already over the budget: nothing priced is added, and the reason says so.
        over = o['own picks already over budget']
        self.assertEqual([b for b in over['res']['built']], [])
        self.assertTrue(any('Your own picks already come to more than the budget.' in ' '.join(x['why'])
                            for x in over['ex']))
        # The whole summer camp is the cheapest way to cover weeks 2 to 8 for a 6 year old.
        whole = o['a whole session camp is the cheap way']['res']
        self.assertEqual({c['id'] for c in whole['plan'][0] if c}, {'west-norriton-day-camp'})
        # A camp sold in two week blocks is used for two weeks, never one.
        block = o['only a camp sold in two week blocks takes a 3 year old late in summer']['res']
        self.assertEqual([c['id'] if c else None for c in block['plan'][0][8:10]], ['esf-montgomery-school'] * 2)
        one = o['that camp for one week only']
        self.assertEqual(one['res']['built'], [])
        self.assertIn('sell whole sessions or blocks', ' '.join(one['ex'][0]['why']))
        last = o['no camp takes a 3 year old the last week']
        self.assertEqual(last['ex'][0]['why'], ['No camp on the grid that posts its ages takes a 3 year old that week.'])
        # A too small budget offers the extra that fills the week.
        small = o['the season total is small']
        self.assertTrue(any(t['label'].endswith('more covers it') for t in small['tries']))
        # The 8 camps with no dates and the camps with no ages posted are never placed.
        used = {c['id'] for name in o for row in o[name]['res']['plan'] for c in row if c and not c['hand']}
        left_out = {c['id'] for c in DATA['camps'] if c.get('weeks_year') is None or check.ages_for(c, None) is None}
        self.assertEqual(used & left_out, set())

    def test_quick_enough_for_a_phone(self):
        # Build plus every reason, on this machine; a phone is slower, so leave a wide margin.
        for name, *_ in FAMILIES:
            self.assertLess(self.out[name]['ms'], 1500, name)


class BestPossible(unittest.TestCase):
    def test_no_plan_could_fill_more_or_cost_less(self):
        cases = [{'name': n, 'req': r, 'hand': {}, 'explain': False} for n, r in ORACLE]
        out = {o['name']: o for o in run_cases(cases)}
        for name, r in ORACLE:
            res = out[name]['res']
            self.assertEqual(check.check(DATA, r, {}, res), [], name)
            best = check.best_possible(DATA, r)
            self.assertEqual((res['filled'], res['unpriced'], res['cost']),
                             (best['filled'], best['unpriced'], best['cost']), name)


class CheckerCatchesBadPlans(unittest.TestCase):
    """The checker has to fail plans that break the rules, or it proves nothing."""

    @classmethod
    def setUpClass(cls):
        cls.r = req([7, 10], weeks=list(range(0, 6)), budget=4000, miles=5)
        cls.hand = {'camp-black-rock': mondays(0)}
        cls.res = run_cases([{'name': 'x', 'req': cls.r, 'hand': cls.hand, 'explain': False}])[0]['res']

    def bad(self, change):
        res = json.loads(json.dumps(self.res))
        change(res)
        return check.check(DATA, self.r, self.hand, res)

    def test_good_plan_passes(self):
        self.assertEqual(check.check(DATA, self.r, self.hand, self.res), [])

    def test_bad_plans_fail(self):
        def first_built(res):
            for k, row in enumerate(res['plan']):
                for w, cell in enumerate(row):
                    if cell and not cell['hand']:
                        return k, w, cell
        def wrong_week(res):
            k, w, cell = first_built(res)
            cell['id'] = 'ultimate-warrior'   # runs only Aug 16
            for b in res['built']:
                if b['k'] == k and b['iso'] == check.grid_mondays(DATA)[w]:
                    b['id'] = 'ultimate-warrior'
        def too_far(res):
            k, w, cell = first_built(res)
            cell['id'] = 'camp-umly'          # 5.4 miles
            for b in res['built']:
                if b['k'] == k and b['iso'] == check.grid_mondays(DATA)[w]:
                    b['id'] = 'camp-umly'
        def drop_hand(res):
            res['picks'].pop('camp-black-rock', None)
        def cheaper(res):
            res['cost'] -= 1
        def same_child_twice(res):
            k, w, cell = first_built(res)
            res['plan'][1 - k][w] = None
            res['plan'][k][w] = dict(cell, id='phoenixville-ymca')
        for change in (wrong_week, too_far, drop_hand, cheaper, same_child_twice):
            self.assertNotEqual(self.bad(change), [], change.__name__)
        tight = dict(self.r, budget=100)
        self.assertNotEqual(check.check(DATA, tight, self.hand, self.res), [], 'over budget')


if __name__ == '__main__':
    unittest.main()
