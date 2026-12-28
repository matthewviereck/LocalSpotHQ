"""Summer camp week planner (/camps/), rendered from data/<area>/camps.json.

One page: every day camp near the area for the coming summer, laid out week by
week. A parent taps the weeks they want; the strip at the top shows the gaps,
the season estimate and the next sign up date. Picks are saved in the parent's
own browser (localStorage) and never sent anywhere: no accounts, no pick
events, nothing about a child.

The data is hand checked. Each camp carries the page its facts came from and
the date read. Until a camp posts the new season, its last season's weeks are
moved onto the new grid as the same week of summer (plus 364 days, so Monday
stays Monday) and drawn dashed, labelled as last year's schedule.

The page is noindex and left out of the sitemap until the data file says
"live": true, so merging the branch never puts a half-filled page in search.
Clicks through to each camp's own page are counted in GA4 (event `camp_click`,
param `camp_id`), only when the page is live and on the production hostname,
so camps can be sent their own number at the end of the sign up season.

The planner's logic (restoring saved picks, totals, overlaps, minimum weeks,
filters, dates) lives in LOGIC_JS as plain functions with no DOM, so
tests/test_camp_pages.py can run it under Node.
"""

import html
import json
import os
import shutil
from datetime import date, timedelta

from pipeline.analytics import GA_SNIPPET

INDEX_DIR = 'camps'
DAY_LABEL = {'full': 'Full day', 'half': 'Half day', 'both': 'Full or half day'}
# Some camps take different ages for the full and the half day (a half day
# for the youngest, say). Optional; each falls back to age_min / age_max.
_DAY_AGE_FIELDS = ('full_age_min', 'full_age_max', 'half_age_min', 'half_age_max')
BUILD_MILES = (3, 5, 8, 12)
BUILD_KIDS = 4


def load_camps(camps_file):
    if not camps_file or not os.path.exists(camps_file):
        return None
    with open(camps_file, 'r', encoding='utf-8') as f:
        return json.load(f)


def grid_weeks(data):
    start = date.fromisoformat(data['grid_start'])
    return [start + timedelta(weeks=i) for i in range(int(data['grid_weeks']))]


def camp_weeks(camp, data):
    """(indexes on the grid, weeks outside it). Last season's Mondays move to
    the same week of summer this season: +364 days keeps the weekday. A camp
    with no dates posted (weeks_year null) has no weeks."""
    if camp.get('weeks_year') is None:
        return [], 0
    season = int(data['season'])
    shift = timedelta(days=364 * (season - int(camp['weeks_year'])))
    grid = grid_weeks(data)
    index = {d: i for i, d in enumerate(grid)}
    on, off = [], 0
    for iso in camp['weeks']:
        d = date.fromisoformat(iso) + shift
        if d in index:
            on.append(index[d])
        else:
            off += 1
    return sorted(set(on)), off


def basis(camp, data):
    if camp.get('weeks_year') is None:
        return 'none'
    if int(camp['weeks_year']) == int(data['season']):
        return 'posted' if camp.get('year_printed', True) else 'noyear'
    return 'last'


def _is_date(value):
    try:
        date.fromisoformat(str(value))
        return True
    except ValueError:
        return False


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def validate(data):
    """Problems that would put a wrong fact or a broken week on the page."""
    problems = []
    seen = set()
    grid = grid_weeks(data)
    if grid[0].weekday() != 0:
        problems.append('grid_start is not a Monday')
    if not _is_date(data.get('updated')):
        problems.append('updated is not a date')
    for c in data.get('camps', []):
        cid = c.get('id', '?')
        cp = []
        if cid in seen:
            cp.append('duplicate id')
        seen.add(cid)
        dated = c.get('weeks_year') is not None
        required = ['name', 'town', 'ages', 'hours', 'price', 'signup', 'link', 'source', 'checked']
        if dated:
            required += ['day', 'weeks']
        elif c.get('weeks'):
            cp.append('weeks given but weeks_year is null')
        for field in required:
            if c.get(field) in (None, '', []):
                cp.append(f'missing {field}')
        if c.get('day') not in DAY_LABEL and (dated or c.get('day') is not None):
            cp.append('day must be full, half or both')
        for url_field in ('link', 'source'):
            if not str(c.get(url_field, '')).startswith('https://'):
                cp.append(f'{url_field} is not an https link')
        if c.get('checked') and not _is_date(c['checked']):
            cp.append('checked is not a date')
        if not _is_number(c.get('miles')):
            cp.append('miles must be a number')
        if _is_number(c.get('weeks_year')) and c['weeks_year'] > int(data['season']):
            cp.append('weeks_year is after the season')
        amin, amax = c.get('age_min'), c.get('age_max')
        for name, v in (('age_min', amin), ('age_max', amax)):
            if v is not None and not _is_number(v):
                cp.append(f'{name} must be a number or null')
        if _is_number(amin) and _is_number(amax) and amin > amax:
            cp.append('age_min is above age_max')
        for iso in c.get('weeks', []):
            if not _is_date(iso):
                cp.append(f'week {iso} is not a date')
            elif date.fromisoformat(iso).weekday() != 0:
                cp.append(f'week {iso} is not a Monday')
        if c.get('key_date'):
            if not _is_date(c['key_date']):
                cp.append('key_date is not a date')
            if not c.get('key_date_label'):
                cp.append('key_date without a label')
        for name in ('price_week', 'price_half', 'min_weeks') + _DAY_AGE_FIELDS:
            v = c.get(name)
            if v is not None and not _is_number(v):
                cp.append(f'{name} must be a number or null')
        for day in ('full', 'half'):
            lo, hi = c.get(f'{day}_age_min'), c.get(f'{day}_age_max')
            if _is_number(lo) and _is_number(hi) and lo > hi:
                cp.append(f'{day}_age_min is above {day}_age_max')
        if not cp and dated and not camp_weeks(c, data)[0]:
            cp.append('no week falls on the grid')
        problems.extend(f'{cid}: {p}' for p in cp)
    return problems


def _short(d):
    return f"{d.strftime('%b')} {d.day}"


def _long(iso):
    d = date.fromisoformat(iso)
    return f"{d.strftime('%B')} {d.day}, {d.year}"


def _card(camp, data, grid):
    e = html.escape
    on, off = camp_weeks(camp, data)
    b = basis(camp, data)
    status = {
        'posted': ('posted', f"{data['season']} dates posted"),
        'noyear': ('posted', f"{data['season']} dates (no year on the page)"),
        'last': ('last', f"{camp['weeks_year']} schedule; {data['season']} not posted yet"),
        'none': ('last', 'No dates posted yet'),
    }[b]
    weeks = []
    for i, d in enumerate(grid):
        label = _short(d)
        if i in on:
            weeks.append(f'<button type="button" class="wk {b}" data-w="{i}" aria-pressed="false" '
                         f'aria-label="Week of {label}: add">{label}</button>')
        else:
            weeks.append(f'<span class="wk none" aria-hidden="true">{label}</span>')
    weeks_html = (f'<div class="weeks" role="group" aria-label="Weeks {e(camp["name"])} runs">{"".join(weeks)}</div>'
                  if on else '')
    day_tag = f'<span class="tag">{e(DAY_LABEL[camp["day"]])}</span>' if camp.get('day') in DAY_LABEL else ''
    extra = (f'<p class="extra">Also runs {off} week{"s" if off != 1 else ""} outside this grid.</p>'
             if off else '')
    rules = []
    if camp.get('whole_session'):
        rules.append('Whole session only: picking one week picks them all.')
    if camp.get('min_weeks'):
        rules.append(f"Sold in blocks of {camp['min_weeks']} weeks or more.")
    rule_html = f'<p class="rule">{" ".join(e(r) for r in rules)}</p>' if rules else ''
    featured = '<span class="tag feat">Featured</span>' if camp.get('featured') else ''
    note = f'<p class="note">{e(camp["note"])}</p>' if camp.get('note') else ''
    return f"""<article class="camp" id="camp-{e(camp['id'])}" data-id="{e(camp['id'])}">
  <div class="tags">{featured}<span class="tag {status[0]}">{e(status[1])}</span>{day_tag}</div>
  <h2><a href="{e(camp['link'])}" data-out="link" target="_blank" rel="noopener">{e(camp['name'])}</a></h2>
  <p class="where">{e(camp['town'])} &middot; {camp['miles']} mi &middot; {e(camp.get('place', ''))}</p>
  <dl>
    <dt>Ages</dt><dd>{e(camp['ages'])}</dd>
    <dt>Hours</dt><dd>{e(camp['hours'])}</dd>
    <dt>Before and after care</dt><dd>{e(camp.get('care') or 'Not posted')}</dd>
    <dt>Price</dt><dd>{e(camp['price'])}</dd>
    <dt>Sign up</dt><dd>{e(camp['signup'])}</dd>
  </dl>
  {note}
  {weeks_html}
  {extra}{rule_html}
  <p class="src">Checked {_long(camp['checked'])} &middot; <a href="{e(camp['source'])}" data-out="source" target="_blank" rel="noopener">source</a> &middot; run by {e(camp.get('organizer', camp['name']))}</p>
</article>"""


def client_data(data):
    """What the page script needs, and all it gets."""
    grid = grid_weeks(data)
    camps = []
    for c in data['camps']:
        on, _ = camp_weeks(c, data)
        row = {
            'id': c['id'], 'name': c['name'], 'town': c['town'], 'day': c['day'], 'weeks': on,
            'miles': c['miles'], 'basis': basis(c, data),
            'amin': c.get('age_min'), 'amax': c.get('age_max'),
            'price': c.get('price_week'), 'priceHalf': c.get('price_half'),
            'whole': bool(c.get('whole_session')), 'min': c.get('min_weeks') or 1,
            'keyDate': c.get('key_date'), 'keyLabel': c.get('key_date_label', ''),
        }
        for day in ('full', 'half'):
            if c.get(f'{day}_age_min') is not None or c.get(f'{day}_age_max') is not None:
                lo = c.get(f'{day}_age_min')
                hi = c.get(f'{day}_age_max')
                row[day] = [lo if lo is not None else c.get('age_min'), hi if hi is not None else c.get('age_max')]
        camps.append(row)
    return {
        'season': data['season'],
        'live': bool(data.get('live')),
        'weeks': [{'iso': d.isoformat(), 'label': _short(d)} for d in grid],
        'camps': camps,
    }


