"""Snow day chance per school district, as a static page at /<area>/snow-day/.

Off unless the area config has "snow_day": {"enabled": true, ...}, so
merging this module publishes nothing by itself.

The forecast is the National Weather Service grid forecast (api.weather.gov,
free, no key). The percent is a plain scoring rule (see score()), not a
trained model: there is no public history of closings to train one on, so
every district starts from the same rule and a per-district "adjust" in the
config is the only place a track record can go.
"""
import html
import json
import os
import re
import urllib.request
from datetime import date, datetime, time, timedelta, timezone

from pipeline.analytics import GA_SNIPPET

USER_AGENT = 'LocalSpot snow day page'
MM_PER_INCH = 25.4
# Snow that falls while school is in session closes fewer days than snow
# already on the ground before the buses run.
DAYTIME_WEIGHT = 0.9
# (effective inches, percent) points, joined by straight lines.
# Retuned 2026-12-18 after a back test on nine past mornings (2024 to 2026):
# these districts called off in-person school at about 2 inches every time,
# and for snow that started during the school morning. The first curve
# (1 in. 15, 2 in. 35, 4 in. 70; school day snow at 60%) read far too low.
SNOW_CURVE = [(0, 2), (0.5, 10), (1, 30), (2, 65), (3, 82), (4, 90), (6, 95), (8, 97)]
EARLY_LOOK_HOURS = 36


# ---------- time ----------

