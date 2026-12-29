"""The Delaware venue readers, and the three hidden Delaware areas."""

import json
import os
import re
import unittest
from datetime import datetime

from pipeline import geo
from scrapers import calendar_feeds as cf
from scrapers import delaware_venues as dv
from scripts.check_feed_robots import parse_robots, verdict

REPO = geo.REPO
AREAS = ('delaware_beaches', 'newark', 'wilmington')

GRAND = '''<div class="match-height"><a href="/productions/7"><img src="x.jpg"></a>
<div class="production-name">BROADWAY IN WILMINGTON PRESENTS: A BEAUTIFUL NOISE</div>
<span class="production-date-range">%s</span>
<div class="date-location"><b>Fri</b> The Playhouse</div></div>
<a href="/tickets/?page=2">2</a>'''


def load(path):
    with open(os.path.join(REPO, path), encoding='utf-8') as f:
        return json.load(f)


class Grand(unittest.TestCase):
    def test_run_and_pages(self):
        items, pages = dv.parse_grand_list(GRAND % 'Fri, Feb, 12, 2027 - Sun, Feb, 14, 2027')
        self.assertEqual(items[0]['title'], 'A Beautiful Noise')
        self.assertEqual((items[0]['start'], items[0]['end']),
                         (datetime(2027, 2, 12), datetime(2027, 2, 14)))
        self.assertEqual(items[0]['location'], 'The Playhouse')
        self.assertEqual(pages, {2})

    def test_single_night_takes_its_time_from_the_show_page(self):
        pages = {'list': GRAND % 'Fri, Feb, 12, 2027', 'list?page=2': '',
                 dv._GRAND + '/productions/7': '<p>Fri, Feb/12/27</p><p>08:00PM</p>'}
        items = dv.grand_wilmington({'url': 'list'}, pages.__getitem__, now=datetime(2027, 1, 4))
        self.assertEqual(items[0]['start'], datetime(2027, 2, 12, 20, 0))
        self.assertFalse(items[0]['all_day'])

    def test_recase(self):
        self.assertEqual(dv.recase('THE BODYGUARD: A MUSICAL OF THE FILM'),
                         'The Bodyguard: A Musical of the Film')
        self.assertEqual(dv.recase('Dog Man'), 'Dog Man')


class OtherVenues(unittest.TestCase):
    def test_operadelaware(self):
        got = dv.parse_operadelaware(
            '<li class="od-cal-row" data-start="20270319T193000" data-title="Le Villi" '
            'data-loc="4 S Poplar St" data-url="https://operade.org/x"></li>')
        self.assertEqual((got[0]['title'], got[0]['start']),
                         ('OperaDelaware: Le Villi', datetime(2027, 3, 19, 19, 30)))

    def test_market_street_music_needs_the_weekday_to_agree(self):
        card = ('<div class="event-item"><div class="date">%s, March 11 12:30 p.m.</div>'
                '<h3>Minas</h3><a class="learn-more" href="/concerts/2027/03/11/minas">x</a></div>')
        self.assertEqual(dv.parse_market_street_music(card % 'Thursday')[0]['start'],
                         datetime(2027, 3, 11, 12, 30))
        self.assertEqual(dv.parse_market_street_music(card % 'Friday'), [])


class MiltonTheatre(unittest.TestCase):
    ROW = ('<div class="rhpSingleEvent"><a id="eventTitle" href="https://m.org/e">'
           '<h2 class="rhp-event__title--list">%s</h2></a><div id="eventDate">%s</div>'
           '<span class="rhp-event__time-text--list">Doors: 1 pm // Show: %s</span></div>')

    def page(self, *rows):
        return ('<span class="rhp-events-list-separator-month">March 2027</span>'
                + ''.join(self.ROW % r for r in rows))

    def test_year_comes_from_the_month_heading(self):
        got = dv.parse_milton_theatre(self.page(('Hair', 'Fri, Mar 05', '7:30 pm'),
                                                ('Wrong year', 'Fri, Mar 06', '7 pm')))
        self.assertEqual([(i['title'], i['start']) for i in got],
                         [('Hair', datetime(2027, 3, 5, 19, 30))])

    def test_nights_in_a_row_join_and_weekends_stay_apart(self):
        got = dv.join_runs(dv.parse_milton_theatre(self.page(
            ('Hair', 'Fri, Mar 05', '7:30 pm'), ('Hair – MATINEE', 'Sat, Mar 06', '2 pm'),
            ('Hair', 'Sat, Mar 06', '7:30 pm'), ('Hair', 'Fri, Mar 12', '7:30 pm'))))
        self.assertEqual([(i['title'], i['start'].day, i['end'] and i['end'].day, i['all_day'])
                          for i in got], [('Hair', 5, 6, True), ('Hair', 12, None, False)])


