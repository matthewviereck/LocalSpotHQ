"""The shared menu: same list on every page, added once, never to stubs."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pipeline import menu  # noqa: E402

OFF = {'slug': 'phoenixville', 'name': 'Phoenixville'}
ON = dict(OFF, weather_page={'enabled': True}, kids_page={'enabled': True},
          snow_day={'enabled': True, 'districts': [{'name': 'A', 'lat': 40.1, 'lng': -75.5}]})
AREAS = [ON, {'slug': 'west-chester', 'name': 'West Chester'}]


class TownMenuTests(unittest.TestCase):
    def test_lists_the_town_sections(self):
        html = menu.town_menu(ON, AREAS)
        for href in ('/phoenixville/', '/phoenixville/#events', '/phoenixville/this-weekend/',
                     '/phoenixville/kids/', '/phoenixville/weather/', '/phoenixville/snow-day/',
                     '/phoenixville/guides/', '/submit.html'):
            self.assertIn(f'href="{href}"', html)

    def test_leaves_out_pages_that_are_off(self):
        html = menu.town_menu(OFF, AREAS, guides=False)
        for part in ('kids/', 'weather/', 'snow-day/', 'guides/', 'camps/'):
            self.assertNotIn(part, html)

    def test_links_to_the_other_town_not_itself(self):
        html = menu.town_menu(ON, AREAS)
        self.assertIn('href="/west-chester/"', html)
        self.assertEqual(html.count('>Phoenixville</a>'), 0)

    def test_front_page_menu_has_a_group_per_town(self):
        html = menu.hub_menu(AREAS)
        self.assertIn('href="/phoenixville/kids/"', html)
        self.assertIn('href="/west-chester/this-weekend/"', html)
        self.assertNotIn('/west-chester/kids/', html)

    def test_shipped_towns_load(self):
        slugs = [a['slug'] for a in menu.enabled_areas()]
        self.assertIn('phoenixville', slugs)
        self.assertNotIn('main-line', slugs)


class AddToPagesTests(unittest.TestCase):
    def test_bar_goes_right_after_body_and_only_once(self):
        bar = menu.page_bar(ON, AREAS)
        once = menu.add_to_html('<html><body class="x"><h1>Hi</h1></body></html>', bar)
        self.assertLess(once.index('sitebar'), once.index('<h1>'))
        self.assertGreater(once.index('sitebar'), once.index('<body class="x">'))
        self.assertEqual(menu.add_to_html(once, bar), once)

    def test_forwarding_stubs_are_left_alone(self):
        stub = '<html><head><meta http-equiv="refresh" content="0;url=/x/"></head><body></body></html>'
        self.assertEqual(menu.add_to_html(stub, 'BAR'), stub)

    def test_walks_the_output_folder(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, 'kids'))
            pages = {'index.html': f'<body><details {menu.MARK}></details></body>',
                     os.path.join('kids', 'index.html'): '<body><h1>Kids</h1></body>'}
            for rel, text in pages.items():
                with open(os.path.join(d, rel), 'w', encoding='utf-8') as f:
                    f.write(text)
            self.assertEqual(menu.add_to_pages(d, ON, AREAS), 1)
            with open(os.path.join(d, 'kids', 'index.html'), encoding='utf-8') as f:
                self.assertIn('sitebar', f.read())

    def test_template_has_the_slot(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, 'templates', 'app_template.html'), encoding='utf-8') as f:
            self.assertIn('{{SITE_MENU}}', f.read())


if __name__ == '__main__':
    unittest.main()
