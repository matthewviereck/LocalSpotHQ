"""Readers for Delaware venues that publish a clean events page of their own
design (surveyed 2026-12-29; vault: LocalSpot Delaware Areas 2026-12-29).

Each reader takes (feed, get) and returns the same "items" the shared
calendar parsers return, so every feed setting documented in
scrapers/calendar_feeds.py (exclude_title, places, horizon_days, the last good
fallback, the health check) works for them too. A feed picks one with

    "format": "reader", "reader": "operadelaware"

and get(url) is the shared download, which honors the feed's crawl_delay.
"""

import re
from datetime import datetime

from bs4 import BeautifulSoup

_SMALL = {'w/', 'a', 'an', 'and', 'at', 'by', 'for', 'from', 'in', 'of', 'on', 'or', 'the', 'to', 'with'}
_KEEP = {'dj', 'ii', 'iii', 'iv', 'usa', 'uk', 'nyc', 'tv', 'abba', 'u2', 'r&b', 'elo'}


def _text(node):
    return re.sub(r'\s+', ' ', node.get_text(' ')).strip() if node else ''


def _item(title, start, end=None, timed=True, location='', link='', image=''):
    return {'title': title, 'start': start, 'end': end, 'all_day': not timed,
            'location': location, 'categories': [], 'link': link, 'image': image,
            'status': ''}


def recase(title):
    """'A BEAUTIFUL NOISE: THE MUSICAL' -> 'A Beautiful Noise: The Musical'.
    A title that already has lower case letters is left alone."""
    if title != title.upper():
        return title
    out, start = [], True
    for word in title.split():
        bare = word.strip('.,:;!?()"').lower()
        if bare in _KEEP:
            out.append(word)
        elif bare in _SMALL and not start:
            out.append(word.lower())
        else:
            low = word.lower()
            out.append(re.sub(r"(^|[-/(\"&.])([a-z])", lambda m: m.group(1) + m.group(2).upper(), low))
        start = word.endswith((':', '-', '–', '!', '?'))
    return ' '.join(out)


# --------------------------------------------------------------------------
# The Grand Opera House, The Playhouse on Rodney Square, The Baby Grand
# --------------------------------------------------------------------------

_GRAND = 'https://www.thegrandwilmington.org'
_PRESENTS = re.compile(r'^.{3,60}?\bPRESENTS?:?\s+(?=\S)', re.I)


def _grand_day(text):
    m = re.search(r'([A-Z][a-z]{2}), (\d{1,2}), (\d{4})', text)
    return datetime.strptime(' '.join(m.groups()), '%b %d %Y') if m else None


def parse_grand_list(page):
    """(items, page numbers linked) from one page of the ticket list. Dates
    are printed as 'Fri, Jan, 08, 2027', or two of them joined by ' - '."""
    soup = BeautifulSoup(page, 'html.parser')
    items = []
    for card in soup.select('div.match-height'):
        anchor = card.select_one('a[href^="/productions/"]')
        name = _text(card.select_one('div.production-name'))
        days = [_grand_day(d) for d in
                _text(card.select_one('span.production-date-range')).split(' - ')]
        if not anchor or not name or not days[0]:
            continue
        hall = card.select_one('div.date-location')
        if hall and hall.b:
            hall.b.extract()
        image = card.select_one('img[src]')
        items.append(_item(
            recase(_PRESENTS.sub('', name)), days[0],
            days[-1] if len(days) > 1 else None, timed=False, location=_text(hall),
            link=_GRAND + anchor['href'], image=image['src'] if image else ''))
    pages = {int(n) for a in soup.select('a[href*="page="]')
             for n in re.findall(r'page=(\d+)', a['href'])}
    return items, pages


def parse_grand_times(page):
    """Performances on a show page, printed 'Fri, Jan/08/27' then '08:00PM'."""
    return [datetime.strptime(f'{d} {t}', '%b/%d/%y %I:%M%p') for d, t in re.findall(
        r'[A-Z][a-z]{2}, ([A-Z][a-z]{2}/\d{2}/\d{2})\s+(\d{2}:\d{2}[AP]M)',
        BeautifulSoup(page, 'html.parser').get_text(' '))]


def grand_wilmington(feed, get):
    items, pages = parse_grand_list(get(feed['url']))
    for n in sorted(p for p in pages if 1 < p <= 8):
        items += parse_grand_list(get(f"{feed['url']}?page={n}"))[0]
    out = []
    for it in items:
        out.append(it)
        if it['end']:
            continue   # a run has several start times; list it by its dates
        shows = [s for s in parse_grand_times(get(it['link']))
                 if s.date() == it['start'].date()]
        if shows:
            it.update(start=shows[0], all_day=False)
            out += [{**it, 'start': s} for s in shows[1:]]   # a second show that day
    return out


# --------------------------------------------------------------------------
# OperaDelaware, Market Street Music
# --------------------------------------------------------------------------

def parse_operadelaware(page):
    """Rows carry their facts as data-start, data-title, data-loc."""
    items = []
    for row in BeautifulSoup(page, 'html.parser').select('li.od-cal-row[data-start]'):
        stamp = lambda key: (datetime.strptime(row[key], '%Y%m%dT%H%M%S')  # noqa: E731
                             if row.get(key) else None)
        items.append(_item('OperaDelaware: ' + row['data-title'], stamp('data-start'),
                           stamp('data-end'), location=row.get('data-loc', ''),
                           link=row.get('data-url', '')))
    return items


