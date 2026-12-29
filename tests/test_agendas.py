import json
import os
import tempfile
import unittest
from datetime import date, datetime, timezone

from pipeline import agendas as ag

TODAY = date(2027, 1, 12)
NOW = datetime(2027, 1, 12, 15, 0, tzinfo=timezone.utc)
SOURCES = [{'name': 'Phoenixville Borough', 'kind': 'civicclerk', 'tenant': 'phoenixvillepa',
            'site': 'https://phoenixvillepa.portal.civicclerk.com/'},
           {'name': 'Schuylkill Township', 'kind': 'civicplus', 'base': 'https://www.schuylkilltwp.org',
            'site': 'https://www.schuylkilltwp.org/AgendaCenter'}]
AREA = {'name': 'Phoenixville', 'slug': 'phoenixville',
        'meta': {'canonical_url': 'https://www.localspothq.com/phoenixville/'}}
ON = dict(AREA, agenda_page={'enabled': True, 'sources': SOURCES})

AGENDA_TEXT = """PHOENIXVILLE PLANNING COMMISSION
Thursday, January 14, 2027
1. Call to Order
2. Approval of Minutes
3. 400 Taylor Street Land Development Sketch Plan - PCG Builders
4. Zoning Ordinance Amendment - Data Centers
5. Motion to appoint a resident to the Recreation Board for the term ending
   April 30, 2031.
6. Chris Place - 41 Dickson Drive - Accessory Structure in the Side Yard
7. Recreation Board \u2013 Ms. Dugan
8. Adjournment
"""

CIVICPLUS_HTML = """<html><body>
<h2>Board of Supervisors</h2>
<table><tr class="catAgendaRow"><td><h3><strong>Jan 11, 2027</strong> Posted Jan 8, 2027</h3>
<p><a href="/AgendaCenter/ViewFile/Agenda/_01112027-321">Board of Supervisors Regular Meeting Agenda (PDF)</a></p></td></tr>
<tr class="catAgendaRow"><td><h3><strong>Mar 30, 2026</strong></h3>
<p><a href="/AgendaCenter/ViewFile/Agenda/_03302026-200">Old meeting</a></p></td></tr></table>
<h2>Planning Commission</h2>
<table><tr class="catAgendaRow"><td><h3><strong>Jan 20, 2027</strong></h3>
<p><a href="/AgendaCenter/ViewFile/Agenda/_01202027-322">Planning Commission CANCELLED</a></p></td></tr></table>
</body></html>"""

CIVICCLERK_JSON = {'value': [
    {'id': 1200, 'eventName': 'Planning Commission', 'categoryName': 'Planning Commission',
     'startDateTime': '2027-01-14T19:00:00Z',
     'publishedFiles': [{'type': 'Agenda', 'name': 'Agenda', 'fileId': 8001},
                        {'type': 'Agenda Packet', 'name': 'Agenda Packet', 'fileId': 8002}]},
    {'id': 1201, 'eventName': 'Finance Committee', 'categoryName': 'Finance Committee',
     'startDateTime': '2027-01-19T18:30:00Z', 'publishedFiles': []},
]}


class FakeResponse:
    def __init__(self, body, ctype='text/plain'):
        self._body = body
        self.text = body if isinstance(body, str) else ''
        self.encoding = 'utf-8'
        self.headers = {'content-type': ctype}

    def raise_for_status(self):
        pass

    def json(self):
        return json.loads(self._body)

    def iter_content(self, n):
        yield self._body.encode('utf-8')


class FakeSession:
    def __init__(self):
        self.urls = []

    def get(self, url, **kw):
        self.urls.append(url)
        if 'api.civicclerk.com/v1/Events' in url:
            return FakeResponse(json.dumps(CIVICCLERK_JSON))
        if 'GetMeetingFileStream' in url:
            return FakeResponse(AGENDA_TEXT)
        if url.endswith('/AgendaCenter'):
            return FakeResponse(CIVICPLUS_HTML)
        if 'ViewFile' in url:
            raise ag.DocTooLarge()
        raise AssertionError(url)


