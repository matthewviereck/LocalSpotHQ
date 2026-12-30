"""Read the event calendars that local places already publish.

A direct feed beats AI discovery for any place that has one: it lists every
event with a real date and start time, every build, instead of whatever a web
search happens to surface that day. The 2026-11-14 survey of about fifty
Phoenixville area publishers (vault: LocalSpotHQ hub) found four formats worth
reading, and a fifth (Wix) came on 2026-11-16, all handled here:

  ics          iCalendar subscribe feeds. LibCal (the county library system)
               and LiveWhale (Ursinus) expand every occurrence themselves.
  squarespace  A Squarespace events page with ?format=json appended.
  squarespace_page  The same events page read as the ordinary web page. Prefer
               this for a new Squarespace site: their stock robots.txt
               disallows ?format=json but not the page itself (seen
               2026-12-29, Newark Arts Alliance).
  jsonld       Events a page writes into itself as schema.org JSON-LD
               (<script type="application/ld+json">, "@type": "Event"), as
               ticketing platforms do for venue sites (Ardmore Music Hall,
               via Tixr; added 2026-12-18 for the Main Line area). Offsets
               in startDate are honored; sales items with no real date
               (season passes) are dropped with exclude_title.
  elfsight     The Elfsight "Event Calendar" widget's settings, which carry
               the full event list (Phoenixville First's calendar).
  fooevents    The FooEvents calendar a WooCommerce site prints into its page
               as JSON (SoulJoel's).
  wix          A Wix Events page: the event list rides in the page's
               "wix-warmup-data" JSON (The Barn Yard, Collegeville). Many
               small local sites are Wix, so one reader covers them all.
  tribe        The Events Calendar for WordPress, read through its REST API
               (url = the site root; /wp-json/tribe/events/v1/events is
               added). Added 2026-12-18 for the Perkiomen Valley Chamber:
               the plugin's own ?ical=1 export returned 17 to 38 of its 149
               events, the API returns them all, venue address included.

  reader       A venue page with its own layout, parsed by the function that
               "reader" names in scrapers/delaware_venues.py.

Each feed is one entry in an area config's `scrapers` list, with its settings
under `options.feed`, so every feed gets its own output file, its own
last-good fallback and its own line in scripts/check_scraper_health.py:

    {"module": "scrapers.calendar_feeds", "function": "scrape_feed",
     "output_file": "scraped/feed_phoenixville_library.json",
     "options": {"feed": {"id": "phoenixville_library", "format": "ics", ...}}}

Feed settings (all but id, format and url are optional):

  id                short name, used in event ids and the health report
  url               the feed (for elfsight, the page that embeds the widget)
  widget            elfsight widget id
  link              public calendar page, for events with no link of their own
  venue             {"name", "lat", "lng"}: where events are when the feed
                    does not say, and the coordinates geo routing uses
  venue_template    "{room}, Ursinus College, Collegeville": build the venue
                    name from the feed's LOCATION
  state             two letter state of the feed's area (default PA). Only
                    roster towns of that state are matched in an address, so
                    a Newark or Milton in the other state can't catch it
  places            [{"match": regex, "name", "lat", "lng"}]: known
                    venues of a feed that covers many (a county library
                    system, a college campus). The first whose regex matches
                    LOCATION gives the venue name and exact coordinates;
                    "name" may be left out to keep the feed's own wording
  places_only       drop an event whose location matches none of `places`
  strip_location    regex removed from LOCATION before it fills {room}
  include_categories / exclude_categories   ICS CATEGORIES filters
  exclude_title     regex; matching titles are dropped
  require_location  regex the event's location must match (drops off-site
                    events a venue sells tickets for)
  max_repeats       drop a title that occurs more than this many times in
                    the window: weekly storytimes, ESL classes and line
                    dancing nights are real, but they bury the weekend's
                    one-off events, and the weekly bar nights are already
                    filtered the same way for West Chester
  horizon_days      how far ahead to read (default 90)
  category          fixed category; otherwise category_map, then the title
  join_same_day     true: a second showing on the same day adds its time
                    ("2 PM & 8 PM") instead of being skipped as a copy
  exclude_text      regex; an event whose own description matches is dropped
                    ("Sold out.", "members only"); tribe and ics feeds
  strip_title       regex cut out of every title ("Young Chefs, Feb 21")
  late_shows        true: 9 PM to midnight is one evening, not a two day run
  exclude_link      regex on an event's own address, for one that is full or
                    not open to all when the feed doesn't say so
  skip_dates        ["2027-06-09"] days left out, when the organizer's own
                    pages disagree about them
  run_ends          {regex: "2027-02-14"} the earlier last day, when a show's
                    pages disagree about how long it runs
  run_time_label    said instead of a clock for a run ("Select dates"), when
                    the site doesn't print which days have a show
  recase            true: a title typed all in capitals gets normal ones
  title_category    {regex: category} matched against the title, before
                    category_map; for a venue whose titles name no genre
  default_category  used when neither category_map nor the title settles it
                    (a theater's "HAIR" is Theater, not Community Event)
  category_map      {regex: category} matched against the feed's own
                    CATEGORIES ("preschool|family": "Kids & Family")
  vibes             tags added to every event
  title_fixes       {"Phoenixivlle": "Phoenixville"}: literal fixes for a
                    typo in the source, which would otherwise win over a
                    correctly spelled discovery copy of the same event
  crawl_delay       seconds to leave between requests to the feed's host, for
                    a site whose robots.txt asks for it (LibCal asks for 10).
                    Two feeds on one address share a single download
  may_be_empty      the health check reports this feed but does not fail
                    the run when it has nothing upcoming (a seasonal
                    calendar between seasons)

Times: every feed is read as US Eastern. UTC stamps (ICS "Z", Squarespace
epoch milliseconds) are converted with the US daylight saving rule rather
than zoneinfo, which has no time zone data on a bare Windows Python.
"""