def operadelaware(feed, get):
    return parse_operadelaware(get(feed['url']))


def parse_market_street_music(page):
    """The noon concerts print no year, but every concert's own address does:
    /concerts/2027/03/11/minas. The printed weekday has to agree with it."""
    items = []
    for card in BeautifulSoup(page, 'html.parser').select('div.event-item'):
        anchor = card.select_one('a.learn-more[href]')
        when = _text(card.select_one('div.date'))
        day = re.search(r'/concerts/(\d{4})/(\d{2})/(\d{2})/', anchor['href']) if anchor else None
        clock = re.search(r'(\d{1,2}):(\d{2})\s*([ap])\.?m', when, re.I)
        if not day or not clock:
            continue
        start = datetime(*(int(g) for g in day.groups()),
                         int(clock.group(1)) % 12 + (12 if clock.group(3).lower() == 'p' else 0),
                         int(clock.group(2)))
        if not when.startswith(start.strftime('%A')):
            continue
        items.append(_item('Market Street Music: ' + _text(card.select_one('h3')),
                           start, link=anchor['href']))
    return items


def market_street_music(feed, get):
    return parse_market_street_music(get(feed['url']))


# --------------------------------------------------------------------------
# Milton Theatre
# --------------------------------------------------------------------------

def parse_milton_theatre(page):
    """One long list with a heading per month ('January 2027'), which is where
    the year is; the dates themselves read 'Sat, Jan 02'. A date whose weekday
    doesn't fit that year is dropped rather than guessed at."""
    items, year = [], None
    soup = BeautifulSoup(page, 'html.parser')
    for node in soup.select('.rhp-events-list-separator-month, .rhpSingleEvent'):
        if 'rhp-events-list-separator-month' in node.get('class', []):
            m = re.search(r'\d{4}', _text(node))
            year = m.group(0) if m else None
            continue
        title = _text(node.select_one('.rhp-event__title--list'))
        # The night's date alone: "Fri, Jan 08 - Sun, Jan 10" is a festival.
        days = re.findall(r'([A-Z][a-z]{2}), ([A-Z][a-z]{2}) (\d{1,2})', _text(node.select_one('#eventDate')))
        if not year or not title or not days:
            continue
        dates = [datetime.strptime(f'{mon} {day} {year}', '%b %d %Y') for _, mon, day in days]
        if len(dates) > 1 and dates[-1] < dates[0]:   # over New Year
            dates[-1] = dates[-1].replace(year=dates[-1].year + 1)
        if any(d.strftime('%a') != dow for d, (dow, _, _) in zip(dates, days)):
            continue
        clock = _text(node.select_one('.rhp-event__time-text--list'))
        m = re.search(r'(?:Show|Start)s?:\s*(\d{1,2})(?::(\d{2}))?\s*([ap])m', clock, re.I)
        start = dates[0]
        if m:
            start = start.replace(hour=int(m.group(1)) % 12 + (12 if m.group(3).lower() == 'p' else 0),
                                  minute=int(m.group(2) or 0))
        anchor = node.select_one('a#eventTitle[href]') or node.select_one('a.url[href]')
        image = node.select_one('img.eventListImage[src]')
        items.append(_item(title, start, dates[-1] if len(dates) > 1 else None, timed=bool(m),
                           link=anchor['href'] if anchor else '', image=image['src'] if image else ''))
        if re.search(r'\bsold out\b', _text(node), re.I):
            items[-1]['status'] = 'SOLD OUT'
    return items


_PERFORMANCE = re.compile(
    r'\s*[-\u2013]\s*(?:matinee|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b', re.I)


def join_runs(items, gap_days=1):
    """Nights in a row are one listing; the next weekend is the next listing,
    so nobody is told a Thursday to Sunday show plays on a Tuesday. The
    joined run carries no start time when matinees and evenings differ, and
    loses the "- MATINEE" tag some of its nights wear."""
    out, open_runs = [], {}
    for it in sorted(items, key=lambda i: i['start']):
        if it['status']:
            continue   # a sold out night never opens or extends a run
        it['title'] = _PERFORMANCE.sub('', it['title']).strip()
        last = open_runs.get(it['title'].lower())
        day = it['end'] or it['start']
        if last and (it['start'].date() - (last['end'] or last['start']).date()).days <= gap_days:
            if day.date() != last['start'].date():
                last['end'] = day.replace(hour=0, minute=0)
            if it['start'].time() != last['start'].time():
                last['all_day'] = True
            last['shows'].append(it['start'])
            continue
        it['shows'] = [it['start']]
        open_runs[it['title'].lower()] = it
        out.append(it)
    # Two shows on a single day keep their own times, to be listed together.
    return [{**it, 'start': s, 'all_day': False} if len(starts) > 1 else it
            for it in out
            for starts in ([it['start']] if it['end'] else sorted(set(it['shows'])),)
            for s in starts]


def milton_theatre(feed, get):
    return join_runs(parse_milton_theatre(get(feed['url'])))


READERS = {f.__name__: f for f in (grand_wilmington, operadelaware, market_street_music,
                                   milton_theatre)}
