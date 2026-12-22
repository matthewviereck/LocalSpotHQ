import json
import os
import tempfile
import unittest
from datetime import date, datetime, timezone

from pipeline import sections as sec

NOW = datetime(2027, 1, 12, 15, 0, tzinfo=timezone.utc)
TODAY = date(2027, 1, 12)
AREA = {'name': 'Phoenixville',
        'towns': [{'name': 'Phoenixville', 'lat': 40.1304, 'lng': -75.5149}],
        'meta': {'canonical_url': 'https://www.localspothq.com/phoenixville/'}}
ALL_ON = dict(AREA, weather_page={'enabled': True}, kids_page={'enabled': True},
              snow_day={'enabled': True, 'districts': [{'name': 'A'}]})
PERIODS = [
    {'name': 'Today', 'isDaytime': True, 'temperature': 34, 'temperatureUnit': 'F',
     'shortForecast': 'Snow Likely', 'detailedForecast': 'Snow likely, mainly after 1pm.'},
    {'name': 'Tonight', 'isDaytime': False, 'temperature': 22, 'temperatureUnit': 'F',
     'shortForecast': 'Snow', 'detailedForecast': 'Snow. Low around 22.'},
]


def ev(title, day, typ='Event', slug=None, end=None):
    stamp = datetime(day.year, day.month, day.day, 12).timestamp()
    row = {'title': title, 'type': typ, 'loc': 'Somewhere', '_sort_date': stamp,
           'link': 'https://example.com/x'}
    if slug:
        row['slug'] = slug
    if end:
        row['end_iso'] = end.isoformat()
    return row


