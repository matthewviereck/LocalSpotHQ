"""One menu per screen: a link row on a computer, a bottom bar on a phone,
the same on every page, added once, never to stubs."""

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
        html = menu.more_list(ON, AREAS)
        for href in ('/phoenixville/', '/phoenixville/#events', '/phoenixville/this-weekend/',
                     '/phoenixville/kids/', '/phoenixville/weather/', '/phoenixville/snow-day/',
                     '/phoenixville/guides/', '/submit.html?area=phoenixville'):
            self.assertIn(f'href="{href}"', html)

    def test_leaves_out_pages_that_are_off(self):
        html = menu.more_list(OFF, AREAS, guides=False)
        for part in ('kids/', 'weather/', 'snow-day/', 'guides/', 'camps/'):
            self.assertNotIn(part, html)

    def test_links_to_the_other_town_not_itself(self):
        html = menu.more_list(ON, AREAS)
        self.assertIn('href="/west-chester/"', html)
        self.assertEqual(html.count('>Phoenixville</a>'), 0)

    def test_top_row_has_every_section_in_a_fixed_order(self):
        import re
        self.assertEqual([i[0] for i in menu.row_items(ON)],
                         ['Home', 'Events', 'Weekend', 'Kids', 'Weather', 'News', 'Places', 'Guides', 'Board'])
        self.assertEqual([i[0] for i in menu.row_items(OFF, guides=False)],
                         ['Home', 'Events', 'Weekend', 'News', 'Places', 'Board'])
        row = menu.nav_row(ON)
        self.assertEqual(re.findall(r'>([A-Za-z]+)</a>', row),
                         ['Home', 'Events', 'Weekend', 'Kids', 'Weather', 'News', 'Places', 'Guides', 'Board'])
        # On the home page five are views of that page, the rest are pages.
        self.assertEqual(row.count('data-nav='), 5)
        for href in ('this-weekend/', 'kids/', 'weather/', 'guides/'):
            self.assertIn(f'href="{href}"', row)

    def test_no_menu_button_is_shown(self):
        for html in (menu.more_list(ON, AREAS), menu.page_bar(ON, AREAS)):
            self.assertIn('.sitemenu>summary{display:none}', html)
            self.assertNotIn('>Menu<', html)

    def test_page_bar_has_the_row_the_phone_bar_and_one_list(self):
        bar = menu.page_bar(ON, AREAS)
        self.assertEqual(bar.count('class="sitetabs"'), 1)
        self.assertEqual(bar.count('<details'), 1)
        self.assertEqual(bar.count('data-more aria-expanded'), 1)
        self.assertIn('href="/phoenixville/#news"', bar)
        self.assertIn('href="/phoenixville/guides/"', bar.split('class="sb-links">')[1].split('</span>')[0])

    def test_shipped_towns_load(self):
        slugs = [a['slug'] for a in menu.enabled_areas()]
        self.assertIn('phoenixville', slugs)
        self.assertIn('main-line', slugs)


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
            self.assertIn('{{MORE_LIST}}', f.read())


if __name__ == '__main__':
    unittest.main()