class LineTests(unittest.TestCase):
    def setUp(self):
        self.lines = ag.agenda_lines(AGENDA_TEXT, skip=('Planning Commission',))

    def test_boilerplate_and_headings_dropped(self):
        joined = ' | '.join(self.lines)
        for gone in ('Call to Order', 'Approval of Minutes', 'Adjournment', 'Thursday', 'PLANNING COMMISSION',
                     'Ms. Dugan'):
            self.assertNotIn(gone, joined)

    def test_wrapped_line_joined(self):
        self.assertIn('Motion to appoint a resident to the Recreation Board for the term ending April 30, 2031.',
                      self.lines)

    def test_numbering_removed(self):
        self.assertIn('Zoning Ordinance Amendment - Data Centers', self.lines)

    def test_topics(self):
        self.assertEqual(ag.topics_for('Zoning Ordinance Amendment - Data Centers'),
                         ['Data centers', 'Building and zoning'])
        self.assertEqual(ag.topics_for('Chris Place - 41 Dickson Drive - Accessory Structure'), [])
        self.assertEqual(ag.topics_for('Meeting at the Township Building (111 Valley Park Road)'), [])
        self.assertIn('Roads and traffic', ag.topics_for('2027 road paving program'))
        self.assertIn('Parks and open space', ag.topics_for('Reeves Park trail repairs'))


class AddressTests(unittest.TestCase):
    """No home addresses on the page: house and parcel numbers come off,
    street names stay so a street search still works."""

    def test_house_and_parcel_numbers_removed(self):
        cases = {
            'Zoning Hearing Board Application: 80 Jug Hollow Road': 'Zoning Hearing Board Application: Jug Hollow Road',
            '400 Taylor Street - 15-4-37.1: The application': 'Taylor Street: The application',
            'Conditional Use for 810 Downingtown Pike': 'Conditional Use for Downingtown Pike',
            '615-617 S Walnut Street': 'S Walnut Street',
            'Address: 60 W. Boot Rd.': 'Address: W. Boot Rd.',
            'Designated HR: 156 Grenway': 'Designated HR: Grenway',
            'Variance, Tax Parcel No. 15-9-123, rear yard': 'Variance, rear yard',
            '11 General Warren Boulevard, Suite 1': 'General Warren Boulevard',
            'Charlestown, PA 19355': 'Charlestown, PA',
        }
        for before, after in cases.items():
            self.assertEqual(ag.scrub_addresses(before), after, before)

    def test_years_counts_and_codes_kept(self):
        for keep in ('2027 Trail Blazer Run', 'America 250 Committee', 'Plan for 48 Townhomes on 12 Acres',
                     'Historical Commission: 2 Vacancies', 'Chapter 73 Noise', 'Phase 1 Construction',
                     'Approve $2,500 Main Street grant', 'Approval of October 22, 2026 Minutes',
                     'Hold 3 parking spaces on the drive'):
            self.assertEqual(ag.scrub_addresses(keep), keep)

    def test_names_emails_and_phones_removed(self):
        cases = {
            'Application of John Smith, 123 Main Street, for a variance': 'Application, Main Street, for a variance',
            'Authorize Hiring of Joseph Bales for a Laborer Position': 'Authorize Hiring for a Laborer Position',
            'Contact Stephanie Robinson at someone@example.com to submit all materials': 'Contact to submit all materials',
            'Lecture by Dr. Watson through the Historical Commission': 'Lecture through the Historical Commission',
            'Meet with Sen. Kane\'s staff to discuss': 'Meet with staff to discuss',
            'Lillian L. DeBaptiste, Mayor': 'Mayor',
            'Call 610-555-0100 for info': 'Call for info',
            'Accept Resignation of Earl Cram from the Council': 'Accept Resignation from the Council',
            'Appoint Zelda Quark to the Board': 'Appoint to the Board',
            'Committee: 2 Vacancies Andrea Conti - Borough Resident': 'Committee: 2 Vacancies - Borough Resident',
        }
        for before, after in cases.items():
            self.assertEqual(ag.scrub_private(before), after, before)

    def test_business_and_place_names_kept(self):
        for keep in ('Quote from Charles A. Higgins & Sons, Inc.', 'Designated HR: Joseph Price House',
                     'General Warren Boulevard', 'Washington Street paving', 'Appoint Borough Solicitor for 2027',
                     'Consider the adoption of, and if approved', 'Minutes from: November 5, 2026'):
            self.assertEqual(ag.scrub_private(keep), keep)

    def test_meeting_lines_scrubbed(self):
        m = ag.tag_meeting({'title': 'Zoning Hearing: 41 Dickson Drive', 'lines': ag.agenda_lines(AGENDA_TEXT)})
        text = ' | '.join([m['title']] + [it['text'] for it in m['items']])
        for gone in ('400 Taylor', '41 Dickson', 'Chris Place'):
            self.assertNotIn(gone, text)
        self.assertIn('Taylor Street', text)


