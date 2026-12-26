"""On the agenda: what the boroughs and townships around a town have posted
for their coming meetings, read from their own sites each morning.

/<area>/agenda/ lists each posted meeting with the agenda lines that touch a
topic people follow (data centers, building and zoning, roads, parks...),
every other line under "All items", a search box for a street or a name,
and a link to the posted agenda itself. Topic chips filter in the browser;
nothing a visitor picks leaves the page.

Two kinds of source, set per area under `agenda_page.sources`:

- `civicclerk`: the CivicClerk portal (Phoenixville and West Chester
  boroughs). Its public API lists meetings and gives each posted file as
  plain text, so no PDF reading is needed.
- `civicplus`: the CivicPlus Agenda Center most townships use. The listing
  page is HTML; each agenda is a PDF, read with pypdf (first pages only:
  some rows are whole meeting packets or plan sets).

Written only when the area config sets `agenda_page.enabled`, so a merge
never publishes it. The page says plainly that it is a convenience, not
legal notice, and every meeting links to the source document. Agenda lines
are shown as posted, with no comment on them.
"""

import html
import io
import json
import os
import re
from datetime import date, datetime, timedelta, timezone

from pipeline.analytics import GA_SNIPPET
from pipeline.snowday import _long_date, to_local

DAYS_BACK = 14          # posted meetings this recent still show, as "Recent"
DAYS_AHEAD = 75
PDF_PAGES = 6           # agenda is at the front of a packet
MAX_DOC_BYTES = 20_000_000
MAX_LINES = 90          # per meeting
TIMEOUT = 30

# Topic label -> pattern. Labels are what the reader sees on the chips.
TOPICS = [
    ('Data centers', r'data cent(?:er|re)s?|hyperscale|server farm'),
    ('Building and zoning', r'zoning|re-?zon|variance|special exception|conditional use|subdivision|'
                            r'land development|\bSALDO\b|sketch plan|preliminary plan|final plan|plan set|'
                            r'\bZHB\b|lot line|site plan|overlay district|use and occupancy'),
    ('Housing', r'apartments?|townhomes?|townhouses?|dwelling units?|housing|residential development|'
                r'single[- ]family|multi[- ]family|age[- ]restricted'),
    ('Warehouses and business', r'warehouses?|distribution (?:center|facility)|logistics|liquor license|'
                                r'\bretail\b|shopping center|business privilege|short[- ]term rental'),
    # Street names in addresses ("41 Dickson Drive", "Hollow Road") are not
    # road business, so bare "road" and "street" do not count.
    ('Roads and traffic', r'road ?(?:work|way|improvement|project|repair|closure|program|maintenance)s?|'
                          r'streetscape|street (?:light|improvement|closure|sweep)|paving|traffic|intersection|'
                          r'crosswalks?|sidewalks?|signals?\b|speed (?:limit|hump|table|camera)|PennDOT|bridges?|'
                          r'parking|\bbike|bicycle|pedestrian|transportation|snow (?:plow|removal)'),
    ('Parks and open space', r'\bparks?\b(?!\s+(?:road|rd|avenue|ave|drive|dr|boulevard|blvd|lane|ln|street|st)\b)|trails?\b|open space|recreation|playgrounds?|\bpool\b|'
                             r'conservation|preserve|greenway|ball ?fields?'),
    ('Taxes and budget', r'budget|\btax(?:es)?\b|millage|fee schedule|\bbonds?\b|capital (?:plan|improvement)|'
                         r'\baudit\b|pension'),
    ('Water and sewer', r'sewer|\bwater\b|stormwater|Act 537|\bMS4\b|flood'),
    ('Police and safety', r'police|fire (?:company|department|marshal)|\bEMS\b|ambulance|emergency|public safety'),
    ('Trees and environment', r'\btrees?\b|environmental|\bsolar\b|energy|sustainab|climate|recycling|'
                              r'pesticide|invasive'),
    ('Historic', r'historic|\bHARB\b|demolition|preservation'),
    ('Schools', r'school district'),
]
TOPIC_RES = [(label, re.compile(pat, re.I)) for label, pat in TOPICS]