import html
import json
import os
import re
import time
from datetime import date, datetime, timedelta, timezone
from urllib.parse import unquote_plus, urlsplit

import requests

from scrapers.downtown_west_chester import _category, _raw_date_string, _time_label
from scrapers.http_headers import BROWSER_HEADERS

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HORIZON_DAYS = 90
TIMEOUT = 30

MONTH_WORDS = (r'jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|'
               r'july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|'
               r'nov(?:ember)?|dec(?:ember)?')
# "(November 25th)", "(Special Thursday Bingo)" stays: only a parenthetical
# that names a date is dropped when counting how often a title repeats.
_DATE_PAREN = re.compile(r'\((?:[^)]*\b(?:' + MONTH_WORDS + r')\b[^)]*)\)', re.I)
_DATE_WORDS = re.compile(r'\b(?:' + MONTH_WORDS + r')\.?\s+\d{1,2}(?:st|nd|rd|th)?\b', re.I)
_CANCELLED = re.compile(r'\b(?:cancel+ed|postponed)\b', re.I)
# An online program is not a local event, whatever calendar lists it.
_ONLINE = re.compile(r'^(?:virtual|online|zoom|webinar)\b', re.I)
# Checked before the shared West Chester title rules, which miss these.
_TITLE_RULES = [
    (re.compile(r'\bcomedian\b', re.I), 'Comedy'),
    (re.compile(r'recital|ensemble|\bchoir\b|chorale|caroling', re.I), 'Live Music'),
]


# --------------------------------------------------------------------------
# Time
# --------------------------------------------------------------------------

def _first_sunday_on_or_after(d):
    return d + timedelta(days=(6 - d.weekday()) % 7)


def eastern_from_utc(utc):
    """Naive UTC datetime -> naive US Eastern wall time.

    Daylight time runs from the second Sunday in March at 2 AM EST (07:00
    UTC) to the first Sunday in November at 2 AM EDT (06:00 UTC).
    """
    start = _first_sunday_on_or_after(datetime(utc.year, 3, 8)).replace(hour=7)
    end = _first_sunday_on_or_after(datetime(utc.year, 11, 1)).replace(hour=6)
    return utc + timedelta(hours=-4 if start <= utc < end else -5)


def _from_epoch_ms(ms):
    return eastern_from_utc(datetime(1970, 1, 1) + timedelta(milliseconds=int(ms)))


# --------------------------------------------------------------------------
# Text
# --------------------------------------------------------------------------

def _clean(text):
    """Entities decoded, odd spaces and curly apostrophes flattened."""
    text = html.unescape(str(text or ''))
    text = text.replace(' ', ' ').replace(' ', ' ').replace('\xa0', ' ')
    text = text.replace('’', "'").replace('‘', "'")
    return re.sub(r'\s+', ' ', text).strip()


def _slug(text):
    return re.sub(r'[^a-z0-9]+', '_', text.lower()).strip('_')[:32]


def repeat_key(title):
    """A title with its date words removed, for counting weekly programs."""
    t = _DATE_PAREN.sub(' ', title.lower())
    t = _DATE_WORDS.sub(' ', t)
    t = re.sub(r'\d+', ' ', t)
    return re.sub(r'[^a-z]+', ' ', t).strip()


# --------------------------------------------------------------------------
# Parsers: each returns a list of "items", one dict per occurrence:
#   title, start (datetime), end (datetime|None), all_day, location,
#   categories (list), link, image, status
# --------------------------------------------------------------------------

def _ics_unescape(value):
    return (value.replace('\\n', ' ').replace('\\N', ' ').replace('\\,', ',')
            .replace('\\;', ';').replace('\\\\', '\\'))


def _ics_datetime(value, params):
    """(datetime, all_day) from an ICS DTSTART/DTEND value."""
    value = value.strip()
    if 'VALUE=DATE' in params.upper() or re.fullmatch(r'\d{8}', value):
        return datetime.strptime(value[:8], '%Y%m%d'), True
    m = re.fullmatch(r'(\d{8}T\d{4})(\d{2})?(Z)?', value)
    if not m:
        return None, False
    dt = datetime.strptime(m.group(1), '%Y%m%dT%H%M')
    if m.group(3):
        dt = eastern_from_utc(dt)
    # A TZID or a floating time is local wall time already. Every feed read
    # here is a Pennsylvania calendar, so TZID is not consulted.
    return dt, False