_STYLE = """
body{max-width:var(--wrap);margin:0 auto;padding:24px 16px 120px}
.crumb{font-size:13px;color:var(--ink-soft)}
.crumb a{color:var(--ink-soft);text-decoration:none}
h1{font-size:clamp(26px,5vw,36px);margin:.2em 0 .3em}
.lede{font-size:16px;color:var(--ink-soft);line-height:1.55;margin:0 0 .8em}
.small{font-size:13px;color:var(--ink-soft);line-height:1.5}
.plan{position:sticky;top:0;z-index:5;background:var(--paper);padding:10px 0 12px;
  border-bottom:1px solid var(--rule);margin:16px 0 12px}
.strip{display:grid;grid-template-columns:repeat(11,1fr);gap:3px}
.strip button{position:relative;font:600 11px/1.1 var(--body);padding:6px 0;border:1px solid var(--rule);
  border-radius:6px;background:var(--surface);color:var(--ink-soft);cursor:pointer;min-height:44px}
.strip button b{display:block;font-size:13px;color:var(--ink)}
.strip button.cov{background:var(--good-wash);border-color:var(--good);color:var(--good)}
.strip button.cov b{color:var(--good)}
.strip button.halfcov{border-style:dashed}
.strip button.dbl::after{content:"2";position:absolute;top:-6px;right:-5px;width:16px;height:16px;
  border-radius:50%;background:var(--ink);color:var(--paper);font:700 10px/16px var(--body);text-align:center}
.strip button[aria-pressed="true"]{outline:2px solid var(--now);outline-offset:1px}
.line{margin:8px 0 0;font-size:14px;color:var(--ink-soft)}
.line strong{color:var(--ink)}
.detail{font-size:14px;color:var(--ink-soft);line-height:1.5;margin:0 0 14px}
.detail p{margin:0 0 4px}
.detail p:empty{display:none}
.detail strong,.warn{color:var(--ink)}
.next{font-size:13px}
.filters{display:grid;grid-template-columns:repeat(2,1fr);gap:8px;margin:0 0 12px}
@media (min-width:560px){.filters{grid-template-columns:repeat(4,1fr)}}
.filters label{font-size:12px;color:var(--ink-soft);display:block}
.filters select{width:100%;font:15px var(--body);padding:8px;border:1px solid var(--rule);
  border-radius:8px;background:var(--paper);color:var(--ink);min-height:40px}
.bar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:0 0 14px;font-size:14px;color:var(--ink-soft)}
.bar button{font:600 13px var(--body);padding:8px 12px;border-radius:8px;border:1px solid var(--rule);
  background:var(--paper);color:var(--ink);cursor:pointer;min-height:40px}
.camp{background:var(--surface);border-radius:var(--radius-lg);padding:16px;margin:0 0 14px}
.camp h2{font-size:20px;margin:6px 0 2px;line-height:1.25}
.camp h2 a{color:var(--ink);text-decoration:none}
.camp h2 a:hover{text-decoration:underline}
.where{font-size:13px;color:var(--ink-soft);margin:0 0 8px}
.tags{display:flex;flex-wrap:wrap;gap:6px}
.tag{font:600 11px var(--body);letter-spacing:.02em;padding:3px 8px;border-radius:999px;
  background:var(--paper);color:var(--ink-soft);border:1px solid var(--rule)}
.tag.posted{background:var(--good-wash);color:var(--good);border-color:transparent}
.tag.last{background:var(--surface-sunk);color:var(--ink-soft);border-color:transparent}
.tag.feat{background:var(--now-wash);color:var(--now);border-color:transparent}
dl{display:grid;grid-template-columns:max-content 1fr;gap:4px 12px;font-size:14px;margin:8px 0}
dt{color:var(--ink-soft)}
dd{margin:0;color:var(--ink);min-width:0}
.note{font-size:14px;color:var(--ink-soft);margin:6px 0 10px;line-height:1.5}
.weeks{display:grid;grid-template-columns:repeat(6,1fr);gap:4px;margin:8px 0 4px}
@media (min-width:560px){.weeks{grid-template-columns:repeat(11,1fr)}}
.wk{font:600 12px var(--body);text-align:center;padding:9px 0;border-radius:6px;min-height:40px;
  display:flex;align-items:center;justify-content:center;position:relative}
button.wk[data-n]::after{content:"\\00d7" attr(data-n);position:absolute;top:-7px;right:-5px;min-width:18px;height:16px;
  padding:0 3px;border-radius:8px;background:var(--ink);color:var(--paper);font:700 10px/16px var(--body)}
.builder{background:var(--surface);border-radius:var(--radius-lg);margin:16px 0 4px}
.builder>summary{list-style:none;cursor:pointer;display:flex;align-items:center;justify-content:space-between;
  gap:12px;padding:14px 16px;min-height:48px;font:700 17px var(--body);color:var(--ink)}
.builder>summary::-webkit-details-marker{display:none}
.builder>summary span{font:400 13px var(--body);color:var(--ink-soft)}
.builder>summary::after{content:"";flex:none;width:9px;height:9px;border-right:2px solid var(--now);
  border-bottom:2px solid var(--now);transform:rotate(45deg);margin:-4px 4px 0 0}
.builder[open]>summary::after{transform:rotate(225deg);margin-top:4px}
.b-body{padding:0 16px 16px}
.b-kid{display:flex;gap:10px;align-items:flex-end;margin:0 0 8px}
.b-kid>div{flex:1;max-width:260px}
.b-body label,.b-set legend{font-size:12px;color:var(--ink-soft);display:block;margin:0 0 3px}
.b-body select,.b-body input[type=number]{width:100%;font:15px var(--body);padding:8px;border:1px solid var(--rule);
  border-radius:8px;background:var(--paper);color:var(--ink);min-height:40px;box-sizing:border-box}
.b-link{font:600 13px var(--body);background:none;border:0;color:var(--now);cursor:pointer;padding:8px 4px;min-height:40px}
.b-set{border:0;padding:0;margin:10px 0}
.b-weeks{display:grid;grid-template-columns:repeat(6,1fr);gap:4px}
@media (min-width:560px){.b-weeks{grid-template-columns:repeat(11,1fr)}}
.b-weeks button{font:600 11px var(--body);white-space:nowrap;padding:0 2px;min-height:40px;border-radius:6px;border:1.5px solid var(--rule);
  background:var(--paper);color:var(--ink-soft);cursor:pointer}
.b-weeks button[aria-pressed="true"]{border-color:var(--good);background:var(--good-wash);color:var(--good)}
.b-grid{display:grid;grid-template-columns:repeat(2,1fr);gap:8px;margin:0 0 10px}
@media (min-width:560px){.b-grid{grid-template-columns:repeat(4,1fr)}}
.b-towns{margin:0 0 10px;font-size:14px}
.b-towns summary{cursor:pointer;color:var(--now);font-weight:600;min-height:32px}
#b-towns{display:grid;grid-template-columns:repeat(2,1fr);gap:4px 12px;padding:6px 0}
#b-towns label,.b-check{display:flex;align-items:center;gap:8px;font-size:14px;color:var(--ink);margin:0;min-height:32px}
.b-check{margin:0 0 10px}
.builder [hidden]{display:none!important}
.b-actions{display:flex;flex-wrap:wrap;gap:8px;margin:4px 0 6px}
.b-actions button{font:600 14px var(--body);padding:10px 16px;border-radius:8px;border:1px solid var(--rule);
  background:var(--paper);color:var(--ink);cursor:pointer;min-height:44px}
.b-actions .b-primary{background:var(--now);border-color:var(--now);color:var(--paper)}
.b-msg{font-size:14px;color:var(--ink);margin:0 0 6px}
.b-msg:empty{display:none}
.b-out{padding:0 16px 4px}
.b-out:empty{display:none}
.b-head{font:700 16px var(--body);color:var(--ink);margin:6px 0 8px;line-height:1.4}
.b-child{font-size:15px;margin:14px 0 4px}
.b-plan{list-style:none;padding:0;margin:0 0 8px}
.b-plan li{display:flex;gap:10px;padding:7px 0;border-top:1px solid var(--rule);font-size:14px;line-height:1.45}
.b-plan li.open .b-what{color:var(--ink-soft)}
.b-wk{flex:none;width:52px;font-weight:600;color:var(--ink)}
.b-what{min-width:0}
.b-what .tag{margin-left:6px;vertical-align:1px}
.b-try{display:inline-block;margin:6px 6px 0 0;font:600 13px var(--body);padding:7px 10px;border-radius:8px;
  border:1px solid var(--now);background:var(--paper);color:var(--now);cursor:pointer;min-height:36px}
button.wk{border:1.5px solid var(--now);background:var(--paper);color:var(--now);cursor:pointer}
button.wk.last{border-style:dashed}
button.wk[aria-pressed="true"]{background:var(--now);color:var(--paper)}
.wk.none{color:var(--ink-faint);opacity:.45;border:1px solid transparent;text-decoration:line-through}
.extra,.rule{font-size:12px;color:var(--ink-soft);margin:4px 0 0}
.src{font-size:12px;color:var(--ink-soft);margin:8px 0 0}
.src a{color:inherit}
.key{display:flex;flex-wrap:wrap;gap:6px 14px;font-size:12px;color:var(--ink-soft);margin:0 0 10px}
.key span{display:inline-flex;align-items:center;gap:5px}
.key i{display:inline-block;width:18px;height:12px;border-radius:3px;border:1.5px solid var(--now)}
.key i.d{border-style:dashed}
.key i.p{background:var(--now)}
h2.section{font-size:20px;margin:28px 0 4px;line-height:1.25}
.empty{padding:24px;text-align:center;color:var(--ink-soft);background:var(--surface);border-radius:var(--radius-lg)}
footer{margin-top:32px;padding-top:16px;border-top:1px solid var(--rule);color:var(--ink-soft);font-size:13px}
footer a{color:var(--ink-soft)}
.printonly{display:none}
button:focus-visible,select:focus-visible,a:focus-visible{outline:2px solid var(--now);outline-offset:2px}
@media print{
  body{max-width:none;padding:0;font-size:12px;background:#fff!important;color:#000!important}
  body *{color:#000!important;background:transparent!important}
  .plan{position:static;border:0}
  .filters,.bar,.key,.lede,.small,.crumb,footer,.extra,.note,.strip,.noprint,.nodates{display:none!important}
  .camp{break-inside:avoid;border:1px solid #999;padding:10px;margin:0 0 8px}
  .camp:not(.picked){display:none!important}
  .camp.picked[hidden]{display:block!important}
  .wk.none{display:none}
  button.wk:not([aria-pressed="true"]){display:none}
  button.wk[aria-pressed="true"]{border:1px solid #000}
  .camp h2 a::after{content:" " attr(href);font:400 10px var(--body);word-break:break-all}
  .printonly{display:block}
}
"""