# Lines every agenda has; never shown as items.
BOILER = re.compile(
    r'^(?:call(?:ed)? to order|pledge of allegiance|roll call|moment of silence|adjourn(?:ment)?|'
    r'approval of (?:the )?(?:agenda|minutes)|approve (?:the )?minutes|minutes|public comments?|'
    r'citizen comments?|announcements?|old business|new business|other business|executive session|'
    r'reports?(?: of .*)?|items from .*|two-minute reports.*|.*\breports?$|consent agenda|presentations?|'
    r'(?:mon|tues|wednes|thurs|fri|satur|sun)day,? \w+ \d+.*|resolutions?/ordinances?|public hearings?|'
    r'motion_*\s*second.*|this is a \d{4} budgeted item|.{3,80}\s[\u2013-]\s*(?:mr|ms|mrs|dr)\.\s*[\w\']+\.?|appointments?|updates?(?: / correspondence)?|correspondence|next meeting|agenda|members present|attendance|open forum|'
    r'this meeting is (?:being )?recorded.*|.*will be recorded.*|.*reasonable accommodation.*|'
    r'.*americans with disabilities.*|page \d+(?: of \d+)?|\d+)\W*$', re.I)
NUMBERING = re.compile(r'^\s*(?:[\divxlcIVXLC]{1,5}|[A-Za-z])[\.\)]\s+|^\s*[\u2022\-\*o]\s+')


# ---------- reading the sources ----------

def _http():
    import requests
    from scrapers.http_headers import BROWSER_HEADERS
    s = requests.Session()
    s.headers.update(BROWSER_HEADERS)
    return s


def _civicclerk_meetings(src, start, end, session):
    tenant = src['tenant']
    api = f"https://{tenant}.api.civicclerk.com/v1"
    portal = src.get('portal') or f"https://{tenant}.portal.civicclerk.com"
    q = (f"{api}/Events?$filter=startDateTime+ge+{start.isoformat()}T00:00:00Z"
         f"+and+startDateTime+lt+{end.isoformat()}T00:00:00Z&$orderby=startDateTime")
    r = session.get(q, headers={'Accept': 'application/json'}, timeout=TIMEOUT)
    r.raise_for_status()
    out = []
    for e in r.json().get('value', []):
        files = e.get('publishedFiles') or []
        agenda = next((f for f in files if (f.get('type') or '').lower() == 'agenda'), None)
        packet = next((f for f in files if 'packet' in (f.get('type') or '').lower()), None)
        doc = agenda or packet
        # CivicClerk stores local clock time with a Z on it.
        when = e.get('startDateTime') or e.get('eventDate') or ''
        try:
            start_dt = datetime.strptime(when[:16], '%Y-%m-%dT%H:%M')
        except ValueError:
            continue
        m = {
            'body': (e.get('categoryName') or e.get('eventName') or '').strip(),
            'title': (e.get('eventName') or '').strip(),
            'date': start_dt.date().isoformat(),
            'time': start_dt.strftime('%H:%M') if start_dt.hour or start_dt.minute else '',
            'cancelled': bool(re.search(r'cancel', e.get('eventName') or '', re.I)),
            'doc_url': f"{portal}/event/{e['id']}/files" if doc else f"{portal}/event/{e['id']}/overview",
            'packet_url': (f"{portal}/event/{e['id']}/files/agenda/{packet['fileId']}" if packet else ''),
            'id': f"cc-{tenant}-{e['id']}",
            'lines': [],
        }
        if doc:
            m['doc_url'] = f"{portal}/event/{e['id']}/files/agenda/{doc['fileId']}"
            m['_fetch'] = ('text', f"{api}/Meetings/GetMeetingFileStream(fileId={doc['fileId']},plainText=true)")
        out.append(m)
    return out


def _civicplus_meetings(src, start, end, session):
    from bs4 import BeautifulSoup
    base = src['base'].rstrip('/')
    r = session.get(base + '/AgendaCenter', timeout=TIMEOUT)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, 'html.parser')
    skip = re.compile(src['skip_bodies'], re.I) if src.get('skip_bodies') else None
    out = []
    for row in soup.select('tr.catAgendaRow'):
        strong = row.select_one('h3 strong')
        link = row.select_one('p a[href]')
        if not strong or not link:
            continue
        try:
            d = datetime.strptime(strong.get_text(' ', strip=True), '%b %d, %Y').date()
        except ValueError:
            continue
        if not (start <= d < end):
            continue
        heading = row.find_previous('h2')
        body = heading.get_text(' ', strip=True) if heading else ''
        if skip and skip.search(body):
            continue
        href = link['href'].split('?')[0]
        if not href.startswith('http'):
            href = base + href
        title = re.sub(r'\s+', ' ', link.get_text(' ', strip=True))
        title = re.sub(r'\s*\(PDF\)\s*$', '', title)
        packet = next((a['href'] for a in row.select('a[href]')
                       if a.get_text(strip=True).lower() == 'packet'), '')
        if packet and not packet.startswith('http'):
            packet = base + packet
        out.append({
            'body': body, 'title': title, 'date': d.isoformat(), 'time': '',
            'cancelled': bool(re.search(r'cancel', title, re.I)),
            'doc_url': href, 'packet_url': packet,
            'id': 'cp-' + re.sub(r'\W+', '', base.split('//')[-1]) + '-' + href.rsplit('/', 1)[-1],
            'lines': [], '_fetch': ('pdf', href),
        })
    return out