def parse_ics(text):
    """VEVENTs of an iCalendar document. RRULE masters are skipped (and
    counted): the feeds read here expand their own occurrences, and the one
    feed surveyed that does not (Google Calendar) was not worth reading."""
    text = re.sub(r'\r?\n[ \t]', '', text)
    items, skipped_rrule = [], 0
    for block in re.findall(r'BEGIN:VEVENT(.*?)END:VEVENT', text, re.S):
        props = {}
        for line in block.splitlines():
            m = re.match(r'([A-Z-]+)((?:;[^:]*)?):(.*)', line)
            if m and m.group(1) not in props:
                props[m.group(1)] = (m.group(2), m.group(3))
        if 'RRULE' in props:
            skipped_rrule += 1
            continue
        if 'DTSTART' not in props:
            continue
        start, all_day = _ics_datetime(props['DTSTART'][1], props['DTSTART'][0])
        if not start:
            continue
        end = None
        if 'DTEND' in props:
            end, _ = _ics_datetime(props['DTEND'][1], props['DTEND'][0])
            if end and all_day:
                end -= timedelta(days=1)  # DTEND of a date is exclusive
        get = lambda k: _ics_unescape(props.get(k, ('', ''))[1])  # noqa: E731
        items.append({
            'title': _clean(get('SUMMARY')),
            'start': start, 'end': end, 'all_day': all_day,
            'location': _clean(get('LOCATION')),
            'categories': [c.strip() for c in get('CATEGORIES').split(',') if c.strip()],
            'link': get('URL').strip(),
            'image': '',
            'status': get('STATUS').strip().upper(),
            'text': _clean(get('DESCRIPTION')),
        })
    if skipped_rrule:
        print(f"   ({skipped_rrule} repeating entries skipped)")
    return items


def parse_squarespace(data, base_url=''):
    """Upcoming items of a Squarespace events collection (?format=json)."""
    items = []
    for it in data.get('upcoming') or []:
        if not it.get('startDate'):
            continue
        loc = it.get('location') or {}
        place = ', '.join(p for p in (_clean(loc.get('addressTitle')),
                                      _clean(loc.get('addressLine1'))) if p)
        link = it.get('fullUrl') or ''
        if link.startswith('/'):
            link = base_url.rstrip('/') + link
        items.append({
            'title': _clean(it.get('title')),
            'start': _from_epoch_ms(it['startDate']),
            'end': _from_epoch_ms(it['endDate']) if it.get('endDate') else None,
            'all_day': False,
            'location': place,
            'location_coords': ((loc.get('markerLat'), loc.get('markerLng'))
                                if place else None),
            'categories': list(it.get('categories') or []),
            'link': link,
            'image': it.get('assetUrl') or '',
            'status': '',
        })
    return items


def _page_clock(day, text):
    """(datetime, has_time) from a '2027-02-05' day and a '6:00 PM' label."""
    day = datetime.strptime(day[:10], '%Y-%m-%d')
    m = re.search(r'(\d{1,2}):(\d{2})\s*([AP])M', _clean(text), re.I)
    if not m:
        return day, False
    hour = int(m.group(1)) % 12 + (12 if m.group(3).upper() == 'P' else 0)
    return day.replace(hour=hour, minute=int(m.group(2))), True


def parse_squarespace_page(page, base_url=''):
    """Upcoming events of a Squarespace events page, from its HTML. Dates
    come from <time datetime="2027-02-05">, which always carries the year."""
    from bs4 import BeautifulSoup
    items = []
    for art in BeautifulSoup(page, 'html.parser').select('article.eventlist-event--upcoming'):
        title = art.select_one('.eventlist-title')
        days = art.select('time.event-date[datetime]')
        if not title or not days:
            continue
        # The 24 hour copy of each time sits beside the 12 hour one.
        clocks = [t.get_text() for t in art.select('.eventlist-meta time:not(.event-date)')
                  if re.search(r'[AP]M', t.get_text(), re.I)]
        start, timed = _page_clock(days[0]['datetime'], clocks[0] if clocks else '')
        end = None
        if len(days) > 1 or len(clocks) > 1:
            end, _ = _page_clock(days[-1]['datetime'], clocks[-1] if len(clocks) > 1 else '')
        place = ''
        address = art.select_one('.eventlist-meta-address')
        if address:
            pin = address.select_one('a.eventlist-meta-address-maplink')
            street = (pin.get('href') or '').partition('?q=')[2] if pin else ''
            if pin:
                pin.extract()
            street = re.sub(r',?\s*United States$', '', _clean(unquote_plus(street)))
            street = re.sub(r'\b([A-Z]{2}), (\d{5})', r'\1 \2', street)
            place = ', '.join(p for p in (_clean(address.get_text(' ')), street) if p)
        anchor = title.select_one('a[href]')
        link = anchor['href'] if anchor else ''
        image = art.select_one('img[data-src]')
        items.append({
            'title': _clean(title.get_text(' ')),
            'start': start, 'end': end, 'all_day': not timed,
            'location': place,
            'categories': [_clean(a.get_text()) for a in art.select('.eventlist-cats a')],
            'link': base_url.rstrip('/') + link if link.startswith('/') else link,
            'image': image['data-src'] if image else '',
            'status': 'SOLD OUT' if re.search(r'\bsold out\b', art.get_text(' '), re.I) else '',
        })
    return items