# Plain functions, no DOM: the page uses them and the tests run them in Node.
LOGIC_JS = r"""
function weekIndex(D, iso){
  for (var i = 0; i < D.weeks.length; i++) if (D.weeks[i].iso === iso) return i;
  return -1;
}
function campById(D){ var m = {}; D.camps.forEach(function(c){ m[c.id] = c; }); return m; }
// Saved state may be stale (a camp changed its weeks or left the list) or not ours at all.
function sanitize(raw, D){
  var by = campById(D), st = {picks: {}, f: {}};
  if (!raw || typeof raw !== "object") return st;
  if (raw.f && typeof raw.f === "object") {
    ["age", "town", "day", "max"].forEach(function(k){ if (typeof raw.f[k] === "string") st.f[k] = raw.f[k]; });
    if (typeof raw.f.week === "number" && raw.f.week >= 0 && raw.f.week < D.weeks.length) st.f.week = raw.f.week;
  }
  var p = raw.picks;
  if (p && typeof p === "object") Object.keys(p).forEach(function(id){
    var c = by[id];
    if (!c || !Array.isArray(p[id])) return;
    var keep = p[id].filter(function(iso, k, a){
      var i = weekIndex(D, iso);
      return i >= 0 && c.weeks.indexOf(i) >= 0 && a.indexOf(iso) === k;
    });
    if (keep.length) st.picks[id] = keep.sort();
  });
  var b = sanitizeBuild(raw.b, D, st.picks);
  if (b) st.b = b;
  var form = sanitizeForm(raw.form, D);
  if (form) st.form = form;
  return st;
}
function isAge(v){ return typeof v === "number" && v === Math.floor(v) && v >= 3 && v <= 17; }
// What the last build left: the children, the camp weeks it added and who goes where.
// Anything that no longer matches the picks is dropped; a week it added that lost its
// child becomes an ordinary pick.
function sanitizeBuild(raw, D, picks){
  if (!raw || typeof raw !== "object" || !Array.isArray(raw.kids)) return null;
  var kids = raw.kids.filter(isAge).slice(0, 4);
  if (!kids.length || kids.length !== raw.kids.length) return null;
  var by = campById(D), seen = {}, built = [], added = {};
  (Array.isArray(raw.built) ? raw.built : []).forEach(function(x){
    if (!x || typeof x !== "object") return;
    var c = by[x.id], w = weekIndex(D, x.iso);
    if (!c || w < 0 || c.weeks.indexOf(w) < 0 || typeof x.k !== "number" || x.k < 0 || x.k >= kids.length) return;
    if ((x.day !== "full" && x.day !== "half") || !(picks[x.id] && picks[x.id].indexOf(x.iso) >= 0)) return;
    if (seen[x.k + "|" + x.iso]) return;
    seen[x.k + "|" + x.iso] = true;
    built.push({k: x.k, id: x.id, iso: x.iso, day: x.day});
  });
  var placed = {};
  built.forEach(function(x){ placed[x.id + "|" + x.iso] = true; });
  if (raw.added && typeof raw.added === "object") Object.keys(raw.added).forEach(function(id){
    if (!Array.isArray(raw.added[id])) return;
    var keep = raw.added[id].filter(function(iso, k, a){
      return typeof iso === "string" && placed[id + "|" + iso] && a.indexOf(iso) === k;
    });
    if (keep.length) added[id] = keep.sort();
  });
  return {kids: kids, built: built, added: added};
}
function sanitizeForm(raw, D){
  if (!raw || typeof raw !== "object") return null;
  var towns = {};
  D.camps.forEach(function(c){ towns[c.town] = true; });
  var f = {
    kids: Array.isArray(raw.kids) ? raw.kids.filter(isAge).slice(0, 4) : [],
    weeks: Array.isArray(raw.weeks) ? raw.weeks.filter(function(w, k, a){
      return typeof w === "number" && w >= 0 && w < D.weeks.length && a.indexOf(w) === k; }).sort(function(a, b){ return a - b; }) : [],
    day: raw.day === "full" || raw.day === "half" || raw.day === "either" ? raw.day : "full",
    budget: typeof raw.budget === "number" && raw.budget >= 0 && raw.budget < 1e6 ? Math.round(raw.budget) : null,
    miles: BUILD_MILES.indexOf(raw.miles) >= 0 ? raw.miles : null,
    towns: Array.isArray(raw.towns) ? raw.towns.filter(function(t, k, a){
      return typeof t === "string" && towns[t] && a.indexOf(t) === k; }) : null,
    together: raw.together === true,
    cap: typeof raw.cap === "number" && raw.cap === Math.floor(raw.cap) && raw.cap >= 1 && raw.cap <= D.weeks.length ? raw.cap : null
  };
  if (f.towns && !f.towns.length) f.towns = null;
  return f;
}
function toggle(picks, c, D, w, on){
  var out = {};
  Object.keys(picks).forEach(function(k){ out[k] = picks[k].slice(); });
  var cur = out[c.id] || [];
  (c.whole ? c.weeks : [w]).forEach(function(i){
    var iso = D.weeks[i].iso, at = cur.indexOf(iso);
    if (on && at < 0) cur.push(iso);
    if (!on && at >= 0) cur.splice(at, 1);
  });
  if (cur.length) out[c.id] = cur.sort(); else delete out[c.id];
  return out;
}
// b is what the last build left (sanitizeBuild), or nothing. A pick the parent made is one
// child at the camp's week price; each child the build placed is a seat at the price for
// the day type it chose. Without a build there is one child and every pick is the parent's.
function summarize(picks, D, b){
  var by = campById(D), total = 0, unpriced = 0, short = [];
  var kids = b && b.kids.length ? b.kids.length : 1, added = {}, seats = {};
  if (b) {
    Object.keys(b.added).forEach(function(id){ b.added[id].forEach(function(iso){ added[id + "|" + iso] = true; }); });
    b.built.forEach(function(x){ (seats[x.id + "|" + x.iso] = seats[x.id + "|" + x.iso] || []).push(x.day); });
  }
  var cover = D.weeks.map(function(){ return {n: 0, full: 0}; });
  Object.keys(picks).forEach(function(id){
    var c = by[id], have = 0;
    if (!c) return;
    picks[id].forEach(function(iso){
      var i = weekIndex(D, iso), key = id + "|" + iso;
      if (i < 0) return;
      have++;
      var days = (added[key] ? [] : [c.day === "half" ? "half" : "full"]).concat(seats[key] || []);
      days.forEach(function(day, k){
        cover[i].n++;
        if (day !== "half") cover[i].full++;
        var p = k === 0 && !added[key] ? c.price : weekPrice(c, day);
        if (p == null) unpriced++; else total += p;
      });
    });
    if (have && have < c.min) short.push({name: c.name, min: c.min, have: have});
  });
  function weeksWhere(test){ var out = []; cover.forEach(function(cv, i){ if (test(cv)) out.push(i); }); return out; }
  return {
    any: Object.keys(picks).length > 0, cover: cover, total: total, unpriced: unpriced, short: short, kids: kids,
    covered: weeksWhere(function(cv){ return cv.n >= kids; }).length,
    open: weeksWhere(function(cv){ return cv.n === 0; }),
    part: weeksWhere(function(cv){ return cv.n > 0 && cv.n < kids; }),
    halfOnly: weeksWhere(function(cv){ return cv.n > 0 && cv.full === 0; }),
    // Two half days can be a morning and an afternoon; more camps than children with a full day among them clashes.
    overlap: weeksWhere(function(cv){ return cv.n > kids && cv.full > 0; })
  };
}
function isoToday(d){
  function two(n){ return (n < 10 ? "0" : "") + n; }
  return d.getFullYear() + "-" + two(d.getMonth() + 1) + "-" + two(d.getDate());
}
function nextDates(picks, D, today){
  var by = campById(D), ids = Object.keys(picks).filter(function(id){ return by[id]; });
  var pool = ids.length ? ids.map(function(id){ return by[id]; }) : D.camps;
  return pool.filter(function(c){ return c.keyDate && c.keyDate >= today; })
    .sort(function(a, b){ return a.keyDate < b.keyDate ? -1 : a.keyDate > b.keyDate ? 1 : 0; })
    .slice(0, 3);
}
function priceFor(c, day){
  if (day === "full") return c.price;
  if (day === "half") return c.priceHalf != null ? c.priceHalf : c.price;
  if (c.priceHalf != null && c.price != null) return Math.min(c.price, c.priceHalf);
  return c.price;
}
function matches(c, f){
  var age = f.age ? +f.age : null, max = f.max ? +f.max : null;
  if (age != null && agesFor(c, null) && !(f.day ? takesAge(c, f.day, age)
      : (offersDay(c, "full") && takesAge(c, "full", age)) || (offersDay(c, "half") && takesAge(c, "half", age))
        || (!c.day && takesAge(c, null, age)))) return false;
  if (f.town && c.town !== f.town) return false;
  if (f.day && c.day && c.day !== f.day && c.day !== "both") return false;
  if (max != null) { var p = priceFor(c, f.day); if (p != null && p > max) return false; }
  if (f.week != null && c.weeks.indexOf(f.week) < 0) return false;
  return true;
}

// ---- Build my summer --------------------------------------------------------
// req = {kids: [age, ...], weeks: [grid index, ...], day: "full" | "half" | "either",
//        budget: dollars or null, miles: number or null, towns: [town, ...] or null,
//        together: bool, cap: most weeks for one child at one camp, or null}
// hand = the parent's own picks, {camp id: [Monday, ...]}; the build never moves them.
var BUILD_MILES = [3, 5, 8, 12];
function agesFor(c, day){
  if (c.amin == null && c.amax == null) return null;
  var a = day && c[day] ? c[day] : [c.amin, c.amax];
  return [a[0] == null ? 0 : a[0], a[1] == null ? 99 : a[1]];
}
function takesAge(c, day, age){ var r = agesFor(c, day); return !!r && age >= r[0] && age <= r[1]; }
function offersDay(c, day){ return c.day === day || c.day === "both"; }
function weekPrice(c, day){ return day === "half" && c.priceHalf != null ? c.priceHalf : c.price; }
// The day type a child goes for the day the family asked for; full day first when either will do.
function dayFor(c, mode, age){
  var order = mode === "either" ? ["full", "half"] : [mode];
  for (var i = 0; i < order.length; i++) if (offersDay(c, order[i]) && takesAge(c, order[i], age)) return order[i];
  return null;
}
// Only camps with weeks on the grid and posted ages: a child can't be placed by a guess.
function buildable(c){ return c.weeks.length > 0 && agesFor(c, null) != null; }
function placeOk(c, req){
  return (req.miles == null || c.miles <= req.miles) && (!req.towns || req.towns.indexOf(c.town) >= 0);
}
function fitsSomeDay(c, age){
  if (!agesFor(c, null)) return true;
  return (offersDay(c, "full") && takesAge(c, "full", age)) || (offersDay(c, "half") && takesAge(c, "half", age));
}

// Best plan by, in order: the most child weeks filled, then (when asked) the most weeks with
// every child at one camp, then the fewest weeks with no price posted, then the lowest cost.
// Each week's best choices for all the children are worked out on their own, then a table
// over the weeks keeps the season to the budget; with a per camp limit (and siblings not
// kept together) each child's weeks are matched to camps as a small flow problem instead.
// Whole sessions and blocks of weeks tie weeks together: when the best plan breaks one, the
// search splits on it (leave that camp out, or take it properly) and solves again. limit caps
// how many solves; exact says whether the search finished.
function buildSummer(D, req, hand, limit){
  var by = campById(D), K = req.kids.length, W = D.weeks.length, order = {};
  D.camps.forEach(function(c, i){ order[c.id] = i; });
  var need = D.weeks.map(function(){ return false; });
  req.weeks.forEach(function(w){ if (w >= 0 && w < W) need[w] = true; });
  var plan = req.kids.map(function(){ return D.weeks.map(function(){ return null; }); });
  var handCnt = {};

  // The parent's own picks stay. Each goes to the first child free that week whose age it
  // takes; one that fits nobody still stays on the plan and still costs.
  var handList = [];
  Object.keys(hand).forEach(function(id){
    if (!by[id]) return;
    hand[id].forEach(function(iso){ var w = weekIndex(D, iso); if (w >= 0) handList.push({id: id, w: w, iso: iso}); });
  });
  handList.sort(function(a, b){ return a.w - b.w || order[a.id] - order[b.id]; });
  var floating = [], handCost = 0, handUnpriced = 0;
  handList.forEach(function(h){
    var c = by[h.id];
    if (c.price == null) handUnpriced++; else handCost += c.price;
    for (var k = 0; k < K; k++) {
      if (plan[k][h.w] || !fitsSomeDay(c, req.kids[k])) continue;
      plan[k][h.w] = {id: h.id, day: c.day === "half" ? "half" : "full", hand: true};
      handCnt[k + "|" + h.id] = (handCnt[k + "|" + h.id] || 0) + 1;
      return;
    }
    floating.push({id: h.id, iso: h.iso});
  });

  var budgetSet = req.budget != null, left = budgetSet ? req.budget - handCost : Infinity;
  var cap = req.cap == null ? Infinity : req.cap;
  var togetherOn = !!req.together && K > 1;

  // Every camp that could take each child each open week, best first: priced before
  // unpriced, then cheaper, then dates posted for this season, then nearer.
  var opts = req.kids.map(function(age, k){
    return D.weeks.map(function(x, w){
      if (!need[w] || plan[k][w]) return [];
      var list = [];
      D.camps.forEach(function(c){
        if (!buildable(c) || c.weeks.indexOf(w) < 0 || !placeOk(c, req)) return;
        var day = dayFor(c, req.day, age);
        if (!day) return;
        var p = weekPrice(c, day);
        if (budgetSet && p == null) return;
        if (c.whole && (c.weeks.length > cap || !c.weeks.every(function(x2){ return need[x2] && !plan[k][x2]; }))) return;
        if ((handCnt[k + "|" + c.id] || 0) >= cap) return;
        list.push({id: c.id, day: day, p: p});
      });
      return list.sort(function(a, b){
        var ca = by[a.id], cb = by[b.id];
        return (a.p == null) - (b.p == null) || (a.p || 0) - (b.p || 0) ||
          (ca.basis === "last") - (cb.basis === "last") || ca.miles - cb.miles || order[a.id] - order[b.id];
      });
    });
  });

  function better(a, b){
    if (a.f !== b.f) return a.f > b.f;
    if (togetherOn && a.t !== b.t) return a.t > b.t;
    if (a.u !== b.u) return a.u < b.u;
    return a.cost < b.cost;
  }

  function allowed(node, k, w){
    return opts[k][w].filter(function(o){
      if (node.ban[k + "|" + o.id] || node.ban[k + "|" + w + "|" + o.id]) return false;
      if (cap === Infinity) return true;
      var n = handCnt[k + "|" + o.id] || 0;
      node.force.forEach(function(x){ if (x.k === k && x.id === o.id) n++; });
      return n < cap;
    });
  }
  // One solve with some camps left out (ban) and some weeks fixed (force). It ignores whole
  // sessions and blocks of weeks (and, with siblings together, the per camp limit), so its
  // answer is the best any plan in this branch could do.
  function relax(node){
    var fixed = plan.map(function(row){ return row.slice(); }), fc = 0, fu = 0, ff = 0;
    for (var i = 0; i < node.force.length; i++) {
      var x = node.force[i];
      if (fixed[x.k][x.w]) return null;
      fixed[x.k][x.w] = {id: x.id, day: x.day, hand: false};
      ff++;
      if (x.p == null) fu++; else fc += x.p;
    }
    if (fc > left) return null;
    var base = {f: ff, u: fu, cost: fc, cells: node.force.map(function(x){ return {k: x.k, w: x.w, id: x.id, day: x.day, p: x.p}; })};
    var sol = cap < Infinity && !togetherOn ? byFlow(node, fixed, base) : byWeeks(node, fixed, base);
    if (sol) sol.t = K > 1 ? countTogether(fixed) : 0;
    return sol;
  }

  // The per camp limit, exactly: for each child, weeks flow to camps that can take no more than
  // the limit, cheapest first (shortest paths, one more week at a time). Each extra week costs at
  // least as much as the one before, so with a budget the cheapest extra weeks across all
  // children are taken in turn until the money runs out.
  function byFlow(node, fixed, sol){
    var UNP = 1e9, per = [];
    for (var k = 0; k < K; k++) {
      var weeks = [], camps = {}, ids = [];
      for (var w = 0; w < W; w++) if (need[w] && !fixed[k][w]) weeks.push(w);
      weeks.forEach(function(w2){ allowed(node, k, w2).forEach(function(o){ if (!camps[o.id]) { camps[o.id] = true; ids.push(o.id); } }); });
      var room = {};
      for (var q = 0; q < ids.length; q++) {
        var used = handCnt[k + "|" + ids[q]] || 0;
        node.force.forEach(function(x){ if (x.k === k && x.id === ids[q]) used++; });
        room[ids[q]] = cap - used;
        if (room[ids[q]] < 0) return null;
      }
      // Nodes: 0 source, 1..weeks, then camps, then the sink.
      var n = 2 + weeks.length + ids.length, sink = n - 1, edges = [], adj = [];
      for (var v = 0; v < n; v++) adj.push([]);
      var add = function(a, b, capa, cost, o, wk){
        adj[a].push(edges.length); edges.push({to: b, cap: capa, cost: cost, o: o, w: wk});
        adj[b].push(edges.length); edges.push({to: a, cap: 0, cost: -cost});
      };
      weeks.forEach(function(w3, wi){
        add(0, 1 + wi, 1, 0);
        allowed(node, k, w3).forEach(function(o, rank){
          var cost = o.p == null ? UNP : o.p * 1000 + Math.min(rank, 9);
          add(1 + wi, 1 + weeks.length + ids.indexOf(o.id), 1, cost, o, w3);
        });
      });
      ids.forEach(function(id, ci){ add(1 + weeks.length + ci, sink, room[id], 0); });
      var steps = [];
      for (;;) {
        var dist = [], prev = [];
        for (v = 0; v < n; v++) { dist.push(Infinity); prev.push(-1); }
        dist[0] = 0;
        for (var round = 0, moved = true; moved && round < n; round++) {
          moved = false;
          for (v = 0; v < n; v++) {
            if (dist[v] === Infinity) continue;
            for (var e = 0; e < adj[v].length; e++) {
              var ed = edges[adj[v][e]];
              if (ed.cap > 0 && dist[v] + ed.cost < dist[ed.to]) { dist[ed.to] = dist[v] + ed.cost; prev[ed.to] = adj[v][e]; moved = true; }
            }
          }
        }
        if (dist[sink] === Infinity) break;
        for (v = sink; v !== 0; v = edges[prev[v] ^ 1].to) { edges[prev[v]].cap--; edges[prev[v] ^ 1].cap++; }
        var cells = [];
        edges.forEach(function(ed2, idx){ if (ed2.o && ed2.cap === 0 && idx % 2 === 0) cells.push({k: k, w: ed2.w, id: ed2.o.id, day: ed2.o.day, p: ed2.o.p}); });
        steps.push({dist: dist[sink], cells: cells});
      }
      per.push(steps);
    }
    var take = per.map(function(){ return 0; });
    if (!budgetSet) take = per.map(function(steps){ return steps.length; });
    else {
      var spent = sol.cost, dollars = function(cells){ return cells.reduce(function(s, x){ return s + (x.p || 0); }, 0); };
      for (;;) {
        var pick = -1, pickDist = Infinity;
        for (var k2 = 0; k2 < K; k2++) if (take[k2] < per[k2].length && per[k2][take[k2]].dist < pickDist) { pick = k2; pickDist = per[k2][take[k2]].dist; }
        if (pick < 0) break;
        var before = take[pick] ? dollars(per[pick][take[pick] - 1].cells) : 0, after = dollars(per[pick][take[pick]].cells);
        if (spent + after - before > left) break;
        spent += after - before;
        take[pick]++;
      }
    }
    per.forEach(function(steps, k3){
      if (!take[k3]) return;
      steps[take[k3] - 1].cells.forEach(function(x){
        sol.cells.push(x);
        fixed[x.k][x.w] = {id: x.id, day: x.day, hand: false};
        sol.f++;
        if (x.p == null) sol.u++; else sol.cost += x.p;
      });
    });
    return sol;
  }

  // Week by week: each week's best choices for all the children, then (with a budget) a table
  // of the least each count of weeks filled, and weeks together, can cost.
  function byWeeks(node, fixed, sol){
    var menus = [];
    for (var w = 0; w < W; w++) {
      var kids = [], fixedIds = [], k;
      for (k = 0; k < K; k++) {
        if (fixed[k][w]) fixedIds.push(fixed[k][w].id);
        else if (need[w]) kids.push(k);
      }
      var allSame = fixedIds.every(function(id){ return id === fixedIds[0]; });
      var lists = kids.map(function(k2){ return allowed(node, k2, w); });
      // Children chosen one by one, each the cheapest priced camp, an unpriced one, or none.
      var states = [{df: 0, du: 0, dc: 0, pick: []}];
      lists.forEach(function(list){
        var priced = null, unpriced = null, next = {};
        for (var q = 0; q < list.length; q++) {
          if (list[q].p != null) { if (!priced) priced = list[q]; }
          else if (!unpriced) unpriced = list[q];
        }
        var choices = [null];
        if (priced) choices.push(priced);
        if (unpriced) choices.push(unpriced);
        states.forEach(function(s){
          choices.forEach(function(o){
            var df = s.df + (o ? 1 : 0), du = s.du + (o && o.p == null ? 1 : 0), dc = s.dc + (o && o.p != null ? o.p : 0);
            var key = df + "|" + du;
            if (!next[key] || dc < next[key].dc) next[key] = {df: df, du: du, dc: dc, pick: s.pick.concat([o])};
          });
        });
        states = Object.keys(next).map(function(key){ return next[key]; });
      });
      var base = kids.length === 0 && fixedIds.length === K && K > 1 && allSame ? 1 : 0;
      var menu = states.map(function(s){ return {df: s.df, dt: base, du: s.du, dc: s.dc, kids: kids, pick: s.pick}; });
      // Every child at one camp: each child free that week takes the same camp.
      if (togetherOn && kids.length && kids.length + fixedIds.length === K && allSame) {
        var common = lists.length ? lists[0].map(function(o){ return o.id; }) : [];
        lists.slice(1).forEach(function(list){
          var ids = list.map(function(o){ return o.id; });
          common = common.filter(function(id){ return ids.indexOf(id) >= 0; });
        });
        if (fixedIds.length) common = common.filter(function(id){ return id === fixedIds[0]; });
        common.forEach(function(id){
          var pick = lists.map(function(list){ return list.filter(function(o){ return o.id === id; })[0]; });
          var du = pick.filter(function(o){ return o.p == null; }).length;
          var dc = pick.reduce(function(sum, o){ return sum + (o.p || 0); }, 0);
          menu.push({df: kids.length, dt: 1, du: du, dc: dc, kids: kids, pick: pick});
        });
      }
      menus.push(menu);
    }
    var chosen = [];
    if (!budgetSet) {
      // No budget: every week stands alone, so the best week by week is the best season.
      menus.forEach(function(menu){
        var b = null;
        menu.forEach(function(e){
          if (!b || better({f: e.df, t: e.dt, u: e.du, cost: e.dc}, {f: b.df, t: b.dt, u: b.du, cost: b.dc})) b = e;
        });
        chosen.push(b);
      });
    } else {
      // A budget: for each count of weeks filled (and weeks together), the least it can cost.
      var layers = [], layer = {"0|0": {f: 0, t: 0, cost: 0}}, room = left - sol.cost;
      menus.forEach(function(menu){
        var next = {};
        Object.keys(layer).forEach(function(key){
          var s = layer[key];
          menu.forEach(function(e){
            var cost = s.cost + e.dc;
            if (cost > room) return;
            var f = s.f + e.df, t = togetherOn ? s.t + e.dt : 0, k2 = f + "|" + t;
            if (!next[k2] || cost < next[k2].cost) next[k2] = {f: f, t: t, cost: cost, from: key, e: e};
          });
        });
        layers.push(next);
        layer = next;
      });
      var end = null;
      Object.keys(layer).forEach(function(key){
        var s = layer[key];
        if (!end || better({f: s.f, t: s.t, u: 0, cost: s.cost}, {f: end.f, t: end.t, u: 0, cost: end.cost})) end = s;
      });
      for (var w3 = W - 1; w3 >= 0; w3--) { chosen[w3] = end.e; end = w3 > 0 ? layers[w3 - 1][end.from] : null; }
    }
    chosen.forEach(function(e, w4){
      sol.f += e.df; sol.u += e.du; sol.cost += e.dc;
      e.kids.forEach(function(k3, q){
        var o = e.pick[q];
        if (o) { sol.cells.push({k: k3, w: w4, id: o.id, day: o.day, p: o.p}); fixed[k3][w4] = {id: o.id, day: o.day, hand: false}; }
      });
    });
    return sol;
  }
  function countTogether(p2){
    var n = 0;
    for (var w = 0; w < W; w++) {
      var first = p2[0][w];
      if (!first) continue;
      for (var k = 1; k < K; k++) if (!p2[k][w] || p2[k][w].id !== first.id) break;
      if (k === K) n++;
    }
    return n;
  }
  // The first linking rule a plan breaks, and the branches that mend it.
  function mend(sol, node){
    var used = {};
    sol.cells.forEach(function(x){ (used[x.k + "|" + x.id] = used[x.k + "|" + x.id] || []).push(x.w); });
    var keys = Object.keys(used).sort();
    for (var i = 0; i < keys.length; i++) {
      var key = keys[i], k = +key.slice(0, key.indexOf("|")), id = key.slice(key.indexOf("|") + 1), c = by[id];
      var ws = used[key], total = ws.length + (handCnt[key] || 0);
      var banned = withBan(node, key);
      if (c.whole && ws.length !== c.weeks.length) {
        var take = takeWeeks(node, k, c, c.weeks);
        return take ? [take, banned] : [banned];
      }
      if (c.min > 1 && total < c.min) {
        // Keep the weeks it chose and add one more of the camp's weeks (each a branch), or drop the camp.
        var out = [];
        c.weeks.forEach(function(w){
          if (ws.indexOf(w) >= 0) return;
          var t2 = takeWeeks(node, k, c, ws.concat([w]));
          if (t2) out.push(t2);
        });
        return out.concat([banned]);
      }
      if (total > cap) {
        // Over the per camp limit: take this camp for its first free week here, or not that week.
        var loose = ws.filter(function(w){ return !node.force.some(function(x){ return x.k === k && x.w === w; }); });
        if (!loose.length) return [];
        var keep = takeWeeks(node, k, c, [loose[0]]);
        return (keep ? [keep] : []).concat([withBan(node, k + "|" + loose[0] + "|" + id)]);
      }
    }
    return null;
  }
  function withBan(node, key){
    var ban = {};
    for (var b in node.ban) ban[b] = true;
    ban[key] = true;
    return {ban: ban, force: node.force};
  }
  // Fix child k at camp c for these weeks (those already fixed there are kept as they are).
  function takeWeeks(node, k, c, weeks){
    var add = [];
    for (var i = 0; i < weeks.length; i++) {
      var w = weeks[i], have = node.force.filter(function(x){ return x.k === k && x.w === w; })[0];
      if (have) { if (have.id !== c.id) return null; continue; }
      var o = opts[k][w].filter(function(x){ return x.id === c.id; })[0];
      if (!o || node.ban[k + "|" + c.id] || node.ban[k + "|" + w + "|" + c.id]) return null;
      add.push({k: k, w: w, id: c.id, day: o.day, p: o.p});
    }
    return add.length ? {ban: node.ban, force: node.force.concat(add)} : null;
  }

  var best = null, nodes = 0, exact = true, lim = limit || 400;
  function visit(node){
    if (!exact) return;
    if (++nodes > lim) { exact = false; return; }
    var sol = relax(node);
    if (!sol || (best && !better(sol, best))) return;
    var kids = mend(sol, node);
    if (!kids) { best = sol; return; }
    kids.forEach(visit);
  }
  visit({ban: {}, force: []});
  if (!best) best = {f: 0, t: K > 1 ? countTogether(plan) : 0, u: 0, cost: 0, cells: []};

  var built = [], picks = {}, added = {};
  best.cells.sort(function(a, b){ return a.k - b.k || a.w - b.w; }).forEach(function(x){
    plan[x.k][x.w] = {id: x.id, day: x.day, hand: false};
    built.push({k: x.k, id: x.id, iso: D.weeks[x.w].iso, day: x.day});
  });
  Object.keys(hand).forEach(function(id){ if (by[id]) picks[id] = hand[id].filter(function(iso){ return weekIndex(D, iso) >= 0; }).slice(); });
  built.forEach(function(x){
    var mine = hand[x.id] && hand[x.id].indexOf(x.iso) >= 0;
    if (!picks[x.id]) picks[x.id] = [];
    if (picks[x.id].indexOf(x.iso) < 0) picks[x.id].push(x.iso);
    if (!mine) { if (!added[x.id]) added[x.id] = []; if (added[x.id].indexOf(x.iso) < 0) added[x.id].push(x.iso); }
  });
  Object.keys(picks).forEach(function(id){ if (picks[id].length) picks[id].sort(); else delete picks[id]; });
  Object.keys(added).forEach(function(id){ added[id].sort(); });
  var handFilled = 0;
  plan.forEach(function(row){ row.forEach(function(cell, w){ if (cell && cell.hand && need[w]) handFilled++; }); });
  return {
    plan: plan, built: built, picks: picks, added: added, floating: floating,
    cost: handCost + best.cost, unpriced: handUnpriced + best.u,
    filled: handFilled + best.f, slots: K * need.filter(Boolean).length,
    together: K > 1 ? countTogether(plan) : 0, handCost: handCost, exact: exact, nodes: nodes
  };
}

function withChange(req, ch){
  var r = {}, k;
  for (k in req) r[k] = req[k];
  for (k in ch) r[k] = ch[k];
  return r;
}
function money(n){ return "$" + Math.round(n).toLocaleString("en-US"); }

// For each child week the build left open: why, in plain words, and changes it has already
// tried that fill it. A limit is named only if taking it away fills that week.
function explain(D, req, hand, res, limit){
  var cache = {};
  function solve(ch){
    var r = withChange(req, ch), key = JSON.stringify(r);
    if (!cache[key]) cache[key] = buildSummer(D, r, hand, limit);
    return cache[key];
  }
  function fills(ch, k, w){ var out = solve(ch); return !!out.plan[k][w] && out.filled >= res.filled; }
  var limits = [];
  if (req.day !== "either") limits.push({key: "day", ch: {day: "either"}});
  if (req.miles != null || req.towns) limits.push({key: "place", ch: {miles: null, towns: null}});
  if (req.budget != null) limits.push({key: "budget", ch: {budget: null}});
  if (req.cap != null) limits.push({key: "cap", ch: {cap: null}});
  var townMiles = {};
  D.camps.forEach(function(c){ if (buildable(c)) townMiles[c.town] = Math.min(townMiles[c.town] || 99, c.miles); });

  function tries(L, k, w){
    var out = [];
    if (L.key === "day") {
      out.push({label: req.day === "full" ? "Allowing half day covers it" : "Allowing full day covers it", ch: L.ch});
    } else if (L.key === "place") {
      if (req.miles != null) {
        var steps = BUILD_MILES.filter(function(m){ return m > req.miles; });
        for (var i = 0; i < steps.length; i++) {
          if (fills({miles: steps[i]}, k, w)) { out.push({label: "Driving up to " + steps[i] + " miles covers it", ch: {miles: steps[i]}}); break; }
        }
      }
      if (req.towns) {
        Object.keys(townMiles).filter(function(t){ return req.towns.indexOf(t) < 0; })
          .sort(function(a, b){ return townMiles[a] - townMiles[b] || (a < b ? -1 : 1); })
          .forEach(function(t){
            var ch = {towns: req.towns.concat([t])};
            if (out.length < 2 && fills(ch, k, w)) out.push({label: "Adding " + t + " covers it", ch: ch});
          });
      }
      if (!out.length) out.push({label: req.towns && req.miles != null ? "Any town and distance covers it"
        : req.towns ? "Any town covers it" : "Any distance covers it", ch: L.ch});
    } else if (L.key === "budget") {
      var free = solve(L.ch).plan[k][w], spare = req.budget - res.cost;
      if (free && weekPrice(D.camps.filter(function(c){ return c.id === free.id; })[0], free.day) == null) {
        out.push({label: "Clearing the budget covers it", ch: L.ch});
      } else {
        var age = req.kids[k], extras = [];
        D.camps.forEach(function(c){
          if (!buildable(c) || c.weeks.indexOf(w) < 0 || !placeOk(c, req)) return;
          var day = dayFor(c, req.day, age), p = day && weekPrice(c, day);
          if (p == null) return;
          var x = (c.whole ? p * c.weeks.length : p) - spare;
          if (x > 0 && extras.indexOf(x) < 0) extras.push(x);
        });
        extras.sort(function(a, b){ return a - b; });
        extras.push(solve(L.ch).cost - req.budget);
        for (var j = 0; j < extras.length && j < 5; j++) {
          var ch2 = {budget: req.budget + extras[j]};
          if (extras[j] > 0 && fills(ch2, k, w)) { out.push({label: money(extras[j]) + " more covers it", ch: ch2}); break; }
        }
        if (!out.length) out.push({label: "Clearing the budget covers it", ch: L.ch});
      }
    } else if (L.key === "cap") {
      for (var c2 = req.cap + 1; c2 <= req.cap + 3; c2++) {
        if (fills({cap: c2}, k, w)) { out.push({label: "Allowing " + c2 + " weeks at one camp covers it", ch: {cap: c2}}); break; }
      }
      if (!out.length) out.push({label: "No limit at one camp covers it", ch: L.ch});
    }
    return out;
  }
  function why(L, k, w){
    if (L.key === "day") return req.day === "full" ? "No full day camp fits it." : "No half day camp fits it.";
    if (L.key === "place") return "The camps that could take it are " + (req.towns && req.miles != null
      ? "outside the towns and distance you chose." : req.towns ? "outside the towns you chose."
      : "farther than " + req.miles + " miles.");
    if (L.key === "budget") {
      var free = solve(L.ch).plan[k][w];
      if (free && weekPrice(D.camps.filter(function(c){ return c.id === free.id; })[0], free.day) == null)
        return "The camps that run then post no price, and with a budget set those are left out.";
      return res.handCost > req.budget ? "Your own picks already come to more than the budget."
        : "It would go over your budget.";
    }
    return "Your limit of " + req.cap + " week" + (req.cap > 1 ? "s" : "") + " at any one camp leaves it open.";
  }
  var NAMES = {day: "the day type", place: "the towns or distance", budget: "the budget", cap: "the weeks at one camp"};
  var out = [];
  req.kids.forEach(function(age, k){
    req.weeks.slice().sort(function(a, b){ return a - b; }).forEach(function(w){
      if (res.plan[k][w]) return;
      var item = {k: k, w: w, why: [], tries: []};
      var causes = limits.filter(function(L){ return fills(L.ch, k, w); });
      // Could any camp take this child this week under these limits, money and the per camp
      // limit aside? If so, the day type or distance only helps indirectly (cheaper camps on
      // other weeks leave money for this one), so it is offered as a change but not named as why.
      var takes = function(r){
        return D.camps.some(function(c){
          if (!buildable(c) || c.weeks.indexOf(w) < 0 || !placeOk(c, r)) return false;
          var day = dayFor(c, r.day, age);
          return !!day && (r.budget == null || weekPrice(c, day) != null);
        });
      };
      var now = takes(req), later = [];
      causes.forEach(function(L){
        var direct = L.key === "day" || L.key === "place" ? !now && takes(withChange(req, L.ch)) : true;
        if (direct) { item.why.push(why(L, k, w)); item.tries = item.tries.concat(tries(L, k, w)); }
        else later = later.concat(tries(L, k, w));
      });
      item.tries = item.tries.concat(later);
      if (causes.length && !item.why.length) item.why.push("Loosening one of your limits covers it.");
      if (!causes.length) {
        var pair = null;
        for (var a = 0; a < limits.length && !pair; a++) for (var b = a + 1; b < limits.length && !pair; b++) {
          var ch = withChange(limits[a].ch, limits[b].ch);
          if (fills(ch, k, w)) pair = {a: limits[a], b: limits[b], ch: ch};
        }
        var all = {};
        limits.forEach(function(L){ all = withChange(all, L.ch); });
        if (pair) {
          item.why.push("Two of your limits together leave it open: " + NAMES[pair.a.key] + " and " + NAMES[pair.b.key] + ".");
          item.tries.push({label: "Loosening both covers it", ch: pair.ch});
        } else if (limits.length > 2 && fills(all, k, w)) {
          item.why.push("Your limits together leave it open.");
          item.tries.push({label: "Loosening all of them covers it", ch: all});
        } else {
          var takers = D.camps.filter(function(c){ return buildable(c) && c.weeks.indexOf(w) >= 0 && fitsSomeDay(c, age); });
          item.why.push(!takers.length ? "No camp on the grid that posts its ages takes a " + age + " year old that week."
            : takers.every(function(c){ return c.whole || c.min > 1; })
              ? "The camps that take a " + age + " year old that week sell whole sessions or blocks of weeks, and those don't fit the weeks you chose."
              : "No camp fits that week alongside the rest of the plan.");
        }
      }
      out.push(item);
    });
  });
  return out;
}
"""


