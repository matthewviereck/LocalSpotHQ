"""Two area sections, each a static page:

- /<area>/weather/ : the National Weather Service forecast for the area,
  read at build time, plus live alerts the visitor's browser reads itself.
- /<area>/kids/    : what is on for kids, the snow day chance, summer camps
  and the family guides, gathered from data the build already has.

Each is written only when the area config turns it on (weather_page.enabled,
kids_page.enabled).
"""

import html
import json
import os
import re
from datetime import date, datetime, timedelta, timezone

from pipeline.analytics import GA_SNIPPET
from pipeline.geo import in_area, in_state
from pipeline.feeds import _event_date, _event_end
from pipeline.livedates import DATES_JS, day_groups_script
from pipeline.snowday import _clock, _get_json, _long_date, is_school_day, to_local

KIDS_DAYS_AHEAD = 30
KIDS_EVENT_LIMIT = 40

KID_EVENT_WORDS = re.compile(
    r"\b(kids|child(?:ren)?(?:'s)?|famil(?:y|ies)|toddlers?|tots?|preschool(?:ers)?|"
    r"story ?times?|santa|teens?|tweens?|youth|puppets?|egg hunt|trick or treat|"
    r"all ages|scouts?|lego|magic show)\b", re.I)
KID_GUIDE_WORDS = re.compile(
    r"\b(kids|famil(?:y|ies)|sledding|skating|camps?|playgrounds?)\b", re.I)


def weather_on(area_config):
    return bool(((area_config or {}).get('weather_page') or {}).get('enabled'))


def kids_on(area_config):
    return bool(((area_config or {}).get('kids_page') or {}).get('enabled'))


def snow_day_on(area_config):
    snow = (area_config or {}).get('snow_day') or {}
    return bool(snow.get('enabled') and snow.get('districts'))


def area_point(area_config):
    """Where the area's forecast is read: the first town on the roster."""
    for town in area_config.get('towns', []):
        if 'lat' in town and 'lng' in town:
            return town['lat'], town['lng']
    return None


# ---------- shared page shell ----------

