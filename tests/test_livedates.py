"""Recurring seasons, start times, and "today" worked out in the browser.

    python -m unittest tests.test_livedates
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pipeline import event_pages, feeds, hub, recurring, sections, slugs  # noqa: E402
from pipeline.livedates import DATES_JS  # noqa: E402

AREA = {'name': 'Testville', 'slug': 'testville', 'meta': {'canonical_url': 'https://example.com/testville/'}}
NODE = shutil.which('node')


def _ev(title, d, time='', end=None, **kw):
    # Eastern midnight, as the build writes it (these dates are all EST)
    from datetime import timedelta, timezone
    ts = datetime(d.year, d.month, d.day, tzinfo=timezone(timedelta(hours=-5))).timestamp()
    return {'title': title, 'loc': 'The Hall', 'town': 'Testville', 'type': 'Event', 'img': '', 'link': '',
            'time': time, 'end_iso': end.isoformat() if end else '', '_sort_date': ts,
            'slug': event_pages._slug(title), 'date': f"{d.strftime('%b')} {d.day}", **kw}


class Seasons(unittest.TestCase):
    def _generate(self, events, today):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(recurring, '_today', return_value=today):
            cfg = os.path.join(tmp, 'c.json')
            with open(cfg, 'w', encoding='utf-8') as f:
                json.dump({'events': events}, f)
            return recurring.generate_recurring_events(cfg, os.path.join(tmp, 'o.json'))

    def test_any_event_type_can_be_limited_to_its_months(self):
        base = {'title': 'X', 'venue': 'V', 'id_prefix': 'x', 'weekday': 'Friday'}
        for extra in ({'type': 'weekly'}, {'type': 'monthly', 'nth': 1},
                      {'type': 'festival', 'days': [{'date': '2027-01-15'}, {'date': '2027-05-15'}]}):
            out = self._generate([{**base, **extra, 'active_months': [5, 12]}], datetime(2026, 12, 28))
            months = {datetime.strptime(e['raw_date_string'], '%b %d, %Y').month for e in out}
            self.assertTrue(months and months <= {5, 12}, (extra['type'], months))

    def test_no_season_means_all_year(self):
        out = self._generate([{'type': 'monthly', 'title': 'X', 'venue': 'V', 'id_prefix': 'x',
                               'nth': 1, 'weekday': 'Friday', 'horizon_months': 11}], datetime(2026, 12, 28))
        self.assertEqual(len(out), 11)     # December's is already past

    def test_shipped_first_friday_runs_may_to_december(self):
        with open(os.path.join(ROOT, 'data', 'phoenixville', 'recurring_events_config.json'), encoding='utf-8') as f:
            out = self._generate(json.load(f)['events'], datetime(2026, 12, 28))
        first = [e['title'] for e in out if e['title'].startswith('First Friday')]
        self.assertEqual(first, [f'First Friday - {m}' for m in
                                 ('May', 'June', 'July', 'August', 'September', 'October', 'November', 'December')])

    def test_withdrawn_listing_is_never_said_to_have_happened(self):
        rec = {'title': 'First Friday - January', 'venue': 'Downtown', 'date': '2026-01-02', 'last_seen': '2025-12-28'}
        page = slugs._stub_page('first-friday-january', rec, AREA, True)
        self.assertNotIn('took place', page)
        self.assertIn('no longer available', page)
        self.assertIn('took place', slugs._stub_page('x', {**rec, 'last_seen': '2026-01-01'}, AREA, True))


class StartTimes(unittest.TestCase):
    def test_start_iso_only_reads_a_plain_clock_time(self):
        d = date(2026, 12, 31)
        for raw, want in (('10 AM', 'T10:00:00-05:00'), ('5:30pm-8:30pm', 'T17:30:00-05:00'),
                          ('12 PM', 'T12:00:00-05:00'), ('12 AM', 'T00:00:00-05:00'),
                          ('10:00 AM or 1:00 PM', 'T10:00:00-05:00'),
                          ('', ''), ('Evening', ''), ('All Day', ''), ('6-9pm', ''),
                          ('Fri noon-7 PM / Sat 10 AM', '')):
            self.assertEqual(feeds.start_iso(_ev('X', d, raw)), '2026-12-31' + want, raw)
        self.assertEqual(feeds.start_iso(_ev('X', d, '7 PM', end=date(2027, 1, 2))), '2026-12-31')

    def test_summer_offset(self):
        self.assertEqual(feeds.start_iso({'_sort_date': datetime(2027, 7, 9).timestamp(), 'time': '7am Start'}),
                         '2027-07-09T07:00:00-04:00')

    def test_event_page_shows_the_time_or_nothing(self):
        d = date(2026, 12, 31)
        _, page = event_pages._event_page(_ev('Party', d, '10 AM'), d, AREA)
        self.assertIn('Thursday, December 31, 2026 &middot; 10 AM &middot; The Hall</p>', page)
        self.assertIn('"startDate": "2026-12-31T10:00:00-05:00"', page)
        _, page = event_pages._event_page(_ev('Party', d), d, AREA)
        self.assertIn('Thursday, December 31, 2026 &middot; The Hall</p>', page)
        self.assertIn('"startDate": "2026-12-31"', page)

    def test_weekend_and_kids_pages_show_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, 'e.json')
            today = date.today()
            friday, _ = feeds.weekend_range(today)
            day = max(friday, today)
            with open(src, 'w', encoding='utf-8') as f:
                json.dump([_ev('Kids Show', day, '7 PM'), _ev('Kids Craft', day)], f)
            with open(feeds.generate_this_weekend_page(src, tmp, AREA), encoding='utf-8') as f:
                page = f.read()
        self.assertIn('<span class="meta">7 PM &middot; The Hall</span>', page)
        self.assertIn('<span class="meta">The Hall</span>', page)
        kids = sections.render_kids_page([_ev('Kids Show', date(2026, 12, 31), '7 PM')], [], AREA,
                                         today=date(2026, 12, 28))
        self.assertIn('<span class="meta">7 PM &middot; The Hall</span>', kids)


@unittest.skipUnless(NODE, 'node not installed')
class BrowserDates(unittest.TestCase):
    def _run(self, js, tz='America/Los_Angeles'):
        out = subprocess.run([NODE, '-e', DATES_JS + js], capture_output=True, text=True,
                             encoding='utf-8', env={**os.environ, 'TZ': tz})
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def test_day_turns_at_eastern_midnight_wherever_the_visitor_is(self):
        js = ('console.log(JSON.stringify(["2026-12-29T04:59:00Z","2026-12-29T05:00:00Z","2027-07-01T03:59:00Z",'
              '"2027-07-01T04:00:00Z"].map(function(s){return LSDates.iso(new Date(s));})))')
        for tz in ('America/Los_Angeles', 'America/New_York', 'Asia/Tokyo'):
            self.assertEqual(self._run(js, tz), ['2026-12-28', '2026-12-29', '2027-06-30', '2027-07-01'])

    def _refile(self, today):
        evs = [_ev('Monday show', date(2026, 12, 28), date_category='today'),
               _ev('Tuesday show', date(2026, 12, 29), date_category='tomorrow'),
               _ev('Run', date(2026, 12, 28), end=date(2027, 1, 2), date_category='today'),
               _ev('NYE', date(2026, 12, 31), date_category='this_week'),
               _ev('Friday show', date(2027, 1, 1), date_category='this_week'),
               _ev('Next', date(2027, 1, 8), date_category='next_week'),
               _ev('Far', date(2027, 1, 30), date_category='later'),
               {'title': 'Undated', '_sort_date': 9999999999, 'date_category': 'later'}]
        got = self._run(f'console.log(JSON.stringify(LSDates.refile({json.dumps(evs)}, "{today}")))')
        return {e['title']: (e['date_category'], bool(e.get('ongoing')), e.get('date')) for e in got}

    def test_just_after_midnight(self):
        got = self._refile('2026-12-29')
        self.assertNotIn('Monday show', got)
        self.assertEqual(got['Tuesday show'][0], 'today')
        self.assertEqual(got['Run'], ('today', True, 'Now through Jan 2'))
        self.assertEqual(got['NYE'][0], 'this_week')
        self.assertIn('Undated', got)

    def test_new_years_day_and_the_last_day_of_a_run(self):
        got = self._refile('2027-01-01')
        self.assertEqual(sorted(got), ['Far', 'Friday show', 'Next', 'Run', 'Undated'])
        self.assertEqual((got['Friday show'][0], got['Next'][0], got['Far'][0]), ('today', 'next_week', 'later'))
        self.assertIn('Run', self._refile('2027-01-02'))
        self.assertNotIn('Run', self._refile('2027-01-03'))

    def test_weekend(self):
        days = ['2026-12-28', '2026-12-31', '2027-01-01', '2027-01-02', '2027-01-03']
        got = self._run(f'console.log(JSON.stringify({json.dumps(days)}.map(LSDates.weekend)))')
        self.assertEqual(got, [['2027-01-01', '2027-01-03']] * 3 +
                         [['2027-01-02', '2027-01-03'], ['2027-01-03', '2027-01-03']])


class Markup(unittest.TestCase):
    def test_template_has_no_local_clock_left(self):
        with open(os.path.join(ROOT, 'templates', 'app_template.html'), encoding='utf-8') as f:
            t = f.read()
        self.assertIn('{{DATES_JS}}', t)
        self.assertIn('refileEvents();\n        renderToday();', t)
        self.assertNotIn('.getDay()', t)
        self.assertNotIn('.getDate()', t)

    def test_front_page_carries_the_next_days(self):
        today = date(2026, 12, 28)
        evs = [_ev(f'Today {i}', today) for i in range(5)] + [_ev(f'Tue {i}', date(2026, 12, 29)) for i in range(4)]
        page = hub.render_hub([{'slug': 't', 'name': 'T', 'tagline': '', 'events': evs, 'guides': []}], today)
        shown, spare = re.search(r'town-rows.*?>(.*?)</div>\s*<template class="town-spare">(.*?)</template>',
                                 page, re.S).groups()
        self.assertEqual(shown.count('class="row"'), 3)
        self.assertEqual(spare.count('data-day="2026-12-29"'), 3)
        self.assertIn('&quot;2026-12-29&quot;: 4', page)


if __name__ == '__main__':
    unittest.main()
