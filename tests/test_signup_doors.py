"""The Thursday email signup sits on the pages readers land on most: the
weekend page, every guide and the guides list (2026-12-18 audit: the list held
one address while these pages had no form)."""
import json
import os
import tempfile
import unittest
from datetime import date, datetime, timedelta

from pipeline.event_pages import signup_card
from pipeline.feeds import generate_this_weekend_page, weekend_range
from pipeline.guides import generate_guide_pages

AREA = {'name': 'Phoenixville', 'slug': 'phoenixville',
        'facebook_page': 'https://www.facebook.com/LocalSpotPhoenixville',
        'meta': {'canonical_url': 'https://www.localspothq.com/phoenixville/'}}
WC = {'name': 'West Chester', 'slug': 'west-chester',
      'meta': {'canonical_url': 'https://www.localspothq.com/west-chester/'}}


class SignupCardTests(unittest.TestCase):
    def test_source_carries_kind_and_area_slug(self):
        card = signup_card(WC, 'guide')
        self.assertIn('source:"guide:west-chester"', card)
        self.assertIn("What's on in West Chester this week", card)
        self.assertIn('/subscribe.php', card)

    def test_follow_link_only_where_a_page_exists(self):
        self.assertIn('facebook.com/LocalSpotPhoenixville', signup_card(AREA, 'guide'))
        self.assertNotIn('facebook.com', signup_card(WC, 'guide'))

    def test_one_form_per_card(self):
        self.assertEqual(signup_card(AREA, 'this-weekend').count('id="signup-form"'), 1)


class PageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def read(self, *parts):
        with open(os.path.join(self.tmp, *parts), encoding='utf-8') as f:
            return f.read()

    def test_guides_and_index_carry_the_form(self):
        guides = [{'slug': 'todo', 'title': 'Things to Do', 'category': 'Local Guide',
                   'published': '2026-09-19', 'sections': []}]
        path = os.path.join(self.tmp, 'guides.json')
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(guides, f)
        generate_guide_pages(path, self.tmp, AREA, today=date(2026, 12, 18))
        self.assertIn('source:"guide:phoenixville"', self.read('guides', 'todo', 'index.html'))
        self.assertIn('source:"guides:phoenixville"', self.read('guides', 'index.html'))

    def test_weekend_page_carries_the_form(self):
        start, _ = weekend_range()
        when = datetime.combine(start + timedelta(days=1), datetime.min.time())
        events = [{'title': 'Farmers Market', 'date': when.strftime('%b %d'), 'type': 'Farmers Market',
                   'loc': 'Under the bridge', 'town': 'Phoenixville', 'time': '9 AM', 'price': '',
                   'link': 'https://example.org/', '_sort_date': when.timestamp(), 'slug': 'farmers-market'}]
        path = os.path.join(self.tmp, 'events.json')
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(events, f)
        generate_this_weekend_page(path, self.tmp, AREA)
        page = self.read('this-weekend', 'index.html')
        self.assertIn('source:"this-weekend:phoenixville"', page)
        self.assertLess(page.index('Farmers Market'), page.index('id="signup-form"'))


if __name__ == '__main__':
    unittest.main()
