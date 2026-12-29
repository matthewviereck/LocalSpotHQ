"""Areas outside Pennsylvania, and areas that share a border."""

import unittest
from datetime import datetime
from unittest import mock

from pipeline import geo
from scrapers import calendar_feeds as cf

NOW = datetime(2027, 1, 4)
DE_TOWNS = {'newark': (39.6837, -75.7497), 'milton': (38.7776, -75.3099),
            'rehoboth beach': (38.7209, -75.0760), 'lewes': (38.7746, -75.1393)}


def item(location, title='Spring Concert', coords=None):
    return {'title': title, 'start': datetime(2027, 1, 9, 19, 0), 'end': None,
            'all_day': False, 'location': location, 'location_coords': coords,
            'categories': [], 'link': 'https://example.org/e', 'image': '', 'status': ''}


def feed(**extra):
    base = {'id': 'f', 'format': 'tribe', 'url': 'https://example.org/', 'state': 'DE',
            'venue': {'name': 'Hall', 'lat': 38.72, 'lng': -75.08}}
    return {**base, **extra}


class StateText(unittest.TestCase):
    def test_pennsylvania_is_the_default(self):
        self.assertEqual(geo.in_state('Oaks', {}), 'Oaks, PA')
        self.assertEqual(geo.in_state('Oaks', None, ' '), 'Oaks PA')
        self.assertEqual(geo.state_code(None), 'PA')

    def test_delaware(self):
        self.assertEqual(geo.in_state('Newark', {'state': 'DE'}), 'Newark, DE')
        self.assertEqual(geo.in_state('Delaware Beaches', {'state': 'DE'}), 'Delaware Beaches')

    def test_region_area_uses_the_events_town(self):
        ev = {'town': 'Lewes'}
        self.assertEqual(geo.locality(ev, {'name': 'Oaks'}), 'Oaks')
        self.assertEqual(geo.locality(ev, {'name': 'Beaches', 'name_is_region': True}), 'Lewes')


class SameNameTowns(unittest.TestCase):
    def test_other_state_is_outside(self):
        for place in ('Hall, 1 Main St, Newark, NJ 07102', 'Hall, Newark, NJ',
                      'Mill, Milton, PA 17847'):
            self.assertIsNone(cf.to_event(item(place), feed(), DE_TOWNS), place)

    def test_delaware_address_is_placed_and_trimmed(self):
        ev = cf.to_event(item('Hall, 1 Main St, Newark, DE 19711'), feed(), DE_TOWNS)
        self.assertEqual(ev['venue_info']['name'], 'Hall, 1 Main St, Newark')
        self.assertEqual(ev['venue_info']['location']['lat'], 39.6837)

    def test_rosters_are_kept_apart_by_state(self):
        pa, de = cf._town_coords(), cf._town_coords('DE')
        self.assertIn('phoenixville', pa)
        self.assertNotIn('phoenixville', de)
        self.assertFalse(set(de) & {'wayne', 'ardmore', 'kennett square'})


class Places(unittest.TestCase):
    PLACES = [{'match': r'lewes (public )?library', 'name': 'Lewes Public Library, Lewes',
               'lat': 38.7705, 'lng': -75.1460}]

    def test_known_place_gives_name_and_coordinates(self):
        ev = cf.to_event(item('Lewes Library - Room 2'),
                         feed(format='ics', places=self.PLACES), DE_TOWNS)
        self.assertEqual(ev['venue_info'], {'name': 'Lewes Public Library, Lewes',
                                            'location': {'lat': 38.7705, 'lng': -75.1460}})

    def test_places_only_drops_the_rest(self):
        f = feed(format='ics', places=self.PLACES, places_only=True)
        self.assertIsNone(cf.to_event(item('Dover Public Library'), f, DE_TOWNS))
        f.pop('places_only')
        self.assertEqual(cf.to_event(item('Dover Public Library'), f, DE_TOWNS)
                         ['venue_info']['name'], 'Hall')


