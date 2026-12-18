"""Town clusters: display names and the weekend page town filter."""

import json
import os
import tempfile
import unittest
from datetime import date, datetime, timedelta

from pipeline.clusters import cluster_label, cluster_line, town_chips_html
from pipeline.feeds import generate_this_weekend_page, weekend_range

CLUSTER = {
    'name': 'Phoenixville',
    'meta': {'canonical_url': 'https://www.localspothq.com/phoenixville/'},
    'cluster': {'label': 'Phoenixville area',
                'towns': ['Phoenixville', 'Collegeville', 'Royersford', 'Oaks']},
}
PLAIN = {'name': 'West Chester',
         'meta': {'canonical_url': 'https://www.localspothq.com/west-chester/'}}


class ClusterNames(unittest.TestCase):
    def test_label_and_line(self):
        self.assertEqual(cluster_label(CLUSTER), 'Phoenixville area')
        self.assertEqual(cluster_line(CLUSTER),
                         'Phoenixville, Collegeville, Royersford, Oaks and nearby towns')

    def test_area_without_cluster_is_unchanged(self):
        self.assertEqual(cluster_label(PLAIN), 'West Chester')
        self.assertEqual(cluster_line(PLAIN), '')
        self.assertEqual(town_chips_html(PLAIN, {'West Chester': 4, 'Exton': 2}), '')


class TownChips(unittest.TestCase):
    def test_named_towns_with_events_then_more(self):
        out = town_chips_html(CLUSTER, {'Phoenixville': 10, 'Collegeville': 3, 'Pottstown': 2})
        self.assertIn('All (15)', out)
        self.assertIn('Collegeville (3)', out)
        self.assertNotIn('Royersford (', out)   # no events, no button
        self.assertIn('More towns (2)', out)

    def test_one_choice_is_no_filter(self):
        self.assertEqual(town_chips_html(CLUSTER, {'Phoenixville': 10}), '')


class WeekendPage(unittest.TestCase):
    def test_rows_carry_town_and_page_names_cluster(self):
        friday, _ = weekend_range()
        sat = max(friday + timedelta(days=1), date.today())
        ts = datetime(sat.year, sat.month, sat.day, 12).timestamp()
        events = [
            {'title': 'Car Show', 'town': 'Collegeville', '_sort_date': ts, 'loc': 'Fire Co'},
            {'title': 'Concert', 'town': 'Phoenixville', '_sort_date': ts, 'loc': 'Colonial'},
        ]
        with tempfile.TemporaryDirectory() as d:
            ev_file = os.path.join(d, 'ev.json')
            with open(ev_file, 'w', encoding='utf-8') as f:
                json.dump(events, f)
            out = generate_this_weekend_page(ev_file, d, CLUSTER)
            page = open(out, encoding='utf-8').read()
        self.assertIn('<li data-town="Collegeville">', page)
        self.assertIn('Phoenixville, Collegeville, Royersford, Oaks and nearby towns', page)
        self.assertIn('Collegeville (1)', page)
        # The SEO title keeps the hub town, which is what people search
        self.assertIn('<title>Things to Do in Phoenixville This Weekend', page)
        # The Thursday post reads days as h2 headings
        self.assertIn('<h2>', page)


if __name__ == '__main__':
    unittest.main()