_SCRIPT = r"""<script>
(function(){
var D = __DATA__;
__LOGIC__
// Counted only when the page is live and on the real site, so tests never reach a camp's number.
var LIVE = D.live && /(^|\.)localspothq\.com$/.test(location.hostname);
var KEY = "campPlanner:" + D.season;
function load(){ try { return JSON.parse(localStorage.getItem(KEY) || "null"); } catch(e){ return null; } }
function save(){ try { localStorage.setItem(KEY, JSON.stringify(st)); } catch(e){} }
function track(name, p){
  if (LIVE && typeof gtag === "function") { p.transport_type = "beacon"; gtag("event", name, p); }
  else (window.__campEvents = window.__campEvents || []).push([name, p]);
}
var st = sanitize(load(), D), byId = campById(D);

var cards = [].slice.call(document.querySelectorAll(".camp"));
var strip = document.getElementById("strip");
var sel = {age: document.getElementById("f-age"), town: document.getElementById("f-town"),
           day: document.getElementById("f-day"), max: document.getElementById("f-max")};
var shown = document.getElementById("shown"), empty = document.getElementById("empty");
var weekNote = document.getElementById("weeknote");

function labels(ix){ return ix.map(function(i){ return D.weeks[i].label; }).join(", "); }
function text(id, s){ document.getElementById(id).textContent = s; }
function fmtDate(iso){
  return new Date(iso + "T12:00:00").toLocaleDateString("en-US", {month: "short", day: "numeric"});
}
function filters(){
  return {age: sel.age.value, town: sel.town.value, day: sel.day.value, max: sel.max.value, week: st.f.week};
}

function seatsAt(id, iso){
  var n = st.b && st.b.added[id] && st.b.added[id].indexOf(iso) >= 0 ? 0 : 1;
  if (st.b) st.b.built.forEach(function(x){ if (x.id === id && x.iso === iso) n++; });
  return n;
}
function draw(){
  var s = summarize(st.picks, D, st.b), many = s.kids > 1;
  [].forEach.call(strip.children, function(b, i){
    var cv = s.cover[i], clash = s.overlap.indexOf(i) >= 0, on = st.f.week === i, part = cv.n > 0 && cv.n < s.kids;
    b.classList.toggle("cov", cv.n >= s.kids);
    b.classList.toggle("halfcov", (cv.n > 0 && cv.full === 0) || part);
    b.classList.toggle("dbl", clash);
    b.setAttribute("aria-pressed", on ? "true" : "false");
    b.setAttribute("aria-label", "Week of " + D.weeks[i].label + ": " +
      (cv.n === 0 ? "open" : clash ? cv.n + " camps booked" : part ? "covered for " + cv.n + " of " + s.kids + " children"
        : cv.full ? "covered" : "half day only") +
      ". Show only camps that run that week.");
  });

  text("s-cov", s.covered + " of " + D.weeks.length + " weeks covered" +
    (many ? (s.kids === 2 ? " for both children" : " for all " + s.kids + " children") : ""));
  text("s-line", !s.any ? "· tap the weeks you want below"
    : "· " + (s.total ? "about " + money(s.total) + (s.unpriced ? "+" : "") : "no prices posted") +
      (s.overlap.length ? " · " + s.overlap.length + " week" + (s.overlap.length > 1 ? "s" : "") + " double booked" : ""));
  var total = document.getElementById("s-total");
  total.textContent = "";
  if (s.any && s.total) {
    total.appendChild(document.createTextNode("Season estimate "));
    var strong = document.createElement("strong"); strong.textContent = money(s.total); total.appendChild(strong);
    total.appendChild(document.createTextNode(
      (s.unpriced ? ", plus " + s.unpriced + " week" + (s.unpriced > 1 ? "s" : "") + " with no price posted" : "") +
      ". It uses the full day price where a camp offers both (unless the builder chose half day), at non member and non resident rates."));
  } else if (s.any) {
    total.textContent = "No price is posted yet for the weeks you picked.";
  }
  text("s-gap", !s.any ? "" : (s.open.length
      ? "Still open: " + labels(s.open) + ". Tap a week in the strip to see who runs it. " : "") +
    (s.part.length ? "Not every child covered: " + labels(s.part) + ". " : "") +
    (s.halfOnly.length ? "Half day only: " + labels(s.halfOnly) + "." : ""));
  text("s-dbl", s.overlap.length ? "More than one camp the week of " + labels(s.overlap) +
    ", at least one of them full day. Check that is what you meant." : "");
  text("s-short", s.short.map(function(x){
    return x.name + " is sold in blocks of " + x.min + " weeks or more; you picked " + x.have + ".";
  }).join(" "));
  var nd = nextDates(st.picks, D, isoToday(new Date()));
  text("s-next", nd.length ? "Coming up: " + nd.map(function(c){
    return fmtDate(c.keyDate) + ", " + c.name + " " + c.keyLabel; }).join("; ") + "." : "");

  var f = filters(), n = 0, unpricedShown = 0;
  cards.forEach(function(el){
    var c = byId[el.dataset.id], ok = matches(c, f);
    el.hidden = !ok;
    if (ok) { n++; if (priceFor(c, f.day) == null) unpricedShown++; }
    var mine = (st.picks[c.id] || []).map(function(iso){ return weekIndex(D, iso); });
    el.classList.toggle("picked", mine.length > 0);
    [].forEach.call(el.querySelectorAll("button.wk"), function(b){
      var w = +b.dataset.w, on = mine.indexOf(w) >= 0, n = on ? seatsAt(c.id, D.weeks[w].iso) : 0;
      b.setAttribute("aria-pressed", on ? "true" : "false");
      if (n > 1) b.setAttribute("data-n", n); else b.removeAttribute("data-n");
      b.setAttribute("aria-label", "Week of " + D.weeks[w].label + (n > 1 ? ", " + n + " children" : "") + (on ? ": remove" : ": add"));
    });
  });
  shown.textContent = n + " of " + cards.length + " camps" +
    (f.max && unpricedShown ? " (" + unpricedShown + " with no price posted)" : "");
  empty.hidden = n > 0;
  var nodates = document.getElementById("nodates");
  if (nodates) nodates.hidden = !nodates.querySelector(".camp:not([hidden])");
  weekNote.hidden = f.week == null;
  if (f.week != null) text("weeklabel", D.weeks[f.week].label);
}

Object.keys(sel).forEach(function(k){
  var s = sel[k];
  if (st.f[k] != null && [].some.call(s.options, function(o){ return o.value === st.f[k]; })) s.value = st.f[k];
  s.addEventListener("change", function(){ st.f[k] = s.value; save(); draw(); });
});
[].forEach.call(strip.children, function(b, i){
  b.addEventListener("click", function(){ st.f.week = st.f.week === i ? null : i; save(); draw(); });
});
document.getElementById("clearweek").addEventListener("click", function(){ st.f.week = null; save(); draw(); });
// Two taps, no browser dialog: the first arms the button for a few seconds.
var clearBtn = document.getElementById("clearall"), armed = null;
clearBtn.addEventListener("click", function(){
  if (!Object.keys(st.picks).length) return;
  if (armed) {
    clearTimeout(armed); armed = null; clearBtn.textContent = "Clear picks";
    st.picks = {}; delete st.b; save(); draw(); showResult(null); return;
  }
  clearBtn.textContent = "Tap again to clear all";
  armed = setTimeout(function(){ armed = null; clearBtn.textContent = "Clear picks"; }, 4000);
});
document.getElementById("print").addEventListener("click", function(){ window.print(); });
cards.forEach(function(el){
  el.addEventListener("click", function(ev){
    var b = ev.target.closest("button.wk");
    if (b) {
      st.picks = toggle(st.picks, byId[el.dataset.id], D, +b.dataset.w, b.getAttribute("aria-pressed") !== "true");
      // A week taken off drops whoever the build put there; a week put on is the parent's own.
      if (st.b) { st.b = sanitizeBuild(st.b, D, st.picks); if (!st.b) delete st.b; }
      save(); draw(); return;
    }
    var a = ev.target.closest("a[data-out]");
    if (a) track("camp_click", {camp_id: el.dataset.id, link_type: a.dataset.out});
  });
});

// ---- Build my summer: the form, one tap, and what it found ----
var bx = function(id){ return document.getElementById(id); };
var box = bx("builder"), out = bx("b-out"), msg = bx("b-msg");
var form = st.form || {kids: [], weeks: D.weeks.map(function(w, i){ return i; }), day: "full",
  budget: null, miles: null, towns: null, together: false, cap: null};
var rows = form.kids.length ? form.kids.slice() : [""];
function el(tag, cls, txt){ var n = document.createElement(tag); if (cls) n.className = cls; if (txt != null) n.textContent = txt; return n; }
function drawKids(){
  var wrap = bx("b-kids");
  wrap.textContent = "";
  rows.forEach(function(v, i){
    var row = el("div", "b-kid"), lab = el("label", null, "Child " + (i + 1) + ", age this summer");
    var s = el("select");
    s.id = "b-age-" + i; lab.htmlFor = s.id;
    s.appendChild(el("option", null, "Pick an age")).value = "";
    for (var a = 3; a <= 17; a++) s.appendChild(el("option", null, String(a))).value = String(a);
    s.value = v === "" ? "" : String(v);
    s.addEventListener("change", function(){ rows[i] = s.value === "" ? "" : +s.value; });
    var cell = el("div");
    cell.appendChild(lab); cell.appendChild(s); row.appendChild(cell);
    if (rows.length > 1) {
      var rm = el("button", "b-link", "Remove");
      rm.type = "button";
      rm.setAttribute("aria-label", "Remove child " + (i + 1));
      rm.addEventListener("click", function(){ rows.splice(i, 1); drawKids(); });
      row.appendChild(rm);
    }
    wrap.appendChild(row);
  });
  bx("b-add").hidden = rows.length >= 4;
  bx("b-tog").hidden = rows.length < 2;
}
function drawForm(){
  drawKids();
  [].forEach.call(bx("b-weeks").children, function(b, i){ b.setAttribute("aria-pressed", form.weeks.indexOf(i) >= 0 ? "true" : "false"); });
  bx("b-day").value = form.day;
  bx("b-budget").value = form.budget == null ? "" : String(form.budget);
  bx("b-miles").value = form.miles == null ? "" : String(form.miles);
  bx("b-cap").value = form.cap == null ? "" : String(form.cap);
  bx("b-together").checked = !!form.together;
  var n = 0;
  [].forEach.call(bx("b-towns").querySelectorAll("input"), function(cb){
    cb.checked = !!form.towns && form.towns.indexOf(cb.value) >= 0;
    if (cb.checked) n++;
  });
  text("b-towns-sum", n ? "Only some towns (" + n + " chosen)" : "Only some towns");
}
bx("b-add").addEventListener("click", function(){ if (rows.length < 4) { rows.push(""); drawKids(); } });
[].forEach.call(bx("b-weeks").children, function(b, i){
  b.addEventListener("click", function(){
    var at = form.weeks.indexOf(i);
    if (at >= 0) form.weeks.splice(at, 1); else form.weeks.push(i);
    form.weeks.sort(function(a, b2){ return a - b2; });
    b.setAttribute("aria-pressed", at >= 0 ? "false" : "true");
  });
});
bx("b-towns").addEventListener("change", function(){
  var chosen = [].filter.call(bx("b-towns").querySelectorAll("input"), function(cb){ return cb.checked; })
    .map(function(cb){ return cb.value; });
  form.towns = chosen.length ? chosen : null;
  text("b-towns-sum", chosen.length ? "Only some towns (" + chosen.length + " chosen)" : "Only some towns");
});
function readForm(){
  if (rows.some(function(v){ return v === ""; })) { msg.textContent = "Pick an age for each child."; return null; }
  if (!form.weeks.length) { msg.textContent = "Pick at least one week that needs camp."; return null; }
  var budget = bx("b-budget").value.trim() === "" ? null : Math.round(+bx("b-budget").value);
  if (budget != null && !(budget >= 0)) { msg.textContent = "The budget needs to be a number of dollars."; return null; }
  msg.textContent = "";
  return sanitizeForm({kids: rows.slice(), weeks: form.weeks.slice(), day: bx("b-day").value, budget: budget,
    miles: bx("b-miles").value === "" ? null : +bx("b-miles").value, towns: form.towns,
    together: rows.length > 1 && bx("b-together").checked, cap: bx("b-cap").value === "" ? null : +bx("b-cap").value}, D);
}
function handPicks(){
  var mine = {};
  Object.keys(st.picks).forEach(function(id){
    var keep = st.picks[id].filter(function(iso){ return !(st.b && st.b.added[id] && st.b.added[id].indexOf(iso) >= 0); });
    if (keep.length) mine[id] = keep;
  });
  return mine;
}
function showResult(r){
  out.textContent = "";
  if (!r) return;
  var req = r.req, res = r.res, K = req.kids.length;
  var head = "Filled " + res.filled + " of " + res.slots + " weeks" + (K > 1 ? " across " + K + " children" : "") + " \u00b7 " +
    (res.cost ? "about " + money(res.cost) : "no prices posted") +
    (res.unpriced && res.cost ? ", plus " + res.unpriced + " week" + (res.unpriced > 1 ? "s" : "") + " with no price posted" : "") +
    (req.together && K > 1 ? " \u00b7 together " + res.together + " of " + req.weeks.length + " weeks" : "");
  out.appendChild(el("p", "b-head", head));
  if (!res.exact) out.appendChild(el("p", "small", "This is the best plan found in the time allowed; another mix may cost a little less."));
  if (r.alt && r.alt.filled === res.filled && r.alt.cost < res.cost) {
    var tp = el("p", "small", "Keeping them together costs about " + money(res.cost - r.alt.cost) + " more than the cheapest plan. ");
    var tb = el("button", "b-try", "Build it without keeping them together");
    tb.type = "button";
    tb.addEventListener("click", function(){ form = withChange(form, {together: false}); rows = form.kids.slice(); drawForm(); run(); });
    tp.appendChild(tb);
    out.appendChild(tp);
  }
  var whyAt = {};
  (r.ex || []).forEach(function(x){ whyAt[x.k + "|" + x.w] = x; });
  req.kids.forEach(function(age, k){
    if (K > 1) out.appendChild(el("h3", "b-child", "Child " + (k + 1) + ", age " + age));
    var ul = el("ul", "b-plan");
    req.weeks.forEach(function(w){
      var cell = res.plan[k][w], li = el("li", cell ? "" : "open");
      li.appendChild(el("span", "b-wk", D.weeks[w].label));
      var body = el("span", "b-what");
      if (cell) {
        var c = byId[cell.id], p = cell.hand ? c.price : weekPrice(c, cell.day);
        body.appendChild(el("strong", null, c.name));
        body.appendChild(document.createTextNode(" \u00b7 " + (p == null ? "no price posted" : money(p) + " a week")));
        if (cell.hand) body.appendChild(el("span", "tag", "your pick"));
        if (cell.day === "half") body.appendChild(el("span", "tag", "half day"));
        if (c.basis === "last") body.appendChild(el("span", "tag last", "last summer's weeks"));
      } else {
        body.appendChild(el("strong", null, "Open. "));
        var x = whyAt[k + "|" + w];
        if (!r.ex) body.appendChild(document.createTextNode("Working out why\u2026"));
        if (x) {
          body.appendChild(document.createTextNode(x.why.join(" ")));
          x.tries.slice(0, 3).forEach(function(t){
            var b = el("button", "b-try", t.label);
            b.type = "button";
            b.addEventListener("click", function(){ form = withChange(form, t.ch); rows = form.kids.slice(); drawForm(); run(); });
            body.appendChild(b);
          });
        }
      }
      li.appendChild(body);
      ul.appendChild(li);
    });
    out.appendChild(ul);
  });
  res.floating.forEach(function(f){
    out.appendChild(el("p", "small", "Your pick of " + byId[f.id].name + " the week of " + D.weeks[weekIndex(D, f.iso)].label +
      " takes none of the ages you entered, or every child already has a camp that week. It stays on your plan and counts in the total."));
  });
  var used = {};
  res.plan.forEach(function(row){ row.forEach(function(cell){ if (cell) used[cell.id] = true; }); });
  var today = isoToday(new Date());
  var dates = Object.keys(used).map(function(id){ return byId[id]; }).filter(function(c){ return c.keyDate && c.keyDate >= today; })
    .sort(function(a, b){ return a.keyDate < b.keyDate ? -1 : a.keyDate > b.keyDate ? 1 : 0; });
  if (dates.length) out.appendChild(el("p", "next", "Sign up dates, in order: " + dates.map(function(c){
    return fmtDate(c.keyDate) + ", " + c.name + " " + c.keyLabel; }).join("; ") + "."));
  out.appendChild(el("p", "small", "Your weeks are ticked on the camps below. Weeks still on last summer's schedule are dashed; confirm dates and prices with each camp before you pay."));
}
function run(){
  var req = readForm();
  if (!req) return;
  form = req; st.form = req;
  var hand = handPicks(), res = buildSummer(D, req, hand);
  var alt = req.together && req.kids.length > 1 ? buildSummer(D, withChange(req, {together: false}), hand) : null;
  st.picks = res.picks;
  st.b = {kids: req.kids.slice(), built: res.built, added: res.added};
  save(); draw();
  showResult({req: req, res: res, ex: null, alt: alt});
  track("summer_build", {});
  setTimeout(function(){ showResult({req: req, res: res, ex: explain(D, req, hand, res, 60), alt: alt}); }, 30);
}
bx("b-go").addEventListener("click", run);
bx("b-undo").addEventListener("click", function(){
  if (!st.b) { msg.textContent = "There is no build to remove."; return; }
  st.picks = handPicks(); delete st.b; msg.textContent = "";
  save(); draw(); showResult(null);
});
drawForm();
if (st.b) {
  box.open = true;
  out.appendChild(el("p", "small", "Your last build is ticked on the camps below. Change anything and tap Fill my weeks to build again."));
}
draw();
})();
</script>"""


