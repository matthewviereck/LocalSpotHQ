"""The Submit an event page: it must post to the script that exists, and it
must never show the thank you screen when the send failed."""

import json
import os
import re
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(HERE, *parts), encoding='utf-8') as f:
        return f.read()


class SubmitFormTests(unittest.TestCase):
    def test_posts_to_the_script_at_the_site_root(self):
        page = _read('web', 'submit.html')
        self.assertEqual(re.findall(r"fetch\('([^']+)'", page), ['/submit_event.php'])
        self.assertTrue(os.path.exists(os.path.join(HERE, 'web', 'submit_event.php')))

    def test_a_failed_send_shows_an_error_not_a_thank_you(self):
        page = _read('web', 'submit.html')
        failed = page.split('.catch(')[1].split('function ')[0]
        self.assertNotIn('success-state', failed)
        self.assertNotIn('localStorage', failed)
        self.assertIn('not sent', failed)
        self.assertIn('if (!r.ok) throw', page)

    def test_deploy_ships_the_page(self):
        flow = _read('.github', 'workflows', 'build-deploy.yml')
        self.assertIn('web/submit.html "$DEPLOY_USER@$HOST:$DOCROOT/submit.html"', flow)

        self.assertIn('web/submit_event.php "$DEPLOY_USER@$HOST:$DOCROOT/submit_event.php"', flow)

    def test_every_live_area_can_be_picked(self):
        # A Newark band could not use the form (2026-12-30): it only named Phoenixville.
        page = _read('web', 'submit.html')
        picker = page.split('id="eventArea"')[1].split('</select>')[0]
        listed = dict(re.findall(r'<option value="([^"]+)">([^<]+)</option>', picker))
        live = {a['slug']: a['name'] for a in json.loads(_read('config', 'areas.json'))['areas'] if a['enabled']}
        self.assertEqual({k: v for k, v in listed.items() if k != 'other'}, live)

    def test_the_area_is_sent_and_saved(self):
        self.assertIn('area: area,', _read('web', 'submit.html'))
        self.assertIn("$input['area']", _read('web', 'submit_event.php'))

    def test_town_pages_say_which_area_they_are(self):
        page = _read('templates', 'app_template.html')
        links = re.findall(r'href="([^"]*submit\.html[^"]*)"', page)
        self.assertEqual(set(links), {'/submit.html?area={{AREA_SLUG}}'})


if __name__ == '__main__':
    unittest.main()
