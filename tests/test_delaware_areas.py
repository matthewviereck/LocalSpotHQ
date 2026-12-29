"""The Delaware venue readers, and the three hidden Delaware areas."""

import json
import os
import re
import tempfile
import unittest
from datetime import datetime

from pipeline import geo, recurring
from pipeline.inject import weather_place
from pipeline.merge import merge_events
from pipeline.run import load_area_config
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
                 dv._GRAND + '/productions/7': '<p>Fri, Feb/12/27</p><p>05:00PM</p><p>Fri, Feb/12/27 08:00PM</p>'}
        items = dv.grand_wilmington({'url': 'list'}, pages.__getitem__)
        self.assertEqual([i['start'] for i in items],
                         [datetime(2027, 2, 12, 17, 0), datetime(2027, 2, 12, 20, 0)])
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

    def test_second_showing_adds_its_time_and_capitals_are_tamed(self):
        items = [{'title': 'NOON YEARS EVE PARTY', 'start': datetime(2027, 1, 9, hour), 'end': None,
                  'all_day': False, 'location': '', 'categories': [], 'link': '', 'image': '',
                  'status': status} for hour, status in ((14, ''), (20, ''), (21, 'SOLD OUT'))]
        feed = {'id': 'f', 'format': 'reader', 'url': 'https://m.org/', 'state': 'DE',
                'venue': {'name': 'Hall', 'lat': 38.72, 'lng': -75.08},
                'join_same_day': True, 'recase': True}
        events = cf.build_events(items, feed, datetime(2027, 1, 4))[0]
        self.assertEqual([(e['title'], e['attributes']['time']) for e in events],
                         [('Noon Years Eve Party', '2 PM & 8 PM')])

    def test_description_can_rule_an_event_out(self):
        page = {'events': [{'title': t, 'start_date': '2027-01-09 21:00:00', 'description': d,
                            'end_date': '2027-01-10 00:00:00'} for t, d in (
            ('Talk, Jan 9', '<p>All welcome.</p>'), ('Tour', '<b>SOLD OUT</b>'),
            ('Walk', 'This is a Members only event.'))]}
        feed = {'id': 'f', 'format': 'tribe', 'url': 'https://m.org/', 'state': 'DE',
                'venue': {'name': 'Hall', 'lat': 38.72, 'lng': -75.08},
                'late_shows': True, 'exclude_text': r'sold out|members only', 'strip_title': r', Jan \d+$'}
        events = cf.build_events(cf.parse_tribe([page]), feed, datetime(2027, 1, 4))[0]
        # One title left, and a 9 PM to midnight evening is one day, not two.
        self.assertEqual([(e['title'], e['raw_date_string']) for e in events],
                         [('Talk', 'Jan 9, 2027')])

    def test_own_site_is_not_pooled_from_a_neighbor(self):
        with tempfile.TemporaryDirectory() as tmp:
            for area in ('here', 'there'):
                os.makedirs(os.path.join(tmp, area))
                with open(os.path.join(tmp, area, 'e.json'), 'w', encoding='utf-8') as f:
                    json.dump([{'id': area + s, 'title': area + s, 'raw_date_string': 'Jan 9, 2027',
                                'venue_info': {'name': 'Hall'}, 'action_link': f'https://{s}/x'}
                               for s in ('own.org', 'other.org')], f)
            got = merge_events([os.path.join(tmp, a, 'e.json') for a in ('here', 'there')],
                               os.path.join(tmp, 'here', 'generated', 'all.json'),
                               area_config={'own_sites': ['own.org']})
        self.assertEqual(sorted(e['title'] for e in got),
                         ['hereother.org', 'hereown.org', 'thereother.org'])

    def test_library_talk_held_elsewhere_or_online(self):
        ics = 'BEGIN:VCALENDAR\n' + ''.join(
            f'BEGIN:VEVENT\nSUMMARY:{t}\nDTSTART:20270303T190000\nDESCRIPTION:{d}\nEND:VEVENT\n'
            for t, d in (('Song', 'NOTE: in the Lewes Elementary School auditorium'),
                         ('Amoeba', 'This is an online event.'), ('Tea', 'Bring a cup.')))
        feed = {'id': 'f', 'format': 'ics', 'url': 'https://m.org/', 'state': 'DE',
                'venue': {'name': 'Library', 'lat': 38.77, 'lng': -75.14},
                'exclude_text': 'online event',
                'places': [{'in': 'text', 'match': 'lewes elementary', 'name': 'School',
                            'lat': 38.768, 'lng': -75.146}]}
        events = cf.build_events(cf.parse_ics(ics), feed, datetime(2027, 1, 4))[0]
        self.assertEqual({e['title']: e['venue_info']['name'] for e in events},
                         {'Song': 'School', 'Tea': 'Library'})

    def test_run_with_disputed_end_and_disputed_day(self):
        items = [{'title': t, 'start': s, 'end': e, 'all_day': False, 'location': '',
                  'categories': [], 'link': '', 'image': '', 'status': ''} for t, s, e in (
            ('Lady Day', datetime(2027, 2, 5, 19), datetime(2027, 3, 7)),
            ('Concert', datetime(2027, 6, 9, 18), None))]
        feed = {'id': 'f', 'format': 'reader', 'url': 'https://m.org/', 'state': 'DE',
                'venue': {'name': 'Hall', 'lat': 38.72, 'lng': -75.08}, 'horizon_days': 300,
                'run_ends': {'lady day': '2027-02-28'}, 'run_time_label': 'Select dates',
                'skip_dates': ['2027-06-09']}
        events = cf.build_events(items, feed, datetime(2027, 1, 4))[0]
        self.assertEqual([(e['title'], e['raw_date_string'], e['attributes']['time'])
                          for e in events], [('Lady Day', 'Feb 5 - 28, 2027', 'Select dates')])

    def test_weather_reads_the_area_not_its_namesake(self):
        for area in ('delaware_beaches', 'newark', 'wilmington'):
            script = weather_place(load_area_config(area))
            lat = float(re.search(r'latitude: ([\d.]+)', script).group(1))
            self.assertTrue(38.4 < lat < 39.85, area)
        self.assertIn('encodeURIComponent(AREA)', weather_place({'name': 'Phoenixville'}))

    def test_recurring_event_can_skip_a_holiday(self):
        dates = [{'raw_date_string': d} for d in ('Nov 21, 2027', 'Nov 28, 2027')]
        self.assertEqual(recurring._in_season({'skip_dates': ['2027-11-28']}, dates), dates[:1])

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
