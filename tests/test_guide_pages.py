import os
import tempfile
import unittest
from datetime import date

from pipeline.guides import (generate_guide_pages, grouped_guides, guide_group,
                             related_guides)

AREA = {'name': 'Phoenixville',
        'meta': {'canonical_url': 'https://www.localspothq.com/phoenixville/'}}

GUIDES = [
    {'slug': 'todo', 'title': 'Things to Do', 'category': 'Local Guide', 'published': '2026-09-19'},
    {'slug': 'holidays', 'title': 'Holidays', 'category': 'Seasonal Guide', 'season': 'holidays',
     'published': '2026-10-28'},
    {'slug': 'firebird', 'title': 'Firebird', 'category': 'Festival Guide', 'event_date': '2026-12-12',
     'published': '2026-12-06'},
    {'slug': 'nye', 'title': 'NYE', 'category': 'Seasonal Guide', 'event_date': '2027-01-01',
     'published': '2026-12-06'},
    {'slug': 'skating', 'title': 'Skating', 'category': 'Seasonal Guide', 'season': 'winter',
     'published': '2026-12-13'},
    {'slug': 'fall', 'title': 'Fall', 'category': 'Seasonal Guide', 'season': 'fall',
     'published': '2026-09-03'},
    {'slug': 'blobfest', 'title': 'Blobfest', 'category': 'Festival Guide', 'season': 'summer'},
    {'slug': 'byob', 'title': 'BYOB', 'category': 'Dining Guide', 'updated': '2026-07-18'},
    {'slug': 'church', 'title': 'Christmas Eve services', 'category': 'Seasonal Guide',
     'published': '2026-12-19'},
]
TODAY = date(2026, 12, 13)


class GroupTests(unittest.TestCase):
    def group(self, slug, today=TODAY):
        return guide_group(next(g for g in GUIDES if g['slug'] == slug), today)

    def test_groups_on_dec_13(self):
        self.assertEqual(self.group('todo'), 'year')
        self.assertEqual(self.group('byob'), 'year')
        self.assertEqual(self.group('holidays'), 'now')
        self.assertEqual(self.group('skating'), 'now')
        self.assertEqual(self.group('nye'), 'now')
        self.assertEqual(self.group('firebird'), 'past')   # the day after it burned
        self.assertEqual(self.group('fall'), 'later')
        self.assertEqual(self.group('blobfest'), 'later')

    def test_event_day_itself_is_now(self):
        self.assertEqual(self.group('firebird', date(2026, 12, 12)), 'now')

    def test_far_off_event_is_later(self):
        self.assertEqual(self.group('nye', date(2026, 10, 1)), 'later')

    def test_holiday_season_wraps_new_year(self):
        self.assertEqual(self.group('holidays', date(2027, 1, 1)), 'now')
        self.assertEqual(self.group('holidays', date(2027, 1, 2)), 'later')
        self.assertEqual(self.group('skating', date(2027, 2, 10)), 'now')

    def test_undated_seasonal_guide_is_current_when_new(self):
        self.assertEqual(self.group('church', date(2026, 12, 20)), 'now')
        self.assertEqual(self.group('church', date(2027, 3, 1)), 'later')

    def test_group_order_and_contents(self):
        groups = grouped_guides(GUIDES, TODAY)
        self.assertEqual([k for k, _, _ in groups], ['now', 'year', 'later', 'past'])
        now = [g['slug'] for g in groups[0][2]]
        self.assertEqual(now[0], 'nye')      # dated events first, soonest first
        self.assertEqual(set(now), {'nye', 'skating', 'holidays'})


class RelatedTests(unittest.TestCase):
    def test_never_points_at_a_past_event_or_itself(self):
        for g in GUIDES:
            slugs = [r['slug'] for r in related_guides(g, GUIDES, TODAY)]
            self.assertNotIn('firebird', slugs)
            self.assertNotIn(g['slug'], slugs)
            self.assertLessEqual(len(slugs), 3)

    def test_past_event_points_at_this_season(self):
        firebird = GUIDES[2]
        slugs = {r['slug'] for r in related_guides(firebird, GUIDES, TODAY)}
        self.assertEqual(slugs, {'holidays', 'nye', 'skating'})

    def test_explicit_related_comes_first(self):
        g = dict(GUIDES[0], related=['byob'])
        self.assertEqual(related_guides(g, GUIDES, TODAY)[0]['slug'], 'byob')


class PageTests(unittest.TestCase):
    def test_pages_carry_groups_and_related_block(self):
        import json
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'guides.json')
            for g in GUIDES:
                g.setdefault('description', 'd')
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(GUIDES, f)
            generate_guide_pages(path, tmp, AREA, today=TODAY)
            index = open(os.path.join(tmp, 'guides', 'index.html'), encoding='utf-8').read()
            self.assertLess(index.index('Right now'), index.index('About Phoenixville'))
            self.assertLess(index.index('Other seasons'), index.index('Already happened'))
            self.assertIn('was Dec 12', index)
            page = open(os.path.join(tmp, 'guides', 'firebird', 'index.html'), encoding='utf-8').read()
            self.assertIn('More Phoenixville guides', page)
            self.assertIn('href="../holidays/"', page)
            self.assertIn('All Phoenixville guides', page)


if __name__ == '__main__':
    unittest.main()