def _shell(title, description, canonical, json_ld, body, css=''):
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
{GA_SNIPPET}
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{html.escape(title)} | LocalSpot</title>
<meta name="description" content="{html.escape(description)}">
<meta name="robots" content="index, follow">
<link rel="canonical" href="{canonical}">
<script type="application/ld+json">{json.dumps(json_ld, ensure_ascii=False)}</script>
<meta property="og:type" content="website">
<meta property="og:site_name" content="LocalSpot">
<meta property="og:url" content="{canonical}">
<meta property="og:title" content="{html.escape(title)}">
<meta property="og:description" content="{html.escape(description)}">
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
h1{{font-size:clamp(26px,5vw,36px);margin-bottom:4px}}
h2{{font-family:var(--display);font-size:21px;margin:26px 0 8px}}
.sub{{color:var(--ink-soft);margin-top:2px;font-size:15px}}
.box{{display:block;border:1px solid var(--rule);border-radius:var(--radius-lg);
padding:14px 16px;margin:12px 0;text-decoration:none;color:inherit}}
.box b{{font-family:var(--display);font-size:18px;color:var(--cool)}}
.box span{{display:block;font-size:15px;color:var(--ink-soft);margin-top:2px}}
.fine{{font-size:14px;color:var(--ink-soft)}}
footer{{margin-top:32px;padding-top:16px;border-top:1px solid var(--rule);
color:var(--ink-faint);font-size:13px}}
{css}
</style>
</head>
<body>
{body}
</body>
</html>
"""


def _json_ld(title, description, canonical, base_url, area_name, crumb, updated):
    return [{
        "@context": "https://schema.org", "@type": "WebPage", "name": title,
        "description": description, "url": canonical,
        "dateModified": updated.date().isoformat(),
        "publisher": {"@type": "Organization", "name": "LocalSpot", "url": "https://www.localspothq.com/"},
    }, {
        "@context": "https://schema.org", "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": f"LocalSpot {area_name}", "item": f"{base_url}/"},
            {"@type": "ListItem", "position": 2, "name": crumb, "item": canonical}],
    }]


def _box(href, heading, line):
    return (f'<a class="box" href="{html.escape(href)}"><b>{html.escape(heading)} &rarr;</b>'
            f'<span>{html.escape(line)}</span></a>')


# ---------- weather ----------

def fetch_forecast(lat, lng, get_json=_get_json):
    """The Weather Service's worded forecast: a list of periods ("Tonight",
    "Monday", ...) each with a temperature and a short and a long wording."""
    point = get_json(f"https://api.weather.gov/points/{lat:.4f},{lng:.4f}")
    return get_json(point['properties']['forecast'])['properties']['periods']


def _period_row(p):
    temp = p.get('temperature')
    unit = p.get('temperatureUnit', 'F')
    kind = 'High' if p.get('isDaytime') else 'Low'
    temp_html = (f'<div class="temp">{int(temp)}&deg;<span>{kind}</span></div>'
                 if isinstance(temp, (int, float)) and unit == 'F' else '<div class="temp"></div>')
    ends = html.escape(p.get('endTime') or '')
    return (f'<section class="period{"" if p.get("isDaytime") else " night"}" data-ends="{ends}">{temp_html}'
            f'<div><h3>{html.escape(p.get("name", ""))}</h3>'
            f'<p class="short">{html.escape(p.get("shortForecast", ""))}</p>'
            f'<p class="long">{html.escape(p.get("detailedForecast", ""))}</p></div></section>')


# The forecast is read once a day, so by the small hours its "Today" is
# yesterday. Periods that are over come off; the night still running is called
# "Overnight" once midnight has passed.
PERIODS_SCRIPT = """
<script>""" + DATES_JS + """
(function () {
  var now = new Date(), all = Array.prototype.slice.call(document.querySelectorAll(".period[data-ends]"));
  var left = all.filter(function (s) { var t = Date.parse(s.getAttribute("data-ends")); return !(t <= now); });
  if (!left.length || left.length === all.length && left[0].getAttribute("data-ends") === "") return;
  all.forEach(function (s) { if (left.indexOf(s) < 0) s.parentNode.removeChild(s); });
  var h = left[0].querySelector("h3"), ends = Date.parse(left[0].getAttribute("data-ends"));
  if (h && h.textContent === "Tonight" && LSDates.iso(ends) === LSDates.iso(now)) h.textContent = "Overnight";
})();
</script>"""

WEATHER_CSS = """
.period{display:flex;gap:14px;align-items:flex-start;border-bottom:1px solid var(--rule);padding:12px 0}
.period h3{font-family:var(--display);font-size:17px;margin:0}
.period.night{color:var(--ink-soft)}
.temp{font-family:var(--display);font-weight:700;font-size:28px;line-height:1;min-width:70px;text-align:center}
.temp span{display:block;font-size:11px;font-weight:600;letter-spacing:.08em;text-transform:uppercase;color:var(--ink-faint);margin-top:4px}
.short{font-weight:600;margin:2px 0}
.long{font-size:15px;color:var(--ink-soft);margin:0}
#alerts{display:none;background:var(--now-wash);border-left:3px solid var(--now);
border-radius:0 var(--radius) var(--radius) 0;padding:12px 14px;margin:14px 0}
#alerts h2{margin:0 0 6px;font-size:18px}
#alerts ul{margin:0;padding-left:18px}
#alerts li{margin:4px 0;font-size:15px}
"""


def render_weather_page(periods, area_config, now_utc=None):
    now_utc = now_utc or datetime.now(timezone.utc)
    updated = to_local(now_utc)
    area_name = area_config['name']
    base_url = area_config['meta']['canonical_url'].rstrip('/')
    canonical = f"{base_url}/weather/"
    title = f"{area_name} Weather: Forecast for the Week"
    description = (f"The National Weather Service forecast for {in_state(area_name, area_config, ' ')} and the towns around it, "
                   f"day by day, with any weather alerts in effect. Updated every morning.")
    lat, lng = area_point(area_config) or (None, None)
    nws_link = (f"https://forecast.weather.gov/MapClick.php?lat={lat:.4f}&lon={lng:.4f}"
                if lat is not None else "https://www.weather.gov/")

    if periods:
        forecast = '\n'.join(_period_row(p) for p in periods[:14])
    else:
        forecast = ('<p class="fine">The forecast could not be read this time. '
                    f'<a href="{nws_link}" rel="nofollow">See it at the National Weather Service</a>.</p>')

    if periods:
        forecast += PERIODS_SCRIPT

    links = []
    if snow_day_on(area_config):
        links.append(_box(f"{base_url}/snow-day/", "Snow day chance",
                          "The chance of school closing, for each district nearby."))
    if kids_on(area_config):
        links.append(_box(f"{base_url}/kids/", "Kids and school",
                          "What is on for kids, camps and family guides."))
    links.append(_box(f"{base_url}/this-weekend/", "This weekend",
                      f"Things to do {in_area(area_config)} this weekend."))

    alerts_script = ''
    if lat is not None:
        alerts_script = f"""<script>