READERS = {'civicclerk': _civicclerk_meetings, 'civicplus': _civicplus_meetings}


def _pdf_text(data, pages=PDF_PAGES):
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(data))
    return '\n'.join((p.extract_text() or '') for p in reader.pages[:pages])


class DocTooLarge(ValueError):
    pass


def _fetch_text(kind, url, session):
    r = session.get(url, timeout=TIMEOUT, stream=True)
    r.raise_for_status()
    data = b''
    for chunk in r.iter_content(65536):
        data += chunk
        if len(data) > MAX_DOC_BYTES:
            raise DocTooLarge()
    if kind == 'pdf' or data[:5] == b'%PDF-':
        return _pdf_text(data)
    return data.decode(r.encoding or 'utf-8', errors='replace')


# ---------- turning agenda text into items ----------

NOISE = re.compile(r'Motion_+\s*Second_*\s*_*Vote_*\s*_*Abstained_*|\((?:Twp|Township) M(?:gr|anager)\)|'
                   r'[\uf000-\uf8ff\u25aa\u25cf\u2022]')
WRAP = 55   # a line this long that ends mid-sentence was wrapped by the PDF


def agenda_lines(text, skip=()):
    """The agenda's own lines worth showing: numbering and spacing cleaned,
    wrapped lines joined, boilerplate (call to order, minutes, adjourn) and
    names-only lines dropped. Order kept."""
    raw = [re.sub(r'\s+', ' ', NOISE.sub(' ', ln)).strip() for ln in (text or '').splitlines()]
    joined = []
    for ln in raw:
        if not ln:
            continue
        numbered = bool(NUMBERING.match(ln))
        prev = joined[-1] if joined else ''
        wrapped = len(prev) >= WRAP and not prev.endswith(('.', ':', ';', '?'))
        lower_start = ln[:1].islower()
        if prev and not numbered and (wrapped or (lower_start and not prev.endswith(('.', ':')))):
            joined[-1] = prev + ' ' + ln
        else:
            joined.append(ln)
    skip = [x.lower() for x in skip if x]
    out, seen = [], set()
    for ln in joined:
        ln = NUMBERING.sub('', ln).strip(' :;-')
        ln = re.sub(r'https?://\S+', '', ln).strip()
        if len(ln) < 8 or BOILER.match(ln):
            continue
        if len(ln) < 70 and any(x in ln.lower() for x in skip):   # the board's own heading
            continue
        if not re.search(r'[a-z]{3}', ln):          # headings in capitals, stray codes
            if len(ln) < 25:
                continue
        key = ln.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(ln[:300])
        if len(out) >= MAX_LINES:
            break
    return out


# No home addresses on our page (his rule, 2026-12-23): the house number
# comes off ("123 Main Street" shows as "Main Street", so a street search
# still works) and parcel numbers come off entirely. The posted agenda,
# linked from every meeting, still has them.
STREET_END = (r'(?i:street|st|road|rd|avenue|ave|lane|ln|drive|dr|boulevard|blvd|pike|way|'
              r'court|ct|circle|cir|place|pl|terrace|ter|highway|hwy|trail|trl|parkway|pkwy|'
              r'alley|run|square|sq|crossing|xing)\b')
HOUSE_NO = re.compile(
    r'(?<![\$\d,.#/-])\b\d{1,6}[A-Za-z]?(?:\s*(?:-|&|and|to)\s*\d{1,6}[A-Za-z]?)?\s+'
    r'(?=(?:[NSEW]\.?\s+|(?i:north|south|east|west)\s+)?(?:[A-Z0-9][\w\'.]*\s+){1,4}' + STREET_END +
    r'|(?:[a-z][\w\'.]*\s+){1,3}' + STREET_END + ')')