def _tribe_local(value):
    """'2027-01-09 10:00:00' (the site's local time, US Eastern here)."""
    return datetime.strptime(value, '%Y-%m-%d %H:%M:%S')


def parse_tribe(pages):
    """Items from The Events Calendar REST API (a list of page payloads)."""
    items = []
    for data in pages:
        for it in data.get('events') or []:
            if not it.get('start_date'):
                continue
            venue = it.get('venue') or {}
            if isinstance(venue, list):
                venue = venue[0] if venue else {}
            city = _clean(venue.get('city'))
            state = _clean(venue.get('stateprovince') or venue.get('state'))
            place = ', '.join(p for p in (_clean(venue.get('venue')),
                                          _clean(venue.get('address')),
                                          city + (', ' + state if city and state else '')) if p)
            coords = None
            try:
                if venue.get('geo_lat') and venue.get('geo_lng'):
                    coords = (float(venue['geo_lat']), float(venue['geo_lng']))
            except (TypeError, ValueError):
                coords = None
            image = it.get('image') or {}
            items.append({
                # Some museums italicize a title: "<i>Emma</i>".
                'title': _clean(re.sub(r'</?[a-z]+[^<>]*>', '', html.unescape(it.get('title') or ''))),
                'start': _tribe_local(it['start_date']),
                'end': _tribe_local(it['end_date']) if it.get('end_date') else None,
                'all_day': bool(it.get('all_day')),
                'location': place,
                'location_coords': coords,
                'categories': [_clean(c.get('name')) for c in it.get('categories') or []],
                'link': it.get('url') or '',
                'image': image.get('url', '') if isinstance(image, dict) else '',
                'status': '',
                'text': _clean(re.sub(r'<[^<>]*>', ' ', html.unescape(' '.join(
                    str(it.get(k) or '') for k in ('excerpt', 'description', 'cost'))))),
            })
    return items


def _elfsight_when(value):
    """(datetime, has_time) from an Elfsight start/end, which is either
    {"type": "datetime", "date": "2026-12-12", "time": "13:00"}, a date-only
    dict, or (older entries) epoch milliseconds."""
    if isinstance(value, (int, float)):
        return _from_epoch_ms(value), True
    if not isinstance(value, dict) or not value.get('date'):
        return None, False
    try:
        day = datetime.strptime(value['date'], '%Y-%m-%d')
    except ValueError:
        return None, False
    if value.get('type') == 'datetime' and value.get('time'):
        try:
            hh, mm = (int(x) for x in value['time'].split(':')[:2])
            return day.replace(hour=hh, minute=mm), True
        except ValueError:
            pass
    return day, False


_HREF = re.compile(r'href="(https?://[^"]+)"', re.I)
# Placeholder place names that say nothing about where an event is.
_VAGUE_PLACE = re.compile(r'^(?:various|see description|tba|tbd)\b', re.I)


def parse_elfsight(data, widget):
    """Events of an Elfsight Event Calendar widget. Repeating entries are
    skipped (counted): the calendar surveyed lists each holiday date as its
    own entry, and its only repeats were the farmers market (already a
    recurring event) and a summer car show."""
    try:
        settings = data['data']['widgets'][widget]['data']['settings']
    except (KeyError, TypeError):
        return []
    places = {p.get('id'): p for p in settings.get('locations') or []}
    items, repeats = [], 0
    for ev in settings.get('events') or []:
        if (ev.get('repeatPeriod') or 'noRepeat') != 'noRepeat':
            repeats += 1
            continue
        start, has_time = _elfsight_when(ev.get('start'))
        if not start:
            continue
        end, _ = _elfsight_when(ev.get('end'))
        place = next((places[i] for i in ev.get('location') or [] if i in places), None)
        location = ''
        if place:
            location = ', '.join(p for p in (_clean(place.get('name')),
                                             _clean(place.get('address'))) if p)
        desc_link = _HREF.search(ev.get('description') or '')
        image = (ev.get('coverImage') or {}).get('url') or ''
        items.append({
            'title': _clean(ev.get('name')),
            'start': start, 'end': end, 'all_day': not has_time,
            'location': location,
            'categories': [],
            'link': desc_link.group(1) if desc_link else '',
            'image': image,
            'status': '',
        })
    if repeats:
        print(f"   ({repeats} repeating entries skipped)")
    return items


_FOO_OBJ = re.compile(r"var\s+localObj\s*=\s*'((?:[^'\\]|\\.)*)'", re.S)