class Neighbors(unittest.TestCase):
    OURS = {'towns': [{'name': 'Hockessin', 'lat': 39.7876, 'lng': -75.6966}],
            'geo': {'radius_miles': 6, 'neighbors': ['next_door']}}
    THEIRS = [{'name': 'Kennett Square', 'lat': 39.8465, 'lng': -75.7116}]

    def route(self, lat, lng, config=None):
        ev = {'title': 'x', 'venue_info': {'name': 'v', 'location': {'lat': lat, 'lng': lng}}}
        with mock.patch.object(geo, 'neighbor_towns', return_value=self.THEIRS):
            return geo.route_events([ev], config or self.OURS)

    def test_nearer_town_wins(self):
        kept, dropped = self.route(39.84, -75.71)
        self.assertEqual((len(kept), len(dropped)), (0, 1))
        kept, dropped = self.route(39.79, -75.70)
        self.assertEqual(kept[0]['town'], 'Hockessin')

    def test_no_neighbors_listed_changes_nothing(self):
        self.assertEqual(geo.neighbor_towns({'geo': {'radius_miles': 6}}), [])
        self.assertEqual(geo.neighbor_towns({}), [])


SQUARESPACE_PAGE = """
<article class="eventlist-event eventlist-event--upcoming">
 <img data-src="https://cdn.example.org/a.jpg">
 <div class="eventlist-cats"><a href="?category=Events">Events</a></div>
 <h1 class="eventlist-title"><a class="eventlist-title-link" href="/events/reception">Reception</a></h1>
 <ul class="eventlist-meta">
  <li><time class="event-date" datetime="2027-02-05">Friday, February 5, 2027</time></li>
  <li><span class="event-time-12hr"><time datetime="2027-02-05">6:00\u202fPM</time><time datetime="2027-02-05">8:00\u202fPM</time></span>
      <span class="event-time-24hr"><time datetime="2027-02-05">18:00</time><time datetime="2027-02-05">20:00</time></span></li>
  <li class="eventlist-meta-address">Arts Alliance <a class="eventlist-meta-address-maplink"
      href="http://maps.google.com?q=207 Louviers Drive Newark, DE, 19711 United States">(map)</a></li>
 </ul></article>
<article class="eventlist-event eventlist-event--upcoming eventlist-event--multiday">
 <h1 class="eventlist-title"><a href="https://example.org/show">Members Show</a></h1>
 <ul class="eventlist-meta"><li><time class="event-date" datetime="2027-04-20">Tue</time>
  <time class="event-date" datetime="2027-05-13">Thu</time></li></ul></article>
<article class="eventlist-event eventlist-event--past">
 <h1 class="eventlist-title">Old</h1><time class="event-date" datetime="2026-01-01">x</time></article>
"""


class SquarespacePage(unittest.TestCase):
    def test_reads_upcoming_events(self):
        one, run = cf.parse_squarespace_page(SQUARESPACE_PAGE, 'https://example.org')
        self.assertEqual((one['title'], one['start'], one['end']),
                         ('Reception', datetime(2027, 2, 5, 18), datetime(2027, 2, 5, 20)))
        self.assertEqual(one['link'], 'https://example.org/events/reception')
        self.assertEqual(one['location'], 'Arts Alliance, 207 Louviers Drive Newark, DE 19711')
        self.assertEqual(one['categories'], ['Events'])
        self.assertFalse(one['all_day'])
        self.assertTrue(run['all_day'])
        self.assertEqual((run['start'], run['end']), (datetime(2027, 4, 20), datetime(2027, 5, 13)))

    def test_noon_and_midnight(self):
        self.assertEqual(cf._page_clock('2027-01-05', '12:00 PM')[0].hour, 12)
        self.assertEqual(cf._page_clock('2027-01-05', '12:30 AM')[0].hour, 0)


class CrawlDelay(unittest.TestCase):
    def test_same_address_is_fetched_once_and_hosts_are_spaced(self):
        waits = []
        with mock.patch.object(cf, '_downloads', {}), mock.patch.object(cf, '_last_request', {}), \
                mock.patch.object(cf.time, 'sleep', waits.append), \
                mock.patch.object(cf.requests, 'get', return_value='page') as get:
            f = {'crawl_delay': 10}
            cf._get(f, 'https://a.org/1', None, {})
            cf._get(f, 'https://a.org/1', None, {})
            cf._get(f, 'https://b.org/1', None, {})
            self.assertEqual((get.call_count, waits), (2, []))
            cf._get(f, 'https://a.org/2', None, {})
            self.assertEqual(len(waits), 1)
            self.assertGreater(waits[0], 9)

    def test_no_delay_asks_every_time(self):
        with mock.patch.object(cf.requests, 'get', return_value='page') as get:
            cf._get({}, 'https://a.org/1', None, {})
            cf._get({}, 'https://a.org/1', None, {})
            self.assertEqual(get.call_count, 2)


if __name__ == '__main__':
    unittest.main()
