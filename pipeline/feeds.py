"""Generate SEO/subscription artifacts from formatted events:
- this-weekend/index.html : crawlable static page of the upcoming weekend
- events.ics              : subscribable calendar feed
"""

import json
import os
import hashlib
import html
import re
from datetime import datetime, time, timedelta, date
from pipeline.analytics import GA_SNIPPET
from pipeline.geo import in_area, in_state, state_code
from pipeline.clusters import cluster_line, town_chips_html
from pipeline.livedates import day_groups_script
from pipeline.snowday import eastern_offset, to_utc

TBA_SENTINEL = 9999999999


def _event_date(ev):
    """Calendar date of an event (None for undated)."""
    ts = ev.get('_sort_date', TBA_SENTINEL)
    if ts == TBA_SENTINEL:
        return None
    return datetime.fromtimestamp(ts).date()


def _event_end(ev):
    """Last day of a multi-day run, else the event's own date (None if undated)."""
    try:
        return date.fromisoformat(ev.get('end_iso') or '')
    except ValueError:
        return _event_date(ev)


# "7 PM", "5:30pm-8:30pm", "10:00 AM or 1:00 PM". Anchored: "Sat 10 AM-5 PM"
# and "Evening" are shown to people but never turned into a clock time, and
# neither is "6-9pm", whose 6 has no AM or PM of its own.
_CLOCK_START = re.compile(r'^(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m\b', re.I)