class SwitchTests(unittest.TestCase):
    def test_off_writes_nothing(self):
        with tempfile.TemporaryDirectory() as out:
            self.assertFalse(sec.generate_weather_page(out, AREA, fetch=lambda *a: PERIODS))
            self.assertFalse(sec.generate_kids_page('none.json', 'none.json', out, AREA))
            self.assertEqual(os.listdir(out), [])

    def test_shipped_configs_have_a_forecast_point(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for name in ('phoenixville.json', 'west_chester.json'):
            with open(os.path.join(here, 'config', name), encoding='utf-8') as f:
                cfg = json.load(f)
            self.assertIsNotNone(sec.area_point(cfg), name)

    def test_no_home_page_links_while_off(self):
        self.assertEqual(sec.footer_links(AREA), '')

    def test_home_page_links_when_on(self):
        for href in ('weather/', 'kids/', 'snow-day/'):
            self.assertIn(f'href="{href}"', sec.footer_links(ALL_ON))

    def test_front_page_town_section_carries_the_buttons(self):
        from datetime import date
        from pipeline import hub
        block = {'slug': 'phoenixville', 'name': 'Phoenixville', 'tagline': '', 'events': [],
                 'guides': [], 'kids': True, 'weather': True, 'snow': True, 'point': (40.13, -75.51)}
        card = hub._town_section(block, date(2026, 12, 19))
        for href in ('snow-day/', 'kids/', 'weather/', 'this-weekend/'):
            self.assertIn(f'href="/phoenixville/{href}"', card)
        self.assertIn('Open Phoenixville', card)
        bare = hub._town_section(dict(block, kids=False, weather=False, snow=False), date(2026, 12, 19))
        for part in ('snow-day/', 'kids/', 'weather/'):
            self.assertNotIn(part, bare)

    def test_bar_and_tiles_are_words_only(self):
        for html in (sec.tab_bar(ALL_ON), sec.tab_bar(ALL_ON, base='/phoenixville/'),
                     sec.now_tiles(ALL_ON, today=TODAY)):
            self.assertTrue(html.isascii(), html)
            self.assertNotIn('&#', html)

    def test_tab_bar_has_kids_only_when_that_page_is_on(self):
        self.assertIn('href="kids/"', sec.tab_bar(ALL_ON))
        self.assertNotIn('kids/', sec.tab_bar(AREA))
        self.assertIn('data-more', sec.tab_bar(AREA))

    def test_tab_bar_on_other_pages_links_back_into_the_town(self):
        import re
        bar = sec.tab_bar(ALL_ON, base='/phoenixville/')
        self.assertEqual(re.findall(r'href="([^"]+)"', bar),
                         ['/phoenixville/', '/phoenixville/#events', '/phoenixville/kids/',
                          '/phoenixville/#news', '#more'])
        self.assertNotIn('data-nav', bar)

    def test_now_tiles_follow_the_switches(self):
        self.assertIn('href="snow-day/"', sec.now_tiles(ALL_ON, today=TODAY))
        self.assertNotIn('snow-day/', sec.now_tiles(AREA, today=TODAY))
        self.assertNotIn('weather/', sec.now_tiles(AREA, today=TODAY))

    def test_snow_day_box_is_off_over_school_break(self):
        cfg = dict(ALL_ON, snow_day=dict(ALL_ON['snow_day'],
                                         no_school_ranges=[['2026-12-24', '2027-01-01']]))
        self.assertTrue(sec.snow_box_on(cfg, date(2026, 12, 22)))    # school on the 22nd and 23rd
        self.assertTrue(sec.snow_box_on(cfg, date(2026, 12, 23)))    # last day before the break
        self.assertFalse(sec.snow_box_on(cfg, date(2026, 12, 24)))
        self.assertFalse(sec.snow_box_on(cfg, date(2026, 12, 28)))
        self.assertFalse(sec.snow_box_on(cfg, date(2026, 12, 31)))
        self.assertTrue(sec.snow_box_on(cfg, date(2027, 1, 1)))      # school is back Monday the 4th
        self.assertTrue(sec.snow_box_on(cfg, date(2027, 1, 9)))      # an ordinary Saturday
        self.assertNotIn('snow-day/', sec.now_tiles(cfg, today=date(2026, 12, 28)))
        self.assertFalse(sec.snow_box_on(AREA, TODAY))

    def test_snow_day_summary_is_the_highest_district(self):
        from datetime import date
        from pipeline import snowday
        pred = {'target': date(2026, 12, 21), 'districts': [{'pct': 2}, {'pct': 40}, {'pct': None}]}
        self.assertEqual(snowday.summary(pred), {'pct': 40, 'day': 'Mon', 'target': '2026-12-21'})
        self.assertIsNone(snowday.summary({'target': date(2026, 12, 21), 'districts': [{'pct': None}]})['pct'])
        # It travels inside the page: the server refuses .json files.
        self.assertIn('id="snow-summary" data-pct="40" data-day="Mon"', snowday.summary_tag(pred))
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                               'templates', 'app_template.html'), encoding='utf-8') as f:
            self.assertNotIn('.json"', f.read().split('function loadSnowDay')[1].split('function ')[0])

    def test_template_has_the_slots(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, 'templates', 'app_template.html'), encoding='utf-8') as f:
            page = f.read()
        for slot in ('{{NAV_ROW}}', '{{SECTION_LINKS}}', '{{NOW_TILES}}', '{{TAB_BAR}}', '{{MORE_LIST}}'):
            self.assertEqual(page.count(slot), 1, slot)
        # One menu: no grid of section buttons and no separate Menu button.
        for gone in ('{{HUB_TILES}}', '{{SITE_MENU}}', 'hubtile'):
            self.assertNotIn(gone, page)

    def test_sitemap_lists_each_page_only_when_on(self):
        from pipeline import event_pages
        with tempfile.TemporaryDirectory() as out:
            for live in (False, True):
                path = event_pages.generate_area_sitemap(out, AREA, [], weather_live=live, kids_live=live)
                with open(path, encoding='utf-8') as f:
                    text = f.read()
                self.assertEqual('/phoenixville/weather/' in text, live)
                self.assertEqual('/phoenixville/kids/' in text, live)