def _builder(data, grid, camps, area_name):
    """The Build my summer form. The script fills the children's rows."""
    e = html.escape
    dated = [c for c in camps if basis(c, data) != 'none']
    usable = [c for c in dated if c.get('age_min') is not None or c.get('age_max') is not None]
    undated = len(camps) - len(dated)
    no_ages = len(dated) - len(usable)
    near = {}
    for c in usable:
        near[c['town']] = min(near.get(c['town'], 99), c['miles'])
    towns = ''.join(f'<label><input type="checkbox" value="{e(t)}"> {e(t)}</label>'
                    for t in sorted(near, key=lambda t: (near[t], t)))
    weeks = ''.join(f'<button type="button" aria-pressed="true" aria-label="Week of {_short(d)}">{_short(d)}</button>'
                    for d in grid)
    miles = ''.join(f'<option value="{m}">Up to {m} miles</option>' for m in BUILD_MILES)
    caps = ''.join(f'<option value="{n}">{n} week{"s" if n > 1 else ""}</option>' for n in (1, 2, 3, 4, 6))
    left_out = []
    if undated:
        left_out.append(f'the {undated} camp{"s" if undated != 1 else ""} below the grid (no dates posted)')
    if no_ages:
        left_out.append(f'the {no_ages} on the grid with no ages posted')
    left_out_text = (' It leaves out ' + ' and '.join(left_out) + '.') if left_out else ''
    return f"""<details class="builder noprint" id="builder">
<summary>Build my summer <span>fill the grid in one tap</span></summary>
<div class="b-body">
<p class="small">Tell us who needs camp and when, and the builder fills the weeks on the grid below with camps that take each child, keeping to your budget and drive. Weeks you have already picked stay put, and the build works around them.</p>
<div id="b-kids"></div>
<button type="button" id="b-add" class="b-link">Add a child</button>
<fieldset class="b-set"><legend>Weeks that need camp</legend><div class="b-weeks" id="b-weeks">{weeks}</div></fieldset>
<div class="b-grid">
  <div><label for="b-day">Day</label><select id="b-day"><option value="full">Full day</option><option value="half">Half day</option><option value="either">Full or half day</option></select></div>
  <div><label for="b-budget">Season budget, all children</label><input id="b-budget" type="number" inputmode="numeric" min="0" step="50" placeholder="No limit"></div>
  <div><label for="b-miles">How far you will drive</label><select id="b-miles"><option value="">Any distance</option>{miles}</select></div>
  <div><label for="b-cap">Most weeks at one camp</label><select id="b-cap"><option value="">No limit</option>{caps}</select></div>
</div>
<details class="b-towns"><summary id="b-towns-sum">Only some towns</summary><div id="b-towns">{towns}</div></details>
<label class="b-check" id="b-tog" hidden><input type="checkbox" id="b-together"> Keep siblings at the same camp where we can</label>
<div class="b-actions"><button type="button" id="b-go" class="b-primary">Fill my weeks</button><button type="button" id="b-undo">Remove the build</button></div>
<p class="b-msg" id="b-msg" role="alert"></p>
<p class="small">The builder uses the {len(usable)} camps on the grid that post their weeks and ages.{left_out_text} It prefers camps with a posted price, then the lower price. Distances are straight line miles from the middle of {e(area_name)}, as listed on each camp.</p>
</div>
<div id="b-out" class="b-out" aria-live="polite"></div>
</details>"""