fetch("https://api.weather.gov/alerts/active?point={lat:.4f},{lng:.4f}", {{headers: {{Accept: "application/geo+json"}}}})
  .then(function (r) {{ return r.ok ? r.json() : null; }})
  .then(function (data) {{
    var rows = (data && data.features) || [];
    if (!rows.length) return;
    var list = document.getElementById("alert-list");
    rows.forEach(function (f) {{
      var li = document.createElement("li");
      li.textContent = f.properties.headline || f.properties.event;
      list.appendChild(li);
    }});
    document.getElementById("alerts").style.display = "block";
  }})
  .catch(function () {{}});
</script>"""

    body = f"""<p class="crumb"><a href="{base_url}/">LocalSpot {html.escape(area_name)}</a></p>
<h1>{html.escape(area_name)} weather</h1>
<p class="sub">Forecast read {html.escape(_long_date(updated.date()))} at {_clock(updated)}</p>
<div id="alerts"><h2>Weather alerts in effect</h2><ul id="alert-list"></ul></div>
{forecast}
<p class="fine">The forecast is from the National Weather Service and is read once each morning, so it can be several hours old. <a href="{nws_link}" rel="nofollow">See the latest at the National Weather Service</a>. Alerts above are read live when this page opens.</p>
<h2>More for today</h2>
{os.linesep.join(links)}
<footer>LocalSpot &middot; <a href="{base_url}/">Everything happening {html.escape(in_area(area_config))} &rarr;</a></footer>
{alerts_script}"""
    return _shell(title, description, canonical,
                  _json_ld(title, description, canonical, base_url, area_name, "Weather", updated),
                  body, WEATHER_CSS)


def generate_weather_page(output_dir, area_config, now_utc=None, fetch=fetch_forecast):
    """Write output/<area>/weather/index.html. Returns True when written;
    False (and nothing written) unless the area turns it on."""
    if not weather_on(area_config):
        return False
    point = area_point(area_config)
    periods = []
    if point:
        try:
            periods = fetch(*point) or []
        except Exception as exc:                       # network, shape, anything
            print(f"  [WARN] weather page: no forecast: {exc}")
    page_dir = os.path.join(output_dir, 'weather')
    os.makedirs(page_dir, exist_ok=True)
    with open(os.path.join(page_dir, 'index.html'), 'w', encoding='utf-8') as f:
        f.write(render_weather_page(periods, area_config, now_utc=now_utc))
    print(f"  weather page: {len(periods)} forecast periods")
    return True


# ---------- kids ----------

def kid_events(events, today=None, days=KIDS_DAYS_AHEAD, limit=KIDS_EVENT_LIMIT):
    """Dated events in the next `days` days whose title or type reads as for
    kids or families. One row per slug, soonest first."""
    today = today or date.today()
    last = today + timedelta(days=days)
    picked, seen = [], set()
    for ev in events:
        d = _event_date(ev)
        if not d or d > last or (_event_end(ev) or d) < today:
            continue
        if not KID_EVENT_WORDS.search(f"{ev.get('title', '')} {ev.get('type', '')}"):
            continue
        key = ev.get('slug') or ev.get('title', '').lower()
        if key in seen:
            continue
        seen.add(key)
        picked.append((max(d, today), ev))
    picked.sort(key=lambda p: (p[0], p[1].get('title', '').lower()))
    return picked[:limit]


def kid_guides(guides):
    return [g for g in (guides or [])
            if g.get('slug') and KID_GUIDE_WORDS.search(f"{g.get('title', '')} {g.get('slug', '')}")]


KIDS_CSS = """
.day{font-family:var(--display);font-size:13px;font-weight:600;letter-spacing:.08em;
text-transform:uppercase;color:var(--ink-faint);margin:16px 0 4px}
ul.ev{list-style:none;padding:0;margin:0}
ul.ev li{padding:8px 0;border-bottom:1px solid var(--rule)}
ul.ev .meta{display:block}
"""


def render_kids_page(events, guides, area_config, camps_live=False, today=None, now_utc=None):
    now_utc = now_utc or datetime.now(timezone.utc)
    updated = to_local(now_utc)
    today = today or updated.date()
    area_name = area_config['name']
    base_url = area_config['meta']['canonical_url'].rstrip('/')
    canonical = f"{base_url}/kids/"
    title = f"Things to Do With Kids Around {area_name}"
    description = (f"Family and kids events around {in_state(area_name, area_config, ' ')} for the next month"
                   + (", with school snow day chances, summer camps and family guides" if snow_day_on(area_config) else "")
                   + ". Updated daily.")

    picked = kid_events(events, today=today)
    if picked:
        parts, current = [], None
        for d, ev in picked:
            if d != current:
                if current is not None:
                    parts.append('</ul></div>')
                parts.append(f'<div data-day="{d.isoformat()}"><p class="day">'
                             f'{html.escape(_long_date(d))}</p>\n<ul class="ev">')
                current = d
            name = html.escape(ev.get('title', ''))
            slug = ev.get('slug')
            link = f"{base_url}/events/{slug}/" if slug else ev.get('link', '')
            rel = '' if slug else ' rel="nofollow"'
            name_html = f'<a href="{html.escape(link)}"{rel}>{name}</a>' if link else name
            typ = ev.get('type', '')
            meta = ' &middot; '.join(html.escape(x) for x in ((ev.get('time') or '').strip(), ev.get('loc', ''), typ if typ not in ('Event', 'Kids & Family') else '') if x)
            end = _event_end(ev)
            open_until = f' data-end="{end.isoformat()}"' if end > d else ''
            parts.append(f'<li{open_until}><strong>{name_html}</strong><span class="meta">{meta}</span></li>')
        parts.append('</ul></div>')
        events_html = '\n'.join(parts) + '\n' + day_groups_script()
    else:
        events_html = (f'<p class="fine">Nothing marked for kids is listed for the next month yet. '
                       f'<a href="{base_url}/#events">See every event {html.escape(in_area(area_config))}</a>.</p>')

    school = []
    if snow_day_on(area_config):
        school.append(_box(f"{base_url}/snow-day/", "Snow day chance",
                           "The chance of school closing, for each district nearby."))
    if weather_on(area_config):
        school.append(_box(f"{base_url}/weather/", "Weather",
                           f"The forecast for {area_name} this week."))
    if camps_live:
        school.append(_box(f"{base_url}/camps/", "Summer camps",
                           "Camps nearby, week by week."))
    school_html = ('<h2>School and camps</h2>\n' + '\n'.join(school)) if school else ''

    family_guides = kid_guides(guides)
    guides_html = ''
    if family_guides:
        rows = '\n'.join(f'<li><a href="{base_url}/guides/{html.escape(g["slug"])}/">'
                         f'{html.escape(g.get("title", g["slug"]))}</a></li>' for g in family_guides)
        guides_html = f'<h2>Family guides</h2>\n<ul>\n{rows}\n</ul>'

    body = f"""<p class="crumb"><a href="{base_url}/">LocalSpot {html.escape(area_name)}</a></p>