# A number right before a place name with no street word ("156 Grenway",
# "401 Clover Mill"): years, times and counts ("48 Townhomes") are kept.
COUNT_WORDS = ('units|unit|townhomes|townhouses|homes|houses|apartments|dwellings?|lots?|acres?|feet|'
               'spaces|parking|seats|members?|vacanc(?:y|ies)|minutes|days|years|hours|weeks|months|'
               'percent|trees|students|residents|single|twin|cars?|vehicles|miles|stories|story|beds|'
               'bedrooms|rooms|ward|passcode|people|employees|jobs|signatures|properties|parcels|'
               'january|february|march|april|may|june|july|august|september|october|november|december')
BARE_HOUSE_NO = re.compile(
    r'(?<![\$\d,.#/:-])(?<!\d\s)\b(?!(?:19|20)\d\d\b)\d{2,5}[A-Za-z]?\s+'
    r'(?=[A-Z][a-z]+\b)(?!(?i:' + COUNT_WORDS + r')\b)')
MAIL_TAIL = re.compile(r'\b(?i:suite|ste\.?|unit|apt\.?)\s*#?\s*\d+\w*|'
                       r'(?<=[A-Za-z])\s+\d{5}(?:-\d{4})?\b(?!\s*(?i:' + COUNT_WORDS + r'))')
PARCEL = re.compile(
    r'\(?\b(?i:UPI|tax\s+map\s+parcel|tax\s+parcel|parcel|TPN)s?\s*(?i:nos?\.?|numbers?|#)?\s*:?\s*'
    r'[\d][\d\-.]*(?:\s*(?:,|&|and)\s*[\d][\d\-.]*)*\)?')
UPI_NO = re.compile(r'\b\d{1,2}-\d{1,2}[A-Z]?-\d{1,4}(?:\.\d{1,4}[A-Z]?)?\b')   # Chester County style


NOT_A_HOUSE = re.compile(r'(?i:chapter|section|title|route|rt\.?|sr|ordinance|resolution|phase|item|'
                         r'no\.?|number|district|ward|article|page|bill|act|lot|unit|exhibit|appendix)\s*$')


def _drop_number(m):
    before = m.string[max(0, m.start() - 14):m.start()]
    if NOT_A_HOUSE.search(before) or re.match(r'20(?:2[5-9]|30)\s', m.group(0)):   # "2027 Trail Blazer Run"
        return m.group(0)
    return ''


def _drop_bare_number(m):
    before = m.string[max(0, m.start() - 20):m.start()]
    if re.search(r'[A-Z][\w.]*\s+$', before):      # part of a name: "America 250 Committee"
        return m.group(0)
    return _drop_number(m)


def scrub_addresses(text):
    t = HOUSE_NO.sub(_drop_number, text or '')
    t = MAIL_TAIL.sub('', BARE_HOUSE_NO.sub(_drop_bare_number, t))
    t = UPI_NO.sub('', PARCEL.sub('', t))
    t = re.sub(r'\(\s*[,;]?\s*\)', '', t)
    t = re.sub(r'\s*[-\u2013]\s*(?=[:;,])', '', t)
    t = re.sub(r'\s+([,;.])', r'\1', t)
    t = re.sub(r'([,;])\s*(?=[,;])', '', t)
    return re.sub(r'\s{2,}', ' ', t).strip(' ,;')


# No people's names either (his rule, 2026-12-23): a known given name with
# the surname after it ("Chris Place", "Bernie Flynn, Vice President") and
# any name after Mr., Ms., Dr. and the like come off. A name that is part of
# a business or a place stays ("Charles A. Higgins & Sons", "Joseph Price
# House", "General Warren Boulevard"). Surnames standing alone in a table
# can't be told apart from other words and may still show.
def _first_names():
    path = os.path.join(os.path.dirname(__file__), 'first_names.txt')
    with open(path, encoding='utf-8') as f:
        return [ln.strip() for ln in f if ln.strip() and not ln.startswith('#')]