def parse_fooevents(page):
    """Events from the FooEvents calendar JSON a WooCommerce page embeds as a
    JavaScript string: var localObj = '{"0": {...}, "1": {...}, ...}';"""
    m = _FOO_OBJ.search(page)
    if not m:
        return []
    try:
        # Two layers: a JS string literal, holding JSON.
        literal = m.group(1).replace("\\'", "'")
        obj = json.loads(json.loads('"' + literal + '"'))
    except ValueError:
        return []
    items = []
    for key, ev in obj.items():
        if not key.isdigit() or not isinstance(ev, dict):
            continue
        try:
            start = datetime.strptime(str(ev.get('start'))[:19], '%Y-%m-%dT%H:%M:%S')
        except ValueError:
            continue
        items.append({
            'title': _clean(ev.get('title')),
            'start': start, 'end': None, 'all_day': bool(ev.get('allDay')),
            'location': _clean(ev.get('location')),
            'categories': [],
            'link': ev.get('url') or '',
            'image': '',
            'status': '',
        })
    return items


_WIX_DATA = re.compile(r'<script[^>]*id="wix-warmup-data"[^>]*>(.*?)</script>', re.S)
_WIX_CANCELED = 3   # Wix event status: 0 scheduled, 1 started, 2 ended, 3 canceled
_WIX_ONLINE = 1     # Wix location type: 0 venue, 1 online


def _wix_utc(value):
    try:
        return eastern_from_utc(datetime.strptime(str(value)[:19], '%Y-%m-%dT%H:%M:%S'))
    except ValueError:
        return None


def parse_wix(page, base_url=''):
    """Events of a Wix Events list, from the JSON a Wix page carries in its
    "wix-warmup-data" script. The events sit a few levels down (appsWarmupData,
    then the app, then the widget), so any dict shaped like an event is taken,
    once per id. Times are UTC ISO stamps. A widget that pages its list says
    hasMore; only the first page is read and the log says so."""
    m = _WIX_DATA.search(page)
    if not m:
        return []
    try:
        data = json.loads(m.group(1))
    except ValueError:
        return []

    found, more = [], False

    def walk(node):
        nonlocal more
        if isinstance(node, dict):
            if 'scheduling' in node and 'title' in node and 'slug' in node:
                found.append(node)
                return
            if node.get('hasMore') is True:
                more = True
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(data)
    items, seen = [], set()
    for ev in found:
        if ev.get('id') in seen:
            continue
        seen.add(ev.get('id'))
        config = (ev.get('scheduling') or {}).get('config') or {}
        if config.get('scheduleTbd'):
            continue
        start = _wix_utc(config.get('startDate'))
        if not start:
            continue
        end = _wix_utc(config.get('endDate')) if config.get('endDate') else None
        loc = ev.get('location') or {}
        if loc.get('type') == _WIX_ONLINE:
            location = 'Online'
        else:
            address = re.sub(r',\s*(?:USA|United States)$', '', _clean(loc.get('address')))
            location = ', '.join(p for p in (_clean(loc.get('name')), address) if p)
        coords = loc.get('coordinates') or {}
        items.append({
            'title': _clean(ev.get('title')),
            'start': start, 'end': end, 'all_day': False,
            'location': location,
            'location_coords': ((coords.get('lat'), coords.get('lng'))
                                if coords.get('lat') is not None else None),
            'categories': [c.get('name', '') for c in ev.get('categories') or []
                           if isinstance(c, dict)],
            'link': (base_url.rstrip('/') + '/event-details/' + ev['slug']) if ev.get('slug') else '',
            'image': (ev.get('mainImage') or {}).get('url') or '',
            'status': 'CANCELLED' if ev.get('status') == _WIX_CANCELED else '',
        })
    if more:
        print("   (the Wix list has more pages; only the first was read)")
    return items


# --------------------------------------------------------------------------
# Filtering and shaping
# --------------------------------------------------------------------------

def _iso_eastern(value):
    """schema.org startDate ('2026-12-27T01:00:00+00:00', or no offset) as
    a naive US Eastern datetime; a date alone counts as all day."""
    value = (value or '').strip()
    if not value:
        return None, False
    if len(value) == 10:
        return datetime.strptime(value, '%Y-%m-%d'), True
    dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if dt.tzinfo is None:
        return dt, False
    utc = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return eastern_from_utc(utc), False


def _jsonld_events(node):
    """Every object typed Event (or a subtype ending in Event) in a JSON-LD
    payload, looking inside lists and @graph."""
    if isinstance(node, list):
        for n in node:
            yield from _jsonld_events(n)
    elif isinstance(node, dict):
        types = node.get('@type')
        types = types if isinstance(types, list) else [types]
        if any(isinstance(t, str) and t.endswith('Event') for t in types):
            yield node
        for key in ('@graph', 'itemListElement', 'item'):
            if key in node:
                yield from _jsonld_events(node[key])