<h1>Things to do with kids {html.escape(in_area(area_config, 'around'))}</h1>
<p class="sub">The next {KIDS_DAYS_AHEAD} days &middot; updated {html.escape(_long_date(updated.date()))}</p>
<h2>Kids and family events</h2>
{events_html}
<p class="fine">Events land here when the listing is marked for kids or families, so some family friendly events will be missing. Check the event's own page for ages and prices.</p>
{school_html}
{guides_html}
<footer>LocalSpot &middot; <a href="{base_url}/">Everything happening {html.escape(in_area(area_config))} &rarr;</a></footer>"""
    return _shell(title, description, canonical,
                  _json_ld(title, description, canonical, base_url, area_name, "Kids", updated),
                  body, KIDS_CSS)


def _load_list(path):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    return data if isinstance(data, list) else []


def generate_kids_page(events_file, guides_file, output_dir, area_config,
                       camps_live=False, today=None, now_utc=None):
    """Write output/<area>/kids/index.html. Returns True when written;
    False (and nothing written) unless the area turns it on."""
    if not kids_on(area_config):
        return False
    events = _load_list(events_file)
    guides = _load_list(guides_file)
    page_dir = os.path.join(output_dir, 'kids')
    os.makedirs(page_dir, exist_ok=True)
    with open(os.path.join(page_dir, 'index.html'), 'w', encoding='utf-8') as f:
        f.write(render_kids_page(events, guides, area_config, camps_live=camps_live,
                                 today=today, now_utc=now_utc))
    print(f"  kids page: {len(kid_events(events, today=today))} events")
    return True


# ---------- links from the home page ----------

def snow_box_on(area_config, today=None):
    """Whether the snow day box belongs on the home page today. It is left
    off while schools are on break: when no school day falls in the next
    few days there is no chance worth showing. The snow day page stays."""
    if not snow_day_on(area_config):
        return False
    today = today or to_local(datetime.now(timezone.utc)).date()
    ranges = (area_config.get('snow_day') or {}).get('no_school_ranges', ())
    return any(is_school_day(today + timedelta(days=n), ranges) for n in range(4))


def now_tiles(area_config, today=None):
    """Weather, and the snow day chance when school is in session, under
    the town name. The numbers are filled in by the page (weather from the
    forecast service, snow day from the snow day page), so each tile reads
    sensibly before that."""
    out = ''
    if weather_on(area_config):
        out += ('<a class="nowtile" id="now-wx" href="weather/"><b>Weather</b>'
                '<span>Full forecast</span></a>')
    else:
        out += '<div class="nowtile" id="now-wx" hidden><b></b><span></span></div>'
    if snow_box_on(area_config, today):
        out += ('<a class="nowtile nowtile-snow" id="now-snow" href="snow-day/"><b>Snow day</b>'
                '<span>See the chance</span></a>')
    return f'<div class="nowtiles">{out}</div>'


def tab_bar(area_config, base=''):
    """Phone bar: Home, Events, Kids (when that page is on, else Places),
    News, More. More opens the full list. Words only. With no base this is
    the town home page, where four of the five switch views in place; with
    base '/<slug>/' it is the same bar for every other page."""
    def tab(label, view):
        if base:
            return f'<a href="{base}{"" if view == "today" else "#" + view}">{label}</a>'
        return f'<a href="#{view}" data-nav="{view}">{label}</a>'
    third = f'<a href="{base}kids/">Kids</a>' if kids_on(area_config) else tab('Places', 'do')
    # A town with no news feed yet gets the weekend page in that slot.
    fourth = (tab('News', 'news') if 'news' not in (area_config or {}).get('hide_sections', [])
              else f'<a href="{base}this-weekend/">Weekend</a>')
    return (tab('Home', 'today') + tab('Events', 'events') + third + fourth
            + '<a href="#more" data-more aria-expanded="false">More</a>')


def footer_links(area_config):
    out = []
    if weather_on(area_config):
        out.append('<a href="weather/">Weather</a>')
    if kids_on(area_config):
        out.append('<a href="kids/">Kids</a>')
    if snow_day_on(area_config):
        out.append('<a href="snow-day/">Snow day chance</a>')
    return '\n            '.join(out)