SURNAME = r"(?:Mc|Mac|O'|D'|De|Di|Da|La|Le|Van|Von)?[A-Z][a-z'\u2019]+(?:-[A-Z][a-z]+)?"
PERSON = re.compile(
    r"(?:\b(?:by|with|from)\s+)?\b(?:(?:Mr|Mrs|Ms|Miss|Dr|Sen|Rep)\.?\s+(?:[A-Z][a-z]+\s+)?" + SURNAME +
    r"|(?:" + '|'.join(_first_names()) + r")(?:\s+[A-Z]\.)?\s+" + SURNAME + r"(?:,?\s+(?:Jr|Sr|II|III)\b\.?)?)"
    r"(?:['\u2019]s\b)?")
# Any two-word name right after these words, given name known or not.
ROLE_NAME = re.compile(r"\b((?i:(?:resignation|appointment|hiring|retirement|promotion) of|re-?appoint|appoint|hire))\s+"
                       r"(?!(?i:borough|township|county|planning|zoning|the|a|an|new|interim|acting)\b)[A-Z][a-z]+(?:\s+[A-Z]\.)?\s+"
                       r"(?!(?i:solicitor|engineer|auditors?|manager|secretary|treasurer|commission|board|committee|"
                       r"council|officer|chief|director|members?|consultant|firm)\b)" + SURNAME + r"\b")
NAMED_PLACE = re.compile(
    r"\s*(?:&|and\s+Sons|,?\s*(?:Inc|LLC|LLP|LP|Co|Corp)\b)|\s+(?i:house|farm|park|school|elementary|"
    r"middle|hall|center|centre|church|trail|street|st|road|rd|avenue|ave|lane|ln|drive|dr|boulevard|"
    r"blvd|pike|way|court|ct|place|pl|company|associates|builders|homes|estates|village|commons|"
    r"library|field|memorial|foundation|bridge|mill|creek|station|building|square|plaza|construction|"
    r"electric|engineering|landscaping|contracting|properties|development|group|law|realty|museum|"
    r"stadium|arena|institute|university|college|academy|hospital|clinic)\b")
PERSON_OK_BEFORE = re.compile(r"(?i:\bgeneral|\bfort|\bmount|\bmt\.?|\bsaint|\bst\.?|\bport|\blake)\s+$")