def parse_jsonld(page):
    """Items from the schema.org Event blocks in a page."""
    items = []
    for block in re.findall(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>',
                            page, re.S | re.I):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        for ev in _jsonld_events(data):
            start, all_day = _iso_eastern(ev.get('startDate'))
            if not start:
                continue
            end, _ = _iso_eastern(ev.get('endDate'))
            loc = ev.get('location') or {}
            if isinstance(loc, list):
                loc = loc[0] if loc else {}
            addr = loc.get('address') or {} if isinstance(loc, dict) else {}
            if isinstance(addr, str):
                addr = {'streetAddress': addr}
            place = ', '.join(p for p in (
                _clean(loc.get('name') if isinstance(loc, dict) else ''),
                _clean(addr.get('streetAddress')),
                _clean(addr.get('addressLocality'))) if p)
            image = ev.get('image') or ''
            if isinstance(image, list):
                image = image[0] if image else ''
            if isinstance(image, dict):
                image = image.get('url', '')
            title = html.unescape(str(ev.get('name') or '')).replace("\\'", "'")
            items.append({
                'title': _clean(title),
                'start': start,
                'end': end,
                'all_day': all_day,
                'location': place,
                'location_coords': None,
                'categories': [],
                'link': ev.get('url') or '',
                'image': image if isinstance(image, str) else '',
                'status': ('CANCELLED' if 'cancel' in str(ev.get('eventStatus') or '').lower()
                           else ''),
            })
    return items


def _town_coords(state='PA'):
    """Roster towns of every area config in a state: name (lowercase) ->
    (lat, lng). A config that names no state is in Pennsylvania."""
    towns = {}
    config_dir = os.path.join(REPO, 'config')
    for name in os.listdir(config_dir):
        if not name.endswith('.json'):
            continue
        try:
            with open(os.path.join(config_dir, name), encoding='utf-8') as f:
                cfg = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(cfg, dict) or (cfg.get('state') or 'PA') != state:
            continue
        for town in cfg.get('towns') or []:
            towns[town['name'].lower()] = (town['lat'], town['lng'])
    return towns


def _near(a, b, miles=10):
    try:
        return abs(float(a[0]) - b[0]) * 69 < miles and abs(float(a[1]) - b[1]) * 53 < miles
    except (TypeError, ValueError):
        return False


def _venue(item, feed, towns):
    """(venue name, {"lat", "lng"}) for an item, or None when the item is
    somewhere the area rosters don't know."""
    default = feed.get('venue') or {}
    name = default.get('name', '')
    coords = (default.get('lat'), default.get('lng'))
    location = item.get('location', '')
    state = feed.get('state') or 'PA'

    for place in feed.get('places') or []:
        # "in": "text" looks in the description, where a library says that
        # tonight's talk is really at the school down the road.
        if re.search(place['match'], item.get('text', '') if place.get('in') == 'text'
                     else location, re.I):
            return (place.get('name') or location or name,
                    {'lat': place['lat'], 'lng': place['lng']})
    if feed.get('places_only'):
        return None

    if feed.get('venue_template') and location:
        room = re.sub(feed.get('strip_location') or r'^$', '', location).strip(' ,')
        if room:
            name = feed['venue_template'].format(room=room)
    elif (feed['format'] in ('squarespace', 'squarespace_page', 'elfsight', 'wix', 'tribe') and location
          and not _VAGUE_PLACE.search(location)):
        # These feeds name a place per event; a street address that names a
        # roster town gives its coordinates, and one naming another town
        # means the event is outside the area. The town is the LAST roster
        # name in the address: "Valley Forge Rd, Phoenixville" is Phoenixville.
        name = re.sub(r',?\s*' + state + r'\s*\d{5}$', '', location).strip(' ,')
        found = [(m.start(), t) for t in towns
                 for m in re.finditer(r'\b' + re.escape(t) + r'\b', location.lower())]
        town = max(found)[1] if found else None
        # An address that ends in another state is there, whatever its town
        # is called. (Pennsylvania feeds have always gone by the town alone.)
        elsewhere = re.search(r',\s*(PA|NJ|DE|MD|NY|VA|NC|DC)\b[\s\d-]*$', location)
        if state != 'PA' and elsewhere and elsewhere.group(1) != state:
            return None
        if town:
            coords = towns[town]
        elif re.search(r',\s*[A-Z][a-z]+(?: [A-Z][a-z]+)*,?\s*(?:PA|NJ|DE|MD|NY)\b', location):
            return None
        if item.get('location_coords') and _near(item['location_coords'], coords):
            coords = tuple(float(c) for c in item['location_coords'])

    if coords[0] is None:
        return None
    return name, {'lat': coords[0], 'lng': coords[1]}


