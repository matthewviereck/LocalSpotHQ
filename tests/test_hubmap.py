"""The front page map: only dated events that are on or ahead, towns inside
the picture, and safe text in the page's data."""
import json
import re
import unittest
from datetime import date, datetime

from pipeline import hub, hubmap

TODAY = date(2026, 9, 20)


def ev(title, slug, d, town='Ardmore'):
    return {'title': title, 'slug': slug, 'town': town, 'time': '7 PM', 'loc': 'Hall',
            '_sort_date': datetime(d.year, d.month, d.day).timestamp()}


TOWNS = [{'name': 'Ardmore', 'lat': 40.0068, 'lng': -75.2855}, {'name': 'Wayne', 'lat': 40.044, 'lng': -75.3877},
         {'name': 'Gladwyne', 'lat': 40.0401, 'lng': -75.2785}]


def block(events):
    return {'slug': 'main-line', 'name': 'Main Line', 'said': 'the Main Line', 'tagline': '', 'events': events,
            'guides': [], 'towns': TOWNS, 'hidden': ['news', 'places']}


class HubMap(unittest.TestCase):
    def test_only_current_and_coming_dated_events(self):
        events = [ev('Past', 'past', date(2026, 9, 19)), ev('Now', 'now', TODAY), ev('Soon', 'soon', date(2026, 9, 25)),
                  ev('Far', 'far', date(2026, 11, 1)), ev('No page', '', TODAY),
                  ev('Undated', 'undated', TODAY) | {'_sort_date': 9999999999}]
        self.assertEqual([e['s'] for e in hubmap.map_events(events, TODAY)], ['now', 'soon'])

    def test_every_town_is_inside_its_area_view(self):
        data = hubmap.map_data([block([])], TODAY)
        x, y, w, h = data['areas'][0]['view']
        self.assertAlmostEqual(w / h, hubmap.ASPECT, places=2)
        for t in data['areas'][0]['towns']:
            self.assertTrue(x < t['p'][0] < x + w and y < t['p'][1] < y + h, t['n'])

    def test_page_has_the_map_and_escapes_event_text(self):
        html = hub.render_hub([block([ev('</script><b>x', 'x', TODAY)])], TODAY)
        raw = re.search(r'id="map-data">(.*?)</script>', html, re.S).group(1)
        self.assertEqual(json.loads(raw)['areas'][0]['events'][0]['t'], '</script><b>x')
        self.assertIn('id="a-main-line"', html)
        self.assertIn('around the Main Line.', html)
        self.assertNotIn('#news', html)

    def test_about_page_is_filled_in_and_linked(self):
        page = hub.render_about([block([])])
        self.assertNotIn('{{', page)
        self.assertIn('It covers the Main Line.', page)
        self.assertIn('href="/about.html"', hub.render_hub([block([])], TODAY))

    def test_no_map_without_towns(self):
        self.assertNotIn('map-data', hub.render_hub([block([]) | {'towns': []}], TODAY))


if __name__ == '__main__':
    unittest.main()