def start_iso(ev):
    """startDate for structured data. The date, plus the start time with its
    Eastern offset when the listing states one a machine can read; a
    multi-day run stays a plain date, since its hours vary by day."""
    d = _event_date(ev)
    if d is None:
        return None
    m = _CLOCK_START.match((ev.get('time') or '').strip())
    if not m or _event_end(ev) != d:
        return d.isoformat()
    hour, minute = int(m.group(1)), int(m.group(2) or 0)
    if not 1 <= hour <= 12 or minute > 59:
        return d.isoformat()
    hour = hour % 12 + (12 if m.group(3).lower() == 'p' else 0)
    local = datetime.combine(d, time(hour, minute))
    offset = int(eastern_offset(to_utc(local)).total_seconds() // 3600)
    return f"{local.isoformat()}-{-offset:02d}:00"


def weekend_range(today=None):
    """Upcoming Fri-Sun, or the current weekend if today is Fri/Sat/Sun."""
    today = today or date.today()
    dow = today.weekday()  # Mon=0 .. Sun=6
    if dow >= 4:  # Fri/Sat/Sun
        friday = today - timedelta(days=dow - 4)
    else:
        friday = today + timedelta(days=4 - dow)
    return friday, friday + timedelta(days=2)


def weekend_events(events, today=None):
    """Dated events falling on the upcoming weekend (today onwards). A run
    that is open over the weekend is listed once, on its first open day."""
    friday, sunday = weekend_range(today)
    today = today or date.today()
    start = max(friday, today)
    picked = []
    for ev in events:
        d = _event_date(ev)
        if d and d <= sunday and _event_end(ev) >= start:
            picked.append((max(d, start), ev))
    picked.sort(key=lambda p: (p[0], p[1]['title'].lower()))
    return friday, sunday, picked


def _case_note(cases_file, base_url):
    """One line pointing at the weekend case while one is live. It sits after
    the event list so the Thursday post task, which reads this page's events
    by day, never mistakes it for an event."""
    from pipeline.cases import live_case
    case = live_case(cases_file)
    if not case:
        return ''
    return (f'<p>&#128270; <a href="{base_url}/weekend-case/">The weekend case: '
            f'{html.escape(case["title"])}</a>. {html.escape(case["teaser"])} About ten minutes.</p>\n')


def generate_this_weekend_page(events_file, output_dir, area_config, cases_file=None):
    # imported here: event_pages imports this module
    from pipeline.event_pages import signup_card
    with open(events_file, 'r', encoding='utf-8') as f:
        events = json.load(f)

    area_name = area_config['name']
    base_url = area_config['meta']['canonical_url'].rstrip('/')
    canonical = f"{base_url}/this-weekend/"
    # The generated weekend card (pipeline/social_card.py) beats a generic
    # stock photo when this page gets shared
    og_image = f"{base_url}/weekend-card.png"

    friday, sunday, picked = weekend_events(events)
    fri_label = f"{friday.strftime('%B')} {friday.day}"
    sun_label = f"{sunday.day}" if friday.month == sunday.month else f"{sunday.strftime('%B')} {sunday.day}"
    range_label = f"{fri_label}–{sun_label}, {sunday.year}"

    # "Things to do in <town> this weekend" is the highest-intent query this
    # site can answer, so the title must survive Google's ~60-char cut. The
    # full "(August 28-30, 2026) | LocalSpot" tail pushed it to 74 and got
    # truncated away; a short month and no year keep the phrase intact.
    short_fri = f"{friday.strftime('%b')} {friday.day}"
    short_sun = (f"{sunday.day}" if friday.month == sunday.month
                 else f"{sunday.strftime('%b')} {sunday.day}")
    title = f"Things to Do {in_area(area_config)} This Weekend: {short_fri}–{short_sun}"
    description = (f"{len(picked)} events happening {in_area(area_config) if area_config.get('in_phrase') else 'in and around ' + in_state(area_name, area_config, ' ')} this weekend, "
                   f"{range_label}: festivals, live music, markets, family activities. Updated daily.")

    # Group by day
    by_day = {}
    for d, ev in picked:
        by_day.setdefault(d, []).append(ev)

    sections = []
    for d in sorted(by_day):
        rows = []
        for ev in by_day[d]:
            t = html.escape(ev['title'])
            loc = html.escape(ev.get('loc', ''))
            typ = html.escape(ev.get('type', ''))
            link = ev.get('link', '')
            title_html = f'<a href="{html.escape(link)}" rel="nofollow">{t}</a>' if link else t
            when = html.escape((ev.get('time') or '').strip())
            meta = ' &middot; '.join(x for x in (when, loc, typ if typ != 'Event' else '') if x)
            town = html.escape(ev.get('town') or '')
            end = _event_end(ev)
            open_until = f' data-end="{end.isoformat()}"' if end > d else ''
            rows.append(f'<li data-town="{town}"{open_until}><strong>{title_html}</strong><br><span class="meta">{meta}</span></li>')
        day_label = d.strftime('%A, %B %d').replace(' 0', ' ')
        sections.append(f'<section class="day" data-day="{d.isoformat()}">\n<h2>{day_label}</h2>\n<ul>\n' + '\n'.join(rows) + '\n</ul>\n</section>')

    # Town clusters (pipeline/clusters.py): name the towns the area covers
    # and let a reader narrow the list to theirs. Display only; the title
    # keeps the hub town, which is what people search.
    counts = {}
    for _, ev in picked:
        t = ev.get('town') or ''
        if t:
            counts[t] = counts.get(t, 0) + 1
    chips = town_chips_html(area_config, counts)
    around = cluster_line(area_config)
    around_html = f'<p class="meta">{html.escape(around)}</p>\n' if around else ''

    if not sections:
        sections = [f'<p>No events listed for this weekend yet — check the <a href="{base_url}/">full {area_name} events calendar</a>.</p>']

    # JSON-LD ItemList of Events
    items = []
    for i, (d, ev) in enumerate(picked, 1):
        item = {
            "@type": "ListItem",
            "position": i,
            "item": {
                "@type": "Event",
                "name": ev['title'],
                "startDate": start_iso(ev),
                "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode",
                "location": {"@type": "Place", "name": ev.get('loc', area_name),
                             "address": {"@type": "PostalAddress", "addressRegion": state_code(area_config), "addressCountry": "US"}}
            }
        }
        if ev.get('end_iso'):
            item['item']['endDate'] = ev['end_iso']
        if ev.get('link'):
            item['item']['url'] = ev['link']
        items.append(item)
    json_ld = json.dumps({
        "@context": "https://schema.org",
        "@type": "ItemList",
        "name": title,
        "numberOfItems": len(picked),
        "itemListElement": items
    }, ensure_ascii=False)

    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
{GA_SNIPPET}
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{html.escape(title)}</title>
<meta name="description" content="{html.escape(description)}">
<meta name="robots" content="index, follow">
<link rel="canonical" href="{canonical}">
<meta property="og:type" content="website">
<meta property="og:url" content="{canonical}">
<meta property="og:title" content="{html.escape(title)}">
<meta property="og:description" content="{html.escape(description)}">
<meta property="og:image" content="{og_image}">
<meta name="twitter:card" content="summary_large_image">
<script type="application/ld+json">{json_ld}</script>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Archivo:wght@500;600;700&family=Newsreader:opsz,wght@6..72,400;6..72,600&display=swap">
<link rel="icon" type="image/png" sizes="192x192" href="../icon-192.png">
<link rel="apple-touch-icon" href="../icon-180.png">
<link rel="stylesheet" href="../localspot.css">
<style>
body{{max-width:var(--wrap);margin:0 auto;padding:24px 16px}}
.crumb{{font-size:13px;color:var(--ink-faint)}}
.crumb a{{color:var(--ink-faint);text-decoration:none}}
a{{color:var(--cool)}}
.town-chips{{display:flex;flex-wrap:wrap;gap:6px;margin:12px 0 4px}}
.town-chips .chip{{font:inherit;font-size:13px;padding:5px 10px;border-radius:999px;
border:1px solid var(--rule);background:transparent;color:var(--ink);cursor:pointer}}
.town-chips .chip.on{{background:var(--ink);color:var(--paper);border-color:var(--ink)}}
footer{{margin-top:32px;padding-top:16px;border-top:1px solid var(--rule);
color:var(--ink-faint);font-size:13px}}
</style>
</head>
<body>
<h1>Things to Do {html.escape(in_area(area_config))} This Weekend</h1>
<p class="sub">{range_label} &middot; <span id="day-count">{len(picked)} events</span> &middot; updated daily</p>
{around_html}{chips}
{os.linesep.join(sections)}
{day_groups_script()}
<a class="cta" href="{base_url}/">See all {html.escape(area_name)} events &rarr;</a>
{signup_card(area_config, 'this-weekend')}
{_case_note(cases_file, base_url)}<p><a href="{base_url}/events.ics">&#128197; Subscribe to the {html.escape(area_name)} events calendar</a></p>
<footer>LocalSpot &middot; generated {datetime.now().strftime('%Y-%m-%d')}</footer>
</body>
</html>
"""
    out_dir = os.path.join(output_dir, 'this-weekend')
    os.makedirs(out_dir, exist_ok=True)
    out_file = os.path.join(out_dir, 'index.html')
    with open(out_file, 'w', encoding='utf-8') as f:
        f.write(page)
    print(f">> This Weekend page: {len(picked)} events -> {out_file}")
    return out_file


def _ics_escape(text):
    return (text.replace('\\', '\\\\').replace(';', '\\;')
                .replace(',', '\\,').replace('\n', '\\n'))


def _ics_fold(line):
    """Fold lines >75 octets per RFC 5545."""
    out = []
    while len(line.encode('utf-8')) > 73:
        cut = 73
        while len(line[:cut].encode('utf-8')) > 73:
            cut -= 1
        out.append(line[:cut])
        line = ' ' + line[cut:]
    out.append(line)
    return '\r\n'.join(out)


def generate_ics(events_file, output_dir, area_config):
    with open(events_file, 'r', encoding='utf-8') as f:
        events = json.load(f)

    area_name = area_config['name']
    now_utc = datetime.utcnow().strftime('%Y%m%dT%H%M%SZ')

    lines = [
        'BEGIN:VCALENDAR',
        'VERSION:2.0',
        'PRODID:-//LocalSpot HQ//' + area_name + ' Events//EN',
        'CALSCALE:GREGORIAN',
        'METHOD:PUBLISH',
        f'X-WR-CALNAME:{_ics_escape(area_name)} Events (LocalSpot)',
        'X-WR-TIMEZONE:America/New_York',
    ]

    count = 0
    for ev in events:
        d = _event_date(ev)
        if not d:
            continue
        uid = hashlib.md5((ev['title'] + d.isoformat()).encode('utf-8')).hexdigest()
        lines.append('BEGIN:VEVENT')
        lines.append(f'UID:{uid}@localspothq.com')
        lines.append(f'DTSTAMP:{now_utc}')
        lines.append(f'DTSTART;VALUE=DATE:{d.strftime("%Y%m%d")}')
        lines.append(f'DTEND;VALUE=DATE:{(_event_end(ev) + timedelta(days=1)).strftime("%Y%m%d")}')
        lines.append(_ics_fold(f'SUMMARY:{_ics_escape(ev["title"])}'))
        if ev.get('loc'):
            lines.append(_ics_fold(f'LOCATION:{_ics_escape(ev["loc"])}'))
        if ev.get('link'):
            lines.append(_ics_fold(f'URL:{ev["link"]}'))
        lines.append('END:VEVENT')
        count += 1

    lines.append('END:VCALENDAR')

    out_file = os.path.join(output_dir, 'events.ics')
    with open(out_file, 'w', encoding='utf-8', newline='') as f:
        f.write('\r\n'.join(lines) + '\r\n')
    print(f">> ICS feed: {count} events -> {out_file}")
    return out_file