def select_items(items, feed, today=None):
    """Apply a feed's filters. Returns (kept, dropped_count)."""
    today = (today or datetime.now()).replace(hour=0, minute=0, second=0, microsecond=0)
    horizon = today + timedelta(days=int(feed.get('horizon_days', HORIZON_DAYS)))
    include = {c.lower() for c in feed.get('include_categories') or []}
    exclude = {c.lower() for c in feed.get('exclude_categories') or []}
    title_re = re.compile(feed['exclude_title'], re.I) if feed.get('exclude_title') else None
    text_re = re.compile(feed['exclude_text'], re.I) if feed.get('exclude_text') else None
    where_re = re.compile(feed['require_location'], re.I) if feed.get('require_location') else None

    skip_dates = set(feed.get('skip_dates') or [])
    link_re = re.compile(feed['exclude_link'], re.I) if feed.get('exclude_link') else None
    kept = []
    for it in items:
        for pattern, last_day in (feed.get('run_ends') or {}).items():
            if it.get('end') and re.search(pattern, it['title'], re.I):
                it['end'] = min(it['end'], datetime.strptime(last_day, '%Y-%m-%d'))
        cats = {c.lower() for c in it.get('categories') or []}
        last = it.get('end') or it['start']
        if (not it['title'] or last < today or it['start'] >= horizon
                or it.get('status') in ('CANCELLED', 'SOLD OUT') or _CANCELLED.search(it['title'])
                or _ONLINE.search(it.get('location', ''))
                or (include and not cats & include) or (cats & exclude)
                or it['start'].strftime('%Y-%m-%d') in skip_dates
                or (link_re and link_re.search(it.get('link') or ''))
                or (title_re and title_re.search(it['title']))
                or (text_re and text_re.search(it.get('text') or ''))
                or (where_re and not where_re.search(it.get('location', '')))):
            continue
        kept.append(it)

    limit = feed.get('max_repeats')
    if limit:
        counts = {}
        for it in kept:
            counts[repeat_key(it['title'])] = counts.get(repeat_key(it['title']), 0) + 1
        kept = [it for it in kept if counts[repeat_key(it['title'])] <= int(limit)]

    return kept, len(items) - len(kept)


def to_event(item, feed, towns):
    """One pipeline event (the shape every scraper writes), or None."""
    placed = _venue(item, feed, towns)
    if not placed:
        return None
    venue_name, location = placed
    start, end = item['start'], item.get('end')
    # A same-day end is a time range, not a run; only a later date makes one.
    # Neither does a late show that lets out at midnight or after (opt in).
    run_end = end if end and end.date() > start.date() else None
    if (run_end and feed.get('late_shows') and not item.get('all_day')
            and end - start <= timedelta(hours=8)):
        run_end = None

    category = feed.get('category') or next(
        (c for pattern, c in (feed.get('title_category') or {}).items()
         if re.search(pattern, item['title'], re.I)), None)
    if not category:
        # The feed's own categories first ("Preschool" is Kids & Family
        # whatever the title says), then the title rules West Chester uses.
        cats = ', '.join(item.get('categories') or [])
        category = next((c for pattern, c in (feed.get('category_map') or {}).items()
                         if cats and re.search(pattern, cats, re.I)), None)
    if not category:
        category = next((c for pattern, c in _TITLE_RULES if pattern.search(item['title'])),
                        None) or _category(item['title'])
        if category == 'Community Event' and feed.get('default_category'):
            category = feed['default_category']
    attributes = {
        'category': category,
        'vibes': list(feed.get('vibes') or []),
    }
    time_label = _time_label(start, item.get('all_day'))
    if run_end and feed.get('run_time_label'):
        time_label = feed['run_time_label']
    if time_label:
        attributes['time'] = time_label
    if re.search(r'\bfree\b', item['title'], re.I):
        attributes['price'] = 'Free'

    return {
        'id': f"{feed['id']}_{_slug(item['title'])}_{start:%Y%m%d%H%M}",
        'type': 'event',
        'title': item['title'],
        'venue_info': {'name': venue_name, 'location': location},
        'raw_date_string': _raw_date_string(start, run_end),
        'attributes': attributes,
        'media': {'image': item.get('image') or ''},
        'action_link': item.get('link') or feed.get('link') or feed.get('url', ''),
    }


def build_events(items, feed, today=None):
    """Filter a feed's items and shape them as pipeline events."""
    for old, new in (feed.get('title_fixes') or {}).items():
        for it in items:
            it['title'] = it['title'].replace(old, new)
    if feed.get('strip_title'):
        for it in items:
            it['title'] = re.sub(feed['strip_title'], '', it['title']).strip()
    if feed.get('recase'):
        from scrapers.delaware_venues import recase
        for it in items:
            if len(it['title'].split()) > 2:   # a short one may be initials
                it['title'] = recase(it['title'])
    kept, dropped = select_items(items, feed, today=today)
    towns = _town_coords(feed.get('state') or 'PA')
    events, seen, days, outside = [], set(), {}, 0
    for it in kept:
        ev = to_event(it, feed, towns)
        if not ev:
            outside += 1
            continue
        if ev['id'] in seen:
            continue
        seen.add(ev['id'])
        if feed.get('join_same_day'):
            # A matinee and an evening show: one listing, both times. (The
            # merge step would otherwise keep one and lose the other.)
            first = days.setdefault((ev['title'].lower(), ev['raw_date_string'],
                                     ev['venue_info']['name']), ev)
            had, new = (e['attributes'].get('time', '') for e in (first, ev))
            if first is not ev and had and new:
                first['attributes']['time'] = f'{had} & {new}'
                continue
        events.append(ev)
    events.sort(key=lambda e: e['id'].rsplit('_', 1)[-1])
    return events, dropped, outside


# --------------------------------------------------------------------------
# Fetch and write
# --------------------------------------------------------------------------

_last_request = {}   # host -> when it was last asked, for crawl_delay
_downloads = {}      # url -> response, for feeds that ask to be spaced out