def _page(data, area_config):
    e = html.escape
    area_name = area_config['name']
    base_url = area_config['meta']['canonical_url'].rstrip('/')
    canonical = f"{base_url}/{INDEX_DIR}/"
    season = data['season']
    grid = grid_weeks(data)
    camps = sorted(data['camps'], key=lambda c: (not c.get('featured'), c['miles'], c['name']))
    live = bool(data.get('live'))
    robots = 'index, follow' if live else 'noindex, follow'
    title = f"Summer Camps Near {area_name} {season}: Week by Week Planner"
    description = (f"Plan summer {season} week by week: {len(camps)} day camps near {area_name}, PA "
                   f"with ages, hours, prices and sign up dates, each checked by hand.")
    towns = sorted({c['town'] for c in camps})
    strip = ''.join(f'<button type="button" aria-pressed="false"><b>{d.day}</b>{d.strftime("%b")}</button>'
                    for d in grid)
    ages = ''.join(f'<option value="{a}">{a}</option>' for a in range(3, 16))
    town_opts = ''.join(f'<option value="{e(t)}">{e(t)}</option>' for t in towns)
    cards = '\n'.join(_card(c, data, grid) for c in camps if basis(c, data) != 'none')
    undated = [c for c in camps if basis(c, data) == 'none']
    nodates = ''
    if undated:
        nodates = (f'<section id="nodates" class="nodates" aria-labelledby="nodates-h">\n'
                   f'<h2 class="section" id="nodates-h">Also near {e(area_name)}: no {season} dates posted yet</h2>\n'
                   f'<p class="small">These camps don\'t post their weeks online, or haven\'t yet. Call them or check '
                   f'their pages; we add their weeks to the planner when they post.</p>\n'
                   + '\n'.join(_card(c, data, grid) for c in undated) + '\n</section>')
    builder = _builder(data, grid, camps, area_name)
    client = json.dumps(client_data(data), ensure_ascii=False).replace('</', '<\\/')
    script = _SCRIPT.replace('__LOGIC__', LOGIC_JS).replace('__DATA__', client)
    last_day = grid[-1] + timedelta(days=4)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
{GA_SNIPPET}
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{e(title)} | LocalSpot</title>
<meta name="description" content="{e(description)}">
<meta name="robots" content="{robots}">
<link rel="canonical" href="{canonical}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="LocalSpot">
<meta property="og:url" content="{canonical}">
<meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(description)}">
<meta property="og:image" content="{e(area_config['meta'].get('og_image', ''))}">
<meta name="twitter:card" content="summary_large_image">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Archivo:wght@500;600;700&family=Newsreader:opsz,wght@6..72,400;6..72,600&display=swap">
<link rel="icon" type="image/png" sizes="192x192" href="../icon-192.png">
<link rel="apple-touch-icon" href="../icon-180.png">
<link rel="stylesheet" href="../localspot.css">
<style>{_STYLE}</style>
</head>
<body>
<p class="crumb"><a href="{base_url}/">LocalSpot {e(area_name)}</a> &rsaquo; Summer camps</p>
<h1>Summer camps near {e(area_name)}, {season}</h1>
<p class="lede">Day camps near {e(area_name)} laid out week by week, {_short(grid[0])} to {_short(last_day)}. Tap the weeks you want on any camp; the strip below shows which weeks are covered, the season estimate and the next sign up date.</p>
<p class="small">Your picks, and anything you enter in the builder, are saved in this browser and are not sent to us. We do count clicks through to each camp's own page, so we can tell camps how many families found them, and how often the builder is used.</p>
<p class="small">Most camps post {season} dates between December and February. Until a camp does, its weeks show last summer's schedule with a dashed outline. Every camp lists the page we read and the day we checked it; confirm with the camp before you pay.</p>
{builder}