class WeatherTests(unittest.TestCase):
    def test_page_shows_the_forecast(self):
        cfg = dict(AREA, weather_page={'enabled': True})
        with tempfile.TemporaryDirectory() as out:
            self.assertTrue(sec.generate_weather_page(out, cfg, now_utc=NOW, fetch=lambda *a: PERIODS))
            with open(os.path.join(out, 'weather', 'index.html'), encoding='utf-8') as f:
                page = f.read()
        self.assertIn('Snow Likely', page)
        self.assertIn('34&deg;', page)
        self.assertIn('rel="canonical" href="https://www.localspothq.com/phoenixville/weather/"', page)
        self.assertIn('alerts/active?point=40.1304,-75.5149', page)
        self.assertNotIn('/snow-day/', page)       # snow day is off in this config

    def test_failed_forecast_still_writes_a_page(self):
        cfg = dict(AREA, weather_page={'enabled': True})

        def broken(*a):
            raise OSError('offline')
        with tempfile.TemporaryDirectory() as out:
            self.assertTrue(sec.generate_weather_page(out, cfg, now_utc=NOW, fetch=broken))
            with open(os.path.join(out, 'weather', 'index.html'), encoding='utf-8') as f:
                self.assertIn('could not be read', f.read())

    def test_links_to_the_other_sections_when_on(self):
        page = sec.render_weather_page(PERIODS, ALL_ON, now_utc=NOW)
        self.assertIn('/phoenixville/snow-day/', page)
        self.assertIn('/phoenixville/kids/', page)

    def test_forecast_text_is_escaped(self):
        bad = [dict(PERIODS[0], shortForecast='<script>x</script>')]
        self.assertNotIn('<script>x', sec.render_weather_page(bad, AREA, now_utc=NOW))


class KidsTests(unittest.TestCase):
    EVENTS = [
        ev('Kids Story Time', date(2027, 1, 16), slug='kids-story-time'),
        ev('Kids Story Time', date(2027, 1, 23), slug='kids-story-time'),     # same slug, later
        ev('Jazz Night', date(2027, 1, 15)),
        ev('Family Skate', date(2027, 1, 14)),
        ev('Toddler Gym', date(2027, 1, 5)),                                   # past
        ev('Children\'s Theatre Camp Show', date(2027, 3, 30)),                # too far out
        ev('Winter Fair', date(2027, 1, 10), typ='Family', end=date(2027, 1, 20)),  # running now
    ]

    def test_picks_upcoming_kid_events_once_each(self):
        picked = sec.kid_events(self.EVENTS, today=TODAY)
        self.assertEqual([e['title'] for _, e in picked],
                         ['Winter Fair', 'Family Skate', 'Kids Story Time'])
        self.assertEqual(picked[0][0], TODAY)          # a running event lists under today

    def test_word_match_is_whole_words(self):
        rows = [ev('Totally Tubular 80s Night', TODAY), ev('Skidmore Trio', TODAY),
                ev('History on the Rocks: The Sundance Kid', TODAY)]
        self.assertEqual(sec.kid_events(rows, today=TODAY), [])

    def test_family_guides(self):
        guides = [{'slug': 'byob-phoenixville', 'title': 'Every BYOB, Ranked'},
                  {'slug': 'ice-skating-sledding-phoenixville', 'title': 'Ice Skating and Sledding'},
                  {'slug': 'winter-break-kids-phoenixville', 'title': 'Winter Break With Kids'}]
        self.assertEqual(len(sec.kid_guides(guides)), 2)

    def test_page(self):
        guides = [{'slug': 'winter-break-kids-phoenixville', 'title': 'Winter Break With Kids'}]
        page = sec.render_kids_page(self.EVENTS, guides, ALL_ON, camps_live=True, today=TODAY, now_utc=NOW)
        self.assertIn('/phoenixville/events/kids-story-time/', page)
        self.assertIn('Family Skate', page)
        self.assertNotIn('Jazz Night', page)
        self.assertIn('/phoenixville/snow-day/', page)
        self.assertIn('/phoenixville/camps/', page)
        self.assertIn('/phoenixville/guides/winter-break-kids-phoenixville/', page)
        self.assertIn('rel="canonical" href="https://www.localspothq.com/phoenixville/kids/"', page)

    def test_page_with_nothing_listed(self):
        page = sec.render_kids_page([], [], dict(AREA, kids_page={'enabled': True}), today=TODAY, now_utc=NOW)
        self.assertIn('Nothing marked for kids', page)
        self.assertNotIn('School and camps', page)
        self.assertNotIn('/camps/', page)

    def test_generate_reads_the_files(self):
        cfg = dict(AREA, kids_page={'enabled': True})
        with tempfile.TemporaryDirectory() as out:
            path = os.path.join(out, 'events.json')
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(self.EVENTS, f)
            self.assertTrue(sec.generate_kids_page(path, 'missing.json', out, cfg, today=TODAY, now_utc=NOW))
            with open(os.path.join(out, 'kids', 'index.html'), encoding='utf-8') as f:
                self.assertIn('Family Skate', f.read())


if __name__ == '__main__':
    unittest.main()
