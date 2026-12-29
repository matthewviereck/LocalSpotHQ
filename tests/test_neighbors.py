"""Each event lands in one area only, and a region area reads naturally."""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pipeline import menu, sections  # noqa: E402
from pipeline.event_pages import signup_card  # noqa: E402
from pipeline.geo import in_area, locality, route_events  # noqa: E402


def _cfg(area):
    with open(os.path.join(ROOT, 'config', f'{area}.json'), encoding='utf-8') as f:
        return json.load(f)


def _at(lat, lng):
    return {'title': 'x', 'venue_info': {'location': {'lat': lat, 'lng': lng}}}


class NeighborTests(unittest.TestCase):
    PLACES = {'main_line': [(40.044, -75.3877), (40.0448, -75.4388), (40.0068, -75.2857)],
              'west_chester': [(39.9601, -75.6055), (40.0362, -75.5138)],
              'phoenixville': [(40.1304, -75.5149), (40.1015, -75.4239)]}

    def test_an_event_is_carried_by_exactly_one_area(self):
        for owner, spots in self.PLACES.items():
            for spot in spots:
                carried = [a for a in self.PLACES if route_events([_at(*spot)], _cfg(a))[0]]
                self.assertEqual(carried, [owner], spot)


class RegionWordingTests(unittest.TestCase):
    def test_region_and_town_wording(self):
        self.assertEqual(in_area(_cfg('main_line')), 'on the Main Line')
        self.assertEqual(in_area(_cfg('phoenixville')), 'in Phoenixville')
        self.assertEqual(in_area(_cfg('phoenixville'), 'near'), 'near Phoenixville')
        self.assertIn("What's on around the Main Line this week", signup_card(_cfg('main_line'), 'guide'))
        self.assertIn("What's on in West Chester this week", signup_card(_cfg('west_chester'), 'guide'))

    def test_a_region_event_is_addressed_in_its_town(self):
        self.assertEqual(locality({'town': 'Wayne'}, _cfg('main_line')), 'Wayne')
        self.assertEqual(locality({'town': 'Oaks'}, _cfg('phoenixville')), 'Phoenixville')

    def test_empty_sections_are_not_linked(self):
        labels = [i[0] for i in menu.town_items(_cfg('main_line'), guides=False)]
        self.assertNotIn('News', labels)
        self.assertNotIn('Places', labels)
        self.assertNotIn('#news', sections.tab_bar(_cfg('main_line')))
        self.assertIn('News', [i[0] for i in menu.town_items(_cfg('phoenixville'))])
        self.assertIn('#news', sections.tab_bar(_cfg('phoenixville')))


if __name__ == '__main__':
    unittest.main()