<section class="plan" aria-label="Your summer">
  <p class="printonly"><strong>Summer {season} plan</strong> &middot; from {e(canonical)}</p>
  <div class="strip" id="strip">{strip}</div>
  <p class="line" aria-live="polite"><strong id="s-cov"></strong> <span id="s-line"></span></p>
</section>
<div class="detail">
  <p id="s-total"></p>
  <p id="s-gap"></p>
  <p id="s-dbl" class="warn"></p>
  <p id="s-short" class="warn"></p>
  <p id="s-next" class="next"></p>
</div>

<div class="filters noprint">
  <div><label for="f-age">Child's age</label><select id="f-age"><option value="">Any age</option>{ages}</select></div>
  <div><label for="f-town">Town</label><select id="f-town"><option value="">All towns</option>{town_opts}</select></div>
  <div><label for="f-day">Day</label><select id="f-day"><option value="">Full or half</option><option value="full">Full day</option><option value="half">Half day</option></select></div>
  <div><label for="f-max">Price a week</label><select id="f-max"><option value="">Any price</option><option value="200">Up to $200</option><option value="300">Up to $300</option><option value="400">Up to $400</option><option value="500">Up to $500</option></select></div>
</div>
<div class="bar noprint">
  <span id="shown"></span>
  <span id="weeknote" hidden>&middot; running the week of <strong id="weeklabel"></strong> <button type="button" id="clearweek">Show all weeks</button></span>
  <button type="button" id="print">Print my plan</button>
  <button type="button" id="clearall">Clear picks</button>
</div>
<div class="key noprint"><span><i></i>{season} week</span><span><i class="d"></i>last summer's week</span><span><i class="p"></i>picked</span></div>

{cards}
<p class="empty" id="empty" hidden>No camp matches those filters. Try another age, town or price.</p>
{nodates}

<footer>LocalSpot &middot; camp details checked {_long(data['updated'])} &middot; <a href="{base_url}/">Everything happening in {e(area_name)} &rarr;</a></footer>
{script}
</body>
</html>
"""


def generate_camp_pages(camps_file, output_dir, area_config):
    """Write /camps/ when the area has a camps file. Returns True only when
    the data says live, so the sitemap lists the page only then."""
    out = os.path.join(output_dir, INDEX_DIR)
    if os.path.isdir(out):
        shutil.rmtree(out)
    data = load_camps(camps_file)
    if not data or not data.get('camps'):
        return False
    problems = validate(data)
    if problems:
        raise ValueError('camps.json: ' + '; '.join(problems))
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, 'index.html'), 'w', encoding='utf-8') as f:
        f.write(_page(data, area_config))
    live = bool(data.get('live'))
    print(f">> Camp planner: {len(data['camps'])} camps, {'live' if live else 'noindex (not live)'} -> {out}")
    return live