class ReadTests(unittest.TestCase):
    def test_reads_both_kinds(self):
        meetings, status = ag.read_sources(ON, today=TODAY, session=FakeSession())
        self.assertTrue(all(s['ok'] for s in status))
        by = {(m['place'], m['date']): m for m in meetings}
        pc = by[('Phoenixville Borough', '2027-01-14')]
        self.assertEqual(pc['time'], '19:00')
        self.assertIn('Data centers', pc['topics'])
        self.assertTrue(pc['doc_url'].endswith('/event/1200/files/agenda/8001'))
        self.assertTrue(pc['packet_url'].endswith('/files/agenda/8002'))
        self.assertEqual(by[('Phoenixville Borough', '2027-01-19')]['note'], 'none')
        bos = by[('Schuylkill Township', '2027-01-11')]
        self.assertEqual(bos['title'], 'Board of Supervisors Regular Meeting Agenda')
        self.assertEqual(bos['body'], 'Board of Supervisors')
        self.assertEqual(bos['note'], 'large')
        self.assertTrue(by[('Schuylkill Township', '2027-01-20')]['cancelled'])
        self.assertNotIn(('Schuylkill Township', '2026-03-30'), by)     # outside the window

    def test_a_failing_source_is_reported_not_fatal(self):
        class Broken(FakeSession):
            def get(self, url, **kw):
                if 'civicclerk' in url:
                    raise OSError('down')
                return super().get(url, **kw)
        meetings, status = ag.read_sources(ON, today=TODAY, session=Broken())
        self.assertEqual([s['ok'] for s in status], [False, True])
        self.assertTrue(meetings)


class PageTests(unittest.TestCase):
    def render(self):
        meetings, status = ag.read_sources(ON, today=TODAY, session=FakeSession())
        return ag.render_agenda_page(meetings, status, ON, today=TODAY, now_utc=NOW)

    def test_page_links_source_and_says_not_legal_notice(self):
        page = self.render()
        self.assertIn('https://phoenixvillepa.portal.civicclerk.com/event/1200/files/agenda/8001', page)
        self.assertIn('not legal notice', page)
        self.assertIn('data-topic="Data centers"', page)
        self.assertIn('Posted as cancelled', page)
        self.assertIn('No agenda posted yet', page)
        self.assertIn('https://www.localspothq.com/phoenixville/agenda/', page)

    def test_no_dashes_or_emoji_in_our_own_words(self):
        page = self.render()
        # Our wording, not agenda text: strip the meeting cards first.
        import re
        ours = re.sub(r'<article.*?</article>', '', page, flags=re.S)
        ours = re.sub(r'<script.*?</script>|<style.*?</style>', '', ours, flags=re.S)
        self.assertNotIn('\u2014', ours)
        self.assertNotIn('\u2013', ours)
        self.assertIsNone(re.search(r'[\U0001F300-\U0001FAFF]', ours))


class SwitchTests(unittest.TestCase):
    def test_off_writes_nothing(self):
        with tempfile.TemporaryDirectory() as out:
            self.assertFalse(ag.generate_agenda_page(out, AREA, read=lambda *a, **k: ([], [])))
            off = dict(AREA, agenda_page={'enabled': False, 'sources': SOURCES})
            self.assertFalse(ag.generate_agenda_page(out, off, read=lambda *a, **k: ([], [])))
            self.assertEqual(os.listdir(out), [])

    def test_on_writes_page(self):
        with tempfile.TemporaryDirectory() as out:
            self.assertTrue(ag.generate_agenda_page(out, ON, today=TODAY, now_utc=NOW,
                                                    read=lambda *a, **k: ([], [])))
            self.assertTrue(os.path.exists(os.path.join(out, 'agenda', 'index.html')))

    def test_shipped_configs_are_off_and_well_formed(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for name in ('phoenixville.json', 'west_chester.json'):
            with open(os.path.join(here, 'config', name), encoding='utf-8') as f:
                cfg = json.load(f)
            self.assertFalse(ag.agenda_on(cfg), name)
            for s in cfg['agenda_page']['sources']:
                self.assertIn(s['kind'], ag.READERS)
                self.assertTrue(s['site'].startswith('https://'))

    def test_menu_shows_agendas_only_when_on(self):
        from pipeline import menu
        self.assertNotIn('Agendas', [i[0] for i in menu.town_items(AREA)])
        self.assertIn(('Agendas', '/phoenixville/agenda/', False), menu.town_items(ON))


if __name__ == '__main__':
    unittest.main()