def _get(feed, url, params, headers):
    """GET, spaced out per host when the feed sets crawl_delay."""
    delay = float(feed.get('crawl_delay') or 0)
    if not delay:
        return requests.get(url, params=params, headers=headers, timeout=TIMEOUT)
    key = (url, repr(params))
    if key not in _downloads:
        host = urlsplit(url).netloc
        wait = _last_request.get(host, float('-inf')) + delay - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        try:
            _downloads[key] = requests.get(url, params=params, headers=headers, timeout=TIMEOUT)
        finally:
            _last_request[host] = time.monotonic()
    return _downloads[key]


def fetch_items(feed):
    """Download a feed and parse it. Raises on HTTP or format trouble."""
    fmt = feed['format']
    headers = dict(BROWSER_HEADERS)
    if fmt in ('squarespace', 'elfsight'):
        headers['Accept'] = 'application/json'
    url = feed['url']
    params = None
    if fmt == 'elfsight':
        params = {'page': url, 'w': feed['widget']}
        url = 'https://core.service.elfsight.com/p/boot/'
    elif fmt == 'squarespace' and 'format=json' not in url:
        url += ('&' if '?' in url else '?') + 'format=json'
    elif fmt == 'tribe':
        return _fetch_tribe(feed, headers)
    elif fmt == 'fooevents':
        # The page is cached by the site, and an old copy lacks the newest
        # shows (SoulJoel's, 2026-12-29: 16 missing). A new address each run
        # gets the current page.
        params = {'fresh': datetime.now(timezone.utc).strftime('%Y%m%d%H%M')}

    elif fmt == 'reader':
        return _read_page(feed, headers)

    response = _get(feed, url, params, headers)
    if response.status_code != 200:
        raise ValueError(f"HTTP {response.status_code}")

    if fmt == 'ics':
        if 'BEGIN:VCALENDAR' not in response.text[:500]:
            raise ValueError('not an iCalendar feed')
        return parse_ics(response.text)
    if fmt == 'squarespace':
        base = re.match(r'https?://[^/]+', feed['url']).group(0)
        return parse_squarespace(response.json(), base)
    if fmt == 'squarespace_page':
        base = re.match(r'https?://[^/]+', feed['url']).group(0)
        return parse_squarespace_page(response.text, base)
    if fmt == 'elfsight':
        return parse_elfsight(response.json(), feed['widget'])
    if fmt == 'fooevents':
        return parse_fooevents(response.text)
    if fmt == 'wix':
        base = re.match(r'https?://[^/]+', feed['url']).group(0)
        return parse_wix(response.text, base)
    if fmt == 'jsonld':
        return parse_jsonld(response.text)
    raise ValueError(f"unknown feed format {fmt!r}")


def _read_page(feed, headers):
    """A venue's own page, through its reader in scrapers/delaware_venues.py."""
    from scrapers.delaware_venues import READERS

    def get(url):
        response = _get(feed, url, None, headers)
        if response.status_code != 200:
            raise ValueError(f"HTTP {response.status_code}")
        return response.text
    return READERS[feed['reader']](feed, get)


def _fetch_tribe(feed, headers, max_pages=5):
    """Page through The Events Calendar REST API from today on."""
    api = feed['url'].rstrip('/') + '/wp-json/tribe/events/v1/events'
    params = {'start_date': date.today().isoformat(), 'per_page': 50, 'page': 1}
    headers = dict(headers, Accept='application/json')
    pages = []
    while params['page'] <= max_pages:
        response = _get(feed, api, dict(params), headers)
        if response.status_code != 200:
            if pages:
                break
            raise ValueError(f"HTTP {response.status_code}")
        data = response.json()
        pages.append(data)
        if params['page'] >= int(data.get('total_pages') or 1):
            break
        params['page'] += 1
    return parse_tribe(pages)


def scrape_feed(output_file, feed):
    """Read one published calendar into a scraped events file."""
    print(f">> Reading {feed['id']} ({feed['format']}) from {feed['url']}...")
    try:
        items = fetch_items(feed)
    except (requests.RequestException, ValueError) as e:
        print(f"   ! {feed['id']}: {e}")
        _fallback(output_file)
        return

    # Nothing parsed at all means the format moved or a wall served a shell;
    # keep the last good file. Items that all filter out is a real answer.
    if not items:
        print(f"   ! {feed['id']}: feed loaded but nothing could be read from it")
        _fallback(output_file)
        return

    events, dropped, outside = build_events(items, feed)
    os.makedirs(os.path.dirname(output_file) or '.', exist_ok=True)
    with open(output_file, 'w', encoding='utf-8') as f:
        json.dump(events, f, indent=2, ensure_ascii=False)
    print(f">> Done! {feed['id']}: {len(events)} events from {len(items)} entries "
          f"({dropped} filtered, {outside} outside the area)")


def _fallback(output_file):
    if os.path.exists(output_file):
        print(f"   Using cached {output_file}")
    else:
        os.makedirs(os.path.dirname(output_file) or '.', exist_ok=True)
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump([], f)
        print(f"   Wrote empty {output_file}")