GONE = '\x00'   # marks where a name came out, so only its own "of" or "by" goes too
EMAIL = re.compile(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+')
PHONE = re.compile(r'(?<!\d)\(?\d{3}\)?[\s.-]?\d{3}[\s.-]\d{4}(?!\d)')


def _drop_person(m):
    tail = m.string[m.end():m.end() + 30]
    before = m.string[max(0, m.start() - 10):m.start()]
    if NAMED_PLACE.match(tail) or PERSON_OK_BEFORE.search(before):
        return m.group(0)
    prep = re.match(r'(?:by|with|from)\s+', m.group(0))
    if prep and re.search(r"['\u2019]s$", m.group(0)):    # "with Sen. Kane's staff" -> "with staff"
        return prep.group(0)
    return GONE


def scrub_names(text):
    t = ROLE_NAME.sub(lambda m: m.group(1) + ' ' + GONE, text or '')
    t = PERSON.sub(_drop_person, t)
    t = PHONE.sub(GONE, EMAIL.sub(GONE, t))
    if GONE not in t:
        return re.sub(r'\s{2,}', ' ', t).strip()
    t = re.sub(r'\b(?:of|to|by|from|at)\s+' + GONE, GONE, t)
    t = re.sub(r'\b((?i:resignation|appointment|hiring|retirement|promotion))' + GONE, r'\1 ', t)
    t = re.sub(r'\s*' + GONE + r'(?:\s*(?:,|&|and|/|[-\u2013])?\s*' + GONE + r')*', GONE, t)
    t = re.sub(r'(?:\s*[-\u2013,]\s*)?' + GONE + r'\s*(?=[,;:.)]|$)', '', t)   # "Chair Lisa Kearns," -> "Chair,"
    t = re.sub(r'^\s*' + GONE + r'\s*[,:]?\s*', '', t)
    t = t.replace(GONE, ' ')
    t = re.sub(r'\s+([,;.:])', r'\1', t)
    return re.sub(r'\s{2,}', ' ', t).strip(' ,;:-\u2013&/')


def scrub_private(text):
    return scrub_names(scrub_addresses(text))


def topics_for(text):
    return [label for label, rx in TOPIC_RES if rx.search(text or '')]


def tag_meeting(m):
    m['title'] = scrub_private(m.get('title', ''))
    m['lines'] = [s for s in (scrub_private(ln) for ln in m.get('lines', [])) if len(s) >= 8]
    m['items'] = [{'text': ln, 'topics': topics_for(ln)} for ln in m['lines']]
    m['topics'] = sorted({t for it in m['items'] for t in it['topics']} | set(topics_for(m['title'])),
                         key=[t for t, _ in TOPICS].index)
    return m


def read_sources(area_config, today=None, session=None, cache=None):
    """Every source's meetings from DAYS_BACK ago to DAYS_AHEAD on, each with
    its agenda lines and topics. A source that fails is reported and left
    out; a document that fails leaves its meeting listed with no lines.
    `cache` maps doc url -> lines, to skip re-reading in one run."""
    cfg = (area_config or {}).get('agenda_page') or {}
    today = today or to_local(datetime.now(timezone.utc)).date()
    start, end = today - timedelta(days=DAYS_BACK), today + timedelta(days=DAYS_AHEAD)
    session = session or _http()
    cache = {} if cache is None else cache
    meetings, status = [], []
    for src in cfg.get('sources', []):
        name = src['name']
        try:
            found = READERS[src['kind']](src, start, end, session)
        except Exception as exc:                           # network, layout change
            print(f"  [WARN] agenda: {name}: {exc}")
            status.append({'name': name, 'ok': False, 'site': src.get('site', ''), 'meetings': 0})
            continue
        for m in found:
            m['place'] = name
            kind, url = m.pop('_fetch', (None, None))
            m['note'] = '' if url else 'none'
            if url and not m['cancelled']:
                if url not in cache:
                    try:
                        cache[url] = agenda_lines(_fetch_text(kind, url, session),
                                                  skip=(m['body'], name, src.get('heading', '')))
                    except DocTooLarge:
                        cache[url] = 'large'
                    except Exception as exc:
                        print(f"  [WARN] agenda: {name} {m['date']}: {exc}")
                        cache[url] = 'failed'
                if isinstance(cache[url], str):
                    m['note'] = cache[url]
                else:
                    m['lines'] = cache[url]
            meetings.append(tag_meeting(m))
        status.append({'name': name, 'ok': True, 'site': src.get('site', ''), 'meetings': len(found)})
        print(f"  agenda: {name}: {len(found)} meetings")
    meetings.sort(key=lambda m: (m['date'], m['time'] or '99', m['place'], m['body']))
    return meetings, status


# ---------- the page ----------

AGENDA_CSS = """
body{max-width:var(--wrap)}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin:14px 0 6px}
.chip{border:1px solid var(--rule);background:var(--paper,#fff);color:var(--ink);border-radius:999px;
padding:6px 12px;font:600 14px/1.2 var(--display);letter-spacing:0;text-transform:none;cursor:pointer}
.chip[aria-pressed="true"]{background:var(--cool);border-color:var(--cool);color:#fff}
.chip small{font-weight:500;opacity:.75;margin-left:4px}
#q{width:100%;box-sizing:border-box;font-size:16px;padding:10px 12px;border:1px solid var(--rule);
border-radius:var(--radius);margin:6px 0 4px}
.day{font-family:var(--display);font-size:13px;font-weight:600;letter-spacing:.08em;
text-transform:uppercase;color:var(--ink-faint);margin:22px 0 6px}
.mtg{border:1px solid var(--rule);border-radius:var(--radius-lg);padding:12px 14px;margin:8px 0}
.mtg h3{font-family:var(--display);font-size:18px;margin:0;line-height:1.25}
.mtg .where{font-size:14px;color:var(--ink-soft);margin:2px 0 0}
.mtg ul{margin:8px 0 0;padding-left:18px}
.mtg li{margin:5px 0;font-size:15px}
.tag{display:inline-block;font:600 11px/1 var(--display);letter-spacing:.04em;text-transform:uppercase;
color:var(--cool);border:1px solid var(--rule);border-radius:999px;padding:3px 6px;margin-left:4px;vertical-align:1px}
.mtg details{margin-top:8px;font-size:15px}
.mtg summary{cursor:pointer;color:var(--ink-soft)}
.mtg .src{display:inline-block;margin-top:8px;font-size:14px}
.mtg.cancelled h3{text-decoration:line-through;color:var(--ink-soft)}
.none{font-size:15px;color:var(--ink-soft);margin:8px 0 0}
#empty{display:none}
.sources li{font-size:14px;color:var(--ink-soft)}
"""


def _clock_text(hhmm):
    if not hhmm:
        return ''
    h, m = int(hhmm[:2]), int(hhmm[3:])
    return f"{h % 12 or 12}{':%02d' % m if m else ''} {'AM' if h < 12 else 'PM'}"


GENERIC_TITLE = re.compile(r'^(?:one time event|special meeting|regular meeting|meeting)$', re.I)


def _meeting_html(m):
    e = html.escape
    tagged = [it for it in m['items'] if it['topics']]
    rest = [it for it in m['items'] if not it['topics']]
    when = ' at '.join(x for x in (_clock_text(m.get('time')), ) if x)
    title = m['body'] or m['title']
    sub = m['title'] if m['title'] and m['title'].lower() not in title.lower() else ''
    if GENERIC_TITLE.match(sub):
        sub = ''
    head = (f'<h3>{e(m["place"])}: {e(title)}</h3>'
            f'<p class="where">{e(sub + (" · " if sub and when else "") + when)}</p>' if (sub or when)
            else f'<h3>{e(m["place"])}: {e(title)}</h3>')
    if m['cancelled']:
        body = '<p class="none">Posted as cancelled.</p>'
    elif tagged:
        lis = ''.join(f'<li data-t="{e("|".join(it["topics"]))}">{e(it["text"])}'
                      + ''.join(f'<span class="tag">{e(t)}</span>' for t in it['topics']) + '</li>'
                      for it in tagged)
        body = f'<ul>{lis}</ul>'
    elif m['items']:
        body = '<p class="none">Nothing on this agenda matched a topic. All items are below.</p>'
    elif m.get('note') == 'none':
        body = '<p class="none">No agenda posted yet.</p>'
    elif m.get('note') == 'large':
        body = '<p class="none">A large file (often a full meeting packet or plan set). Open it at the link below.</p>'
    else:
        body = '<p class="none">The agenda could not be read here. Open it at the link below.</p>'
    more = ''
    if rest and not m['cancelled']:
        lis = ''.join(f'<li>{e(it["text"])}</li>' for it in rest)
        more = f'<details><summary>All items ({len(m["items"])})</summary><ul>{lis}</ul></details>'
    label = 'Meeting page' if m.get('note') == 'none' else 'Posted agenda'
    links = f'<a class="src" href="{e(m["doc_url"])}" rel="nofollow">{label} at {e(m["place"])} &rarr;</a>'
    if m.get('packet_url'):
        links += f' &middot; <a class="src" href="{e(m["packet_url"])}" rel="nofollow">Meeting packet</a>'
    search = ' '.join([m['place'], m['body'], m['title']] + [it['text'] for it in m['items']]).lower()
    return (f'<article class="mtg{" cancelled" if m["cancelled"] else ""}" '
            f'data-topics="{e("|".join(m["topics"]))}" data-search="{e(search)}">'
            f'{head}{body}{more}{links}</article>')


FILTER_JS = """<script>
(function () {
  var chips = document.querySelectorAll('.chip'), q = document.getElementById('q');
  var picked = null;
  function apply() {
    var words = (q.value || '').toLowerCase().trim();
    var shown = 0;
    document.querySelectorAll('.mtg').forEach(function (m) {
      var ok = (!picked || (m.dataset.topics || '').split('|').indexOf(picked) > -1) &&
               (!words || m.dataset.search.indexOf(words) > -1);
      m.hidden = !ok; if (ok) shown++;
    });
    document.querySelectorAll('.day').forEach(function (d) {
      var n = d.nextElementSibling, any = false;
      while (n && !n.classList.contains('day') && n.tagName !== 'H2') { if (n.classList.contains('mtg') && !n.hidden) any = true; n = n.nextElementSibling; }
      d.hidden = !any;
    });
    document.getElementById('empty').style.display = shown ? 'none' : 'block';
  }
  chips.forEach(function (c) {
    c.addEventListener('click', function () {
      var t = c.dataset.topic || null;
      picked = (picked === t) ? null : t;
      chips.forEach(function (o) { o.setAttribute('aria-pressed', String((o.dataset.topic || null) === picked)); });
      apply();
    });
  });
  q.addEventListener('input', apply);
})();
</script>"""


def render_agenda_page(meetings, status, area_config, today=None, now_utc=None):
    from pipeline.sections import _shell, _json_ld
    now_utc = now_utc or datetime.now(timezone.utc)
    updated = to_local(now_utc)
    today = today or updated.date()
    e = html.escape
    area_name = area_config['name']
    base_url = area_config['meta']['canonical_url'].rstrip('/')
    canonical = f"{base_url}/agenda/"
    places = [s['name'] for s in status] or [s['name'] for s in area_config['agenda_page'].get('sources', [])]
    title = f"On the Agenda: Township and Borough Meetings Around {area_name}"
    description = (f"What is on the agenda at upcoming borough and township meetings around {area_name} PA "
                   f"({', '.join(places[:4])}), sorted by topic, with a link to each posted agenda. "
                   f"Updated every morning.")

    upcoming = [m for m in meetings if m['date'] >= today.isoformat()]
    # A past meeting with nothing posted tells a reader nothing.
    recent = [m for m in meetings if m['date'] < today.isoformat() and m.get('note') != 'none'][::-1]

    counts = {t: sum(1 for m in meetings if t in m['topics']) for t, _ in TOPICS}
    chips = '<button class="chip" type="button" aria-pressed="true">All</button>' + ''.join(
        f'<button class="chip" type="button" data-topic="{e(t)}" aria-pressed="false">{e(t)}<small>{n}</small></button>'
        for t, n in counts.items() if n)

    def group(rows):
        parts, current = [], None
        for m in rows:
            if m['date'] != current:
                current = m['date']
                parts.append(f'<p class="day">{e(_long_date(date.fromisoformat(current)))}</p>')
            parts.append(_meeting_html(m))
        return '\n'.join(parts)

    up_html = group(upcoming) if upcoming else (
        '<p class="fine">No upcoming meeting has posted its agenda yet. Agendas usually go up a few days '
        'before each meeting, and by law at least 24 hours before.</p>')
    recent_html = f'<h2>Recent meetings</h2>\n{group(recent)}' if recent else ''

    src_rows = []
    for s in status:
        line = e(s['name'])
        if s.get('site'):
            line = f'<a href="{e(s["site"])}" rel="nofollow">{line}</a>'
        if not s['ok']:
            line += ' (could not be read this morning)'
        src_rows.append(f'<li>{line}</li>')

    body = f"""<p class="crumb"><a href="{base_url}/">LocalSpot {e(area_name)}</a></p>
<h1>On the agenda around {e(area_name)}</h1>
<p class="sub">Borough and township meetings &middot; read {e(_long_date(updated.date()))}</p>
<p class="fine">What local boards have posted for their meetings, with each line that touches a topic marked. Pick a topic or search for your street.</p>
<div class="chips" role="group" aria-label="Topics">{chips}</div>
<input id="q" type="search" placeholder="Search for a street, a place or a word" aria-label="Search the agendas">
<p id="empty" class="fine">Nothing matches. Try another topic or word.</p>
<h2>Coming up</h2>
{up_html}
{recent_html}
<h2>Where this comes from</h2>
<p class="fine">Each morning LocalSpot reads the agendas these places post on their own websites. Lines are shown as posted, except that people's names, house numbers and parcel numbers are left off, and matched to topics by their words, so some will be missed or marked loosely. This is a convenience, not legal notice: always check the posted agenda, which can change up to the meeting.</p>
<ul class="sources">{''.join(src_rows)}</ul>
<footer>LocalSpot &middot; <a href="{base_url}/">Everything happening in {e(area_name)} &rarr;</a></footer>
{FILTER_JS}"""
    return _shell(title, description, canonical,
                  _json_ld(title, description, canonical, base_url, area_name, "On the agenda", updated),
                  body, AGENDA_CSS)


def agenda_on(area_config):
    cfg = (area_config or {}).get('agenda_page') or {}
    return bool(cfg.get('enabled') and cfg.get('sources'))


def generate_agenda_page(output_dir, area_config, today=None, now_utc=None, read=read_sources):
    """Write output/<area>/agenda/index.html. True when written; False and
    nothing written unless the area turns it on."""
    if not agenda_on(area_config):
        return False
    meetings, status = read(area_config, today=today)
    page_dir = os.path.join(output_dir, 'agenda')
    os.makedirs(page_dir, exist_ok=True)
    with open(os.path.join(page_dir, 'index.html'), 'w', encoding='utf-8') as f:
        f.write(render_agenda_page(meetings, status, area_config, today=today, now_utc=now_utc))
    print(f"  agenda page: {len(meetings)} meetings from {sum(1 for s in status if s['ok'])} places")
    return True