class FeedSettings(unittest.TestCase):
    def test_title_category_then_default(self):
        items = [{'title': t, 'start': datetime(2027, 1, 9, 19, 0), 'end': None, 'all_day': False,
                  'location': '', 'categories': [], 'link': 'https://m.org/e', 'image': '',
                  'status': ''} for t in ('Hair', 'Final Groove', 'Stand-Up Comedy Show')]
        feed = {'id': 'f', 'format': 'reader', 'url': 'https://m.org/', 'state': 'DE',
                'venue': {'name': 'Hall', 'lat': 38.72, 'lng': -75.08},
                'title_category': {'^hair$': 'Theater'}, 'default_category': 'Live Music'}
        events = cf.build_events(items, feed, today=datetime(2027, 1, 4))[0]
        self.assertEqual([e['attributes']['category'] for e in events],
                         ['Theater', 'Live Music', 'Comedy'])

    def test_a_city_can_have_more_than_one_point(self):
        towns = [{'name': 'City', 'lat': 39.74, 'lng': -75.55, 'also': [[39.80, -75.52]]},
                 {'name': 'Village', 'lat': 39.81, 'lng': -75.49}]
        self.assertEqual(geo.nearest_town(39.797, -75.523, towns, 3), 'City')
        self.assertEqual(geo.nearest_town(39.81, -75.488, towns, 3), 'Village')


class Robots(unittest.TestCase):
    def test_case_does_not_matter_and_the_longest_rule_wins(self):
        groups, delay = parse_robots('User-agent: *\nDisallow: /Calendar/\nAllow: /calendar/open\n'
                                     'Disallow: /*?format=json\nCrawl-delay: 10\n\n'
                                     'User-agent: OtherBot\nDisallow: /')
        self.assertEqual(delay, '10')
        for path, ok in (('/calendar/feed', False), ('/Calendar/Open/x', True),
                         ('/events?format=json', False), ('/events', True)):
            self.assertEqual(verdict(groups['*'], path)[0], ok, path)


class HiddenAreas(unittest.TestCase):
    """Nothing about these areas may reach a reader until they are switched on."""

    def setUp(self):
        listed = load('config/areas.json')
        self.areas = {a.get('id'): a for a in listed.get('areas', listed)}

    def test_hidden_and_not_in_the_deploy_or_sitemap(self):
        for area in AREAS:
            self.assertIs(self.areas[area]['enabled'], False, area)
        for folder, _, files in os.walk(os.path.join(REPO, '.github')):
            for name in files:
                with open(os.path.join(folder, name), encoding='utf-8') as f:
                    text = f.read()
                for area in AREAS:
                    self.assertNotRegex(text, re.escape(area), name)

    def test_live_areas_never_mention_them(self):
        for area in ('phoenixville', 'west_chester', 'main_line'):
            text = json.dumps(load(f'config/{area}.json'))
            for word in AREAS + ('newark-de', 'wilmington-de', 'delaware-beaches'):
                self.assertNotIn(word, text)

    def test_configs_are_sound(self):
        for area in AREAS:
            cfg = load(f'config/{area}.json')
            self.assertEqual((cfg['id'], cfg['state']), (area, 'DE'))
            self.assertEqual(cfg['slug'], self.areas[area]['slug'])
            names = [t['name'] for t in cfg['towns']]
            self.assertEqual(len(names), len(set(names)))
            for t in cfg['towns']:
                self.assertTrue(38.4 < t['lat'] < 39.9 and -75.8 < t['lng'] < -75.0, t)
            self.assertLessEqual(set(cfg['cluster']['towns']), set(names))
            for s in cfg['scrapers']:
                self.assertEqual(s['options']['feed']['state'], 'DE')
                self.assertIn(s['output_file'], cfg['merge_sources'])
                for key in ('exclude_title', 'include_title', 'require_location'):
                    re.compile(s['options']['feed'].get(key) or '')
            self.assertNotRegex(json.dumps([cfg['meta'], cfg['tagline'], cfg['region']],
                                           ensure_ascii=False), r' - |[–—]')

    def test_no_event_can_be_in_two_areas(self):
        towns = {a: load(f'config/{a}.json') for a in ('newark', 'wilmington')}
        for area, other in (('newark', 'wilmington'), ('wilmington', 'newark')):
            for t in towns[area]['towns']:
                ev = {'title': 'x', 'venue_info': {'location': {'lat': t['lat'], 'lng': t['lng']}}}
                self.assertEqual(len(geo.route_events([dict(ev)], towns[area])[0]), 1, t)
                self.assertEqual(geo.route_events([dict(ev)], towns[other])[0], [], t)


if __name__ == '__main__':
    unittest.main()