def _nth_sunday(year, month, n):
    d = date(year, month, 1)
    d += timedelta(days=(6 - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def eastern_offset(utc_dt):
    """UTC offset for US Eastern time, without needing a tz database."""
    year = utc_dt.year
    start = datetime.combine(_nth_sunday(year, 3, 2), time(7), tzinfo=timezone.utc)   # 2 AM EST
    end = datetime.combine(_nth_sunday(year, 11, 1), time(6), tzinfo=timezone.utc)    # 2 AM EDT
    return timedelta(hours=-4 if start <= utc_dt < end else -5)


def to_local(utc_dt):
    """Naive local (Eastern) datetime for an aware UTC datetime."""
    return (utc_dt + eastern_offset(utc_dt)).replace(tzinfo=None)


def to_utc(local_dt):
    guess = (local_dt + timedelta(hours=5)).replace(tzinfo=timezone.utc)
    return (local_dt - eastern_offset(guess)).replace(tzinfo=timezone.utc)


def _in_ranges(day, ranges):
    for start, end in ranges or ():
        if date.fromisoformat(start) <= day <= date.fromisoformat(end):
            return True
    return False


def is_school_day(day, no_school_ranges=()):
    return day.weekday() < 5 and not _in_ranges(day, no_school_ranges)


def target_school_day(now_local, no_school_ranges=()):
    """The morning the page is about: today before 9 AM on a school day,
    otherwise the next school day."""
    day = now_local.date()
    if not (now_local.hour < 9 and is_school_day(day, no_school_ranges)):
        day += timedelta(days=1)
    for _ in range(60):
        if is_school_day(day, no_school_ranges):
            return day
        day += timedelta(days=1)
    return day


# ---------- forecast ----------

_DURATION = re.compile(r'P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?)?$')


def parse_valid_time(valid_time):
    """'2026-12-18T18:00:00+00:00/PT6H' -> (start_utc, end_utc)."""
    start_s, dur_s = valid_time.split('/')
    start = datetime.fromisoformat(start_s).astimezone(timezone.utc)
    m = _DURATION.match(dur_s)
    days, hours, minutes = (int(x) if x else 0 for x in m.groups())
    return start, start + timedelta(days=days, hours=hours, minutes=minutes)


def _series(grid, key):
    out = []
    for item in (grid.get(key) or {}).get('values', []):
        if item.get('value') is None:
            continue
        start, end = parse_valid_time(item['validTime'])
        out.append((start, end, float(item['value'])))
    return out


def amount_in_window(series, start, end):
    """Sum of an accumulating value (snow, ice) inside a window, counting a
    period that straddles the edge by the share of it inside."""
    total = 0.0
    for s, e, value in series:
        overlap = (min(e, end) - max(s, start)).total_seconds()
        if overlap > 0:
            total += value * overlap / (e - s).total_seconds()
    return total


def value_at(series, when):
    for s, e, value in series:
        if s <= when < e:
            return value
    return None


def min_in_window(series, start, end):
    values = [v for s, e, v in series if s < end and e > start]
    return min(values) if values else None


def covered_until(series):
    return max((e for _, e, _ in series), default=None)


def c_to_f(celsius):
    return celsius * 9 / 5 + 32


def summarize(grid, target_day):
    """Pull the few numbers the score needs out of a grid forecast.
    Returns None when the snow forecast does not reach the target morning."""
    snow = _series(grid, 'snowfallAmount')
    ice = _series(grid, 'iceAccumulation')
    temp = _series(grid, 'temperature')
    chill = _series(grid, 'windChill')

    eve = to_utc(datetime.combine(target_day - timedelta(days=1), time(19)))
    two_am = to_utc(datetime.combine(target_day, time(2)))
    six_am = to_utc(datetime.combine(target_day, time(6)))
    bus = to_utc(datetime.combine(target_day, time(8)))
    dismissal = to_utc(datetime.combine(target_day, time(15)))

    horizon = covered_until(snow)
    if horizon is None or horizon < bus:
        return None

    temp_c = value_at(temp, six_am)
    chill_c = min_in_window(chill, six_am, bus)
    return {
        'overnight_in': amount_in_window(snow, eve, bus) / MM_PER_INCH,
        'late_in': amount_in_window(snow, two_am, bus) / MM_PER_INCH,
        'daytime_in': amount_in_window(snow, bus, dismissal) / MM_PER_INCH,
        'ice_in': amount_in_window(ice, eve, dismissal) / MM_PER_INCH,
        'temp_f': None if temp_c is None else c_to_f(temp_c),
        'wind_chill_f': None if chill_c is None else c_to_f(chill_c),
        'full_day': horizon >= dismissal,
    }


# ---------- score ----------

def _curve(inches):
    pts = SNOW_CURVE
    if inches >= pts[-1][0]:
        return float(pts[-1][1])
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if inches <= x1:
            return y0 + (y1 - y0) * (inches - x0) / (x1 - x0)
    return float(pts[0][1])


def score(summary, adjust=0):
    """Percent chance of a closing, and the reasons in plain words.

    The rule, in order:
    1. Snow before the buses (7 PM to 8 AM) counts in full, snow during the
       school day (8 AM to 3 PM) at 90%. That total reads off SNOW_CURVE.
    2. Ice: a glaze adds 25, a tenth of an inch 45, a quarter inch 60.
    3. Most of the overnight snow falling after 2 AM adds 8 (plows are
       behind at bus time); snow that is all down before 2 AM takes off 5.
    4. 20 F or colder at 6 AM with an inch or more adds 5 (salt works
       poorly); 35 F or warmer with under 3 inches takes off 10.
    5. Wind chill of -15 F or lower sets a floor of 40, -25 F a floor of 75.
    6. The district's own adjust, then clamp to 1 to 97.
    """
    reasons = []
    overnight = summary['overnight_in']
    daytime = summary['daytime_in']
    effective = overnight + DAYTIME_WEIGHT * daytime
    pct = _curve(effective)

    if overnight >= 0.1:
        reasons.append(f"{_inches(overnight)} of snow before the buses run")
    if daytime >= 0.1:
        reasons.append(f"{_inches(daytime)} more during the school day")
    if overnight < 0.1 and daytime < 0.1:
        reasons.append("no snow in the forecast")

    ice = summary['ice_in']
    if ice >= 0.25:
        pct += 60
    elif ice >= 0.1:
        pct += 45
    elif ice >= 0.01:
        pct += 25
    if ice >= 0.01:
        reasons.append("ice in the forecast" if ice < 0.1 else f"{ice:.1f} inch of ice")

    if overnight >= 0.5:
        if summary['late_in'] / overnight > 0.6:
            pct += 8
            reasons.append("most of it falls after 2 AM")
        elif summary['late_in'] < 0.1:
            pct -= 5
            reasons.append("it ends early enough for plows to catch up")

    temp = summary.get('temp_f')
    if temp is not None:
        if temp <= 20 and effective >= 1:
            pct += 5
            reasons.append(f"{round(temp)}°F at 6 AM")
        elif temp >= 35 and 0.1 <= effective < 3:
            pct -= 10
            reasons.append(f"{round(temp)}°F at 6 AM, so roads should stay wet")

    chill = summary.get('wind_chill_f')
    if chill is not None:
        if chill <= -25:
            pct = max(pct, 75)
            reasons.append(f"wind chill near {round(chill)}°F")
        elif chill <= -15:
            pct = max(pct, 40)
            reasons.append(f"wind chill near {round(chill)}°F")

    pct += adjust
    return int(round(max(1, min(97, pct)))), reasons


def delay_chance(close_pct):
    """A rough two hour delay chance: highest when a closing is a coin flip
    or a little less, low when a closing is nearly certain or nearly ruled out."""
    return int(round(max(0, min(close_pct * 1.5, (100 - close_pct) * 0.8))))


def _inches(value):
    if value < 0.75:
        return "under an inch"
    if value < 1.25:
        return "about an inch"
    return f"about {round(value)} inches"


def verdict(pct):
    if pct >= 80:
        return "Very likely"
    if pct >= 60:
        return "Likely"
    if pct >= 40:
        return "Could go either way"
    if pct >= 15:
        return "Not likely"
    return "Very unlikely"


# ---------- fetch ----------

def _get_json(url, timeout=20):
    req = urllib.request.Request(url, headers={
        'User-Agent': USER_AGENT, 'Accept': 'application/geo+json'})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def fetch_grid(lat, lng, get_json=_get_json):
    point = get_json(f"https://api.weather.gov/points/{lat:.4f},{lng:.4f}")
    return get_json(point['properties']['forecastGridData'])['properties']


def predict(snow_config, now_utc=None, fetch=fetch_grid):
    """One result per district. A district whose forecast cannot be read
    gets 'pct': None so the page can say so instead of failing the build."""
    now_utc = now_utc or datetime.now(timezone.utc)
    now_local = to_local(now_utc)
    ranges = snow_config.get('no_school_ranges', ())
    target = target_school_day(now_local, ranges)
    bus = to_utc(datetime.combine(target, time(8)))
    early = (bus - now_utc).total_seconds() / 3600 > EARLY_LOOK_HOURS
    results = []
    for d in snow_config.get('districts', []):
        row = {'name': d['name'], 'towns': d.get('towns', []), 'pct': None,
               'delay': None, 'reasons': [], 'note': '', 'summary': None}
        try:
            summary = summarize(fetch(d['lat'], d['lng']), target)
        except Exception as exc:                       # network, shape, anything
            print(f"  [WARN] snow day: no forecast for {d['name']}: {exc}")
            row['note'] = "The forecast could not be read this time."
            results.append(row)
            continue
        if summary is None:
            row['note'] = "Too far out for a snow forecast. Check back closer to the day."
        else:
            row['summary'] = summary
            row['pct'], row['reasons'] = score(summary, d.get('adjust', 0))
            row['delay'] = delay_chance(row['pct'])
        results.append(row)
    return {'target': target, 'early': early, 'updated': now_local, 'districts': results}


# ---------- page ----------

def _long_date(day):
    return f"{day.strftime('%A')}, {day.strftime('%B')} {day.day}"


def _clock(dt):
    hour = dt.hour % 12 or 12
    return f"{hour}:{dt.minute:02d} {'AM' if dt.hour < 12 else 'PM'}"


def _band(pct):
    if pct >= 60:
        return 'high'
    if pct >= 30:
        return 'mid'
    return 'low'


def _card(row):
    name = html.escape(row['name'])
    towns = html.escape(', '.join(row['towns']))
    towns_html = f'<p class="towns">{towns}</p>' if towns else ''
    if row['pct'] is None:
        return (f'<section class="district none"><h2>{name}</h2>{towns_html}'
                f'<p class="why">{html.escape(row["note"])}</p></section>')
    why = html.escape('; '.join(row['reasons']).capitalize() + '.') if row['reasons'] else ''
    return (f'<section class="district {_band(row["pct"])}">'
            f'<div class="pct" aria-label="{row["pct"]} percent chance of a snow day">'
            f'{row["pct"]}<span>%</span></div>'
            f'<div><h2>{name}</h2>{towns_html}'
            f'<p class="verdict">{verdict(row["pct"])}</p>'
            f'<p class="why">{why}</p>'
            f'<p class="delay">Two hour delay: about {row["delay"]}%</p></div></section>')


def render_page(prediction, area_config, signup_html=''):
    area_name = area_config['name']
    base_url = area_config['meta']['canonical_url'].rstrip('/')
    canonical = f"{base_url}/snow-day/"
    target = prediction['target']
    updated = prediction['updated']
    day_name = _long_date(target)
    title = f"Snow Day Chances for {area_name} Area Schools"
    description = (f"The chance of a snow day for school districts around {area_name}, "
                   f"from the National Weather Service forecast. Updated daily.")
    cards = '\n'.join(_card(r) for r in prediction['districts'])
    early = ('<p class="early">Early look. This is more than a day and a half out, '
             'and snow forecasts move a lot in that time.</p>') if prediction['early'] else ''
    share_text = f"Snow day chances for {area_name} area schools"
    json_ld = [{
        "@context": "https://schema.org", "@type": "WebPage", "name": title,
        "description": description, "url": canonical,
        "dateModified": updated.date().isoformat(),
        "publisher": {"@type": "Organization", "name": "LocalSpot", "url": "https://www.localspothq.com/"},
    }, {
        "@context": "https://schema.org", "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": f"LocalSpot {area_name}", "item": f"{base_url}/"},
            {"@type": "ListItem", "position": 2, "name": "Snow day chances", "item": canonical}],
    }]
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
h1{{font-size:clamp(26px,5vw,36px);margin-bottom:4px}}
.sub{{color:var(--ink-soft);margin-top:2px;font-size:15px}}
.early{{font-size:15px;background:var(--now-wash);border-left:3px solid var(--now);
border-radius:0 var(--radius) var(--radius) 0;padding:12px 14px;color:var(--ink-soft)}}
.district{{display:flex;gap:16px;align-items:flex-start;border:1px solid var(--rule);
border-radius:var(--radius-lg);padding:16px;margin:14px 0}}
.district h2{{font-family:var(--display);font-size:20px;margin:0}}
.district.none{{display:block}}
.pct{{font-family:var(--display);font-weight:700;font-size:44px;line-height:1;min-width:92px;
text-align:center;padding:14px 6px;border-radius:var(--radius);background:var(--now-wash)}}
.pct span{{font-size:22px}}
.district.high .pct{{background:var(--cool);color:#fff}}
.district.mid .pct{{background:var(--now);color:#fff}}
.towns{{font-size:13px;color:var(--ink-faint);margin:2px 0 6px}}
.verdict{{font-weight:600;margin:0 0 2px}}
.why,.delay{{font-size:15px;color:var(--ink-soft);margin:0 0 2px}}
.share{{margin:18px 0}}
.share button{{font:inherit;font-weight:600;padding:10px 16px;border-radius:var(--radius);
border:1px solid var(--cool);background:none;color:var(--cool);cursor:pointer}}
.fine{{font-size:14px;color:var(--ink-soft)}}
.alert-signup{{border:1px solid var(--rule);border-radius:var(--radius-lg);padding:16px;margin:22px 0}}
.alert-signup h2{{font-family:var(--display);font-size:20px;margin:0 0 4px}}
.alert-signup form{{display:flex;gap:8px;flex-wrap:wrap;margin:10px 0 4px}}
.alert-signup input{{flex:1;min-width:200px;font:inherit;padding:10px 12px;border:1px solid var(--rule);border-radius:var(--radius)}}
.alert-signup button{{font:inherit;font-weight:600;padding:10px 16px;border:0;border-radius:var(--radius);background:var(--cool);color:#fff;cursor:pointer}}
footer{{margin-top:32px;padding-top:16px;border-top:1px solid var(--rule);
color:var(--ink-faint);font-size:13px}}
</style>
</head>
<body>
<p class="crumb"><a href="{base_url}/">LocalSpot {html.escape(area_name)}</a></p>
<h1>Will there be a snow day in the {html.escape(area_name)} area?</h1>
{summary_tag(prediction)}
<p class="sub">Chances for {html.escape(day_name)} &middot; updated {html.escape(_long_date(updated.date()))} at {_clock(updated)}</p>
{early}
{cards}
<p class="share"><button type="button" id="share">Share this page</button></p>
<h2>How this works</h2>
<p class="fine">The numbers come from the National Weather Service forecast for each district: how much snow is due before the morning buses, how much during the school day, ice, the temperature at 6 AM and the wind chill. Snow before the buses counts most. Every district uses the same rule for now, because districts do not publish their past closings.</p>
<p class="fine">This is an estimate, not an announcement. Your district makes the call, and its own message is the one that counts.</p>
{signup_html}
<footer>LocalSpot &middot; <a href="{base_url}/">Everything happening in {html.escape(area_name)} &rarr;</a></footer>
<script>
document.getElementById('share').addEventListener('click', function () {{
  var data = {{title: {json.dumps(share_text)}, url: {json.dumps(canonical)}}};
  if (navigator.share) {{ navigator.share(data).catch(function () {{}}); }}
  else if (navigator.clipboard) {{
    navigator.clipboard.writeText(data.url);
    this.textContent = 'Link copied';
  }}
}});
</script>
</body>
</html>
"""


def summary(prediction):
    """The one number the town home page shows: the highest district chance,
    and the day it is for. pct is None when no forecast could be read."""
    pcts = [d['pct'] for d in prediction['districts'] if d.get('pct') is not None]
    day = prediction['target']
    return {'pct': max(pcts) if pcts else None, 'day': day.strftime('%a'),
            'target': day.isoformat()}


def summary_tag(prediction):
    """The summary as a hidden tag inside the snow day page. The home pages
    read the number from here: the server refuses every .json file on
    purpose (web/.htaccess), so it cannot travel as a file of its own."""
    s = summary(prediction)
    pct = '' if s['pct'] is None else s['pct']
    return f'<span id="snow-summary" data-pct="{pct}" data-day="{s["day"]}" hidden></span>'


def generate_snow_day_page(output_dir, area_config, now_utc=None, fetch=fetch_grid):
    """Write output/<area>/snow-day/index.html. Returns True when a page was
    written; False (and nothing written) unless the area turns it on."""
    snow_config = area_config.get('snow_day') or {}
    if not snow_config.get('enabled') or not snow_config.get('districts'):
        return False
    prediction = predict(snow_config, now_utc=now_utc, fetch=fetch)
    page_dir = os.path.join(output_dir, 'snow-day')
    os.makedirs(page_dir, exist_ok=True)
    with open(os.path.join(page_dir, 'index.html'), 'w', encoding='utf-8') as f:
        card = ''
        if snow_config.get('alerts'):
            from pipeline.snowday_alert import signup_card      # it imports this module
            card = signup_card(area_config)
        f.write(render_page(prediction, area_config, signup_html=card))
    print(f"  snow day page: {len(prediction['districts'])} districts, "
          f"for {prediction['target'].isoformat()}")
    return True
