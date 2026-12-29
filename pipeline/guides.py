"""Local Guides: evergreen long-form pages (/guides/<slug>/) rendered from
data/<area>/guides.json. These are curation pieces - festival guides, ranked
lists - not news; they change rarely and rank for long-tail searches."""

import html
import json
import os
import shutil
from datetime import date
from pipeline.analytics import GA_SNIPPET
from pipeline.geo import in_state
from pipeline.event_pages import signup_card


def load_guides(guides_file):
    if not guides_file or not os.path.exists(guides_file):
        return []
    with open(guides_file, 'r', encoding='utf-8') as f:
        return json.load(f)


# --- Seasons, groups and related guides -------------------------------------
# A guide may carry two optional fields in guides.json:
#   "season":     "holidays" | "winter" | "spring" | "summer" | "fall"
#                 (or a list of them) for guides that matter part of the year;
#   "event_date": "YYYY-MM-DD", the last day of a dated event (a festival, a
#                 night), after which the guide is filed under "already
#                 happened".
# A guide with neither is year round, except a "Seasonal Guide" with neither,
# which counts as current for CURRENT_FALLBACK_DAYS after it was published,
# so a new article filed without the fields still lands in "Right now".
# "related": [slugs] optionally fixes a guide's related links; otherwise they
# are picked automatically. The index and related links are rebuilt on every
# daily build, so guides move between groups on their own.

SEASON_SPANS = {
    'holidays': ((11, 15), (1, 1)),
    'winter': ((12, 1), (2, 28)),
    'spring': ((3, 1), (5, 31)),
    'summer': ((6, 1), (8, 31)),
    'fall': ((9, 1), (11, 30)),
}
UPCOMING_DAYS = 45          # a dated event counts as "right now" this far ahead
CURRENT_FALLBACK_DAYS = 45  # an undated seasonal guide counts as current this long
RELATED_COUNT = 3

GROUPS = [
    ('now', 'Right now'),
    ('year', 'About {area}'),   # year-round pieces about the town itself
    ('later', 'Other seasons'),
    ('past', 'Already happened this year'),
]


def _parse_date(value):
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _seasons(guide):
    s = guide.get('season')
    if not s:
        return []
    return [s] if isinstance(s, str) else list(s)


def _in_season(season, today):
    span = SEASON_SPANS.get(season)
    if not span:
        return False
    (m1, d1), (m2, d2) = span
    start, end = (m1, d1), (m2, d2)
    md = (today.month, today.day)
    if start <= end:
        return start <= md <= end
    return md >= start or md <= end     # the span wraps past New Year


def guide_group(guide, today=None):
    """Which index group a guide belongs in today: now, year, later or past."""
    today = today or date.today()
    event_day = _parse_date(guide.get('event_date'))
    if event_day:
        if today > event_day:
            return 'past'
        if (event_day - today).days <= UPCOMING_DAYS:
            return 'now'
        return 'later'
    seasons = _seasons(guide)
    if seasons:
        return 'now' if any(_in_season(s, today) for s in seasons) else 'later'
    if 'seasonal' in guide.get('category', '').lower():
        published = _parse_date(guide.get('published') or guide.get('updated'))
        if published and 0 <= (today - published).days <= CURRENT_FALLBACK_DAYS:
            return 'now'
        return 'later'
    return 'year'


def _newest_first(guide):
    return str(guide.get('published') or guide.get('updated') or '')


def grouped_guides(guides, today=None, area_name=''):
    """[(key, label, [guides])] for the non-empty groups, in display order."""
    today = today or date.today()
    buckets = {key: [] for key, _ in GROUPS}
    for g in guides:
        buckets[guide_group(g, today)].append(g)
    # Dated events soonest first; everything else newest first.
    buckets['now'].sort(key=_newest_first, reverse=True)
    buckets['now'].sort(key=lambda g: str(g.get('event_date') or '9999'))  # stable
    for key in ('year', 'later'):
        buckets[key].sort(key=_newest_first, reverse=True)
    buckets['past'].sort(key=lambda g: str(g.get('event_date', '')), reverse=True)
    return [(key, label.format(area=area_name).strip(), buckets[key])
            for key, label in GROUPS if buckets[key]]


def related_guides(guide, guides, today=None, count=RELATED_COUNT):
    """Up to `count` other guides worth reading next, never one already over."""
    today = today or date.today()
    by_slug = {g['slug']: g for g in guides}
    picked = []
    for slug in guide.get('related') or []:
        other = by_slug.get(slug)
        if other and other is not guide and guide_group(other, today) != 'past':
            picked.append(other)
    own_seasons = set(_seasons(guide))
    own_group = guide_group(guide, today)

    def score(other):
        group = guide_group(other, today)
        points = 0
        if group == 'now':
            points += 3
        if own_seasons & set(_seasons(other)):
            points += 2
        if group == own_group:
            points += 1
        if other.get('category') == guide.get('category'):
            points += 1
        return points

    rest = [g for g in guides
            if g is not guide and g not in picked and guide_group(g, today) != 'past']
    rest.sort(key=lambda g: (score(g), _newest_first(g)), reverse=True)
    return (picked + rest)[:count]


def _related_html(related, area_name):
    """'More guides' block at the foot of a guide; links are relative so they
    work from /guides/<slug>/."""
    if not related:
        return ''
    items = '\n'.join(
        f'''<li><a href="../{g['slug']}/">{html.escape(g['title'])}</a>
<p class="sub">{html.escape(g.get('description', ''))}</p></li>'''
        for g in related)
    return f'''<aside class="related">
<h2>More {html.escape(area_name)} guides</h2>
<ul>
{items}
</ul>
<p class="all"><a href="../">All {html.escape(area_name)} guides &rarr;</a></p>
</aside>'''


def _guide_page(guide, area_config, related=()):
    area_name = area_config['name']
    base_url = area_config['meta']['canonical_url'].rstrip('/')
    canonical = f"{base_url}/guides/{guide['slug']}/"
    title = guide['title']
    description = guide.get('description', '')
    img = guide.get('img', area_config['meta'].get('og_image', ''))
    # A relative img ("img/guides/x.jpg") is a self-hosted file shipped by
    # postprocess.ship_images; og:image needs it absolute.
    hero_src = img
    if img and not img.startswith(('http://', 'https://')):
        hero_src = f"../../{img.lstrip('/')}"      # page lives at /guides/<slug>/
        img = f"{base_url}/{img.lstrip('/')}"
    credit = guide.get('img_credit') or {}
    credit_html = ''
    if img and credit.get('author'):
        author = html.escape(credit['author'])
        if credit.get('author_url'):
            author = f'<a href="{html.escape(credit["author_url"])}" rel="noopener">{author}</a>'
        lic = html.escape(credit.get('license', ''))
        if lic and credit.get('license_url'):
            lic = f'<a href="{html.escape(credit["license_url"])}" rel="noopener">{lic}</a>'
        src = ''
        if credit.get('source_url'):
            src = f', via <a href="{html.escape(credit["source_url"])}" rel="noopener">Wikimedia Commons</a>'
        credit_html = f'<p class="credit">Photo: {author}{", " + lic if lic else ""}{src}</p>'
    updated = guide.get('updated', date.today().isoformat())
    published = guide.get('published', updated)
    # <title> is what the SERP shows and is capped at ~60 chars; the H1 and
    # og:title keep the editorial title, which can run longer.
    seo_title = guide.get('seo_title', title)

    json_ld = [{
        "@context": "https://schema.org",
        "@type": "Article",
        "headline": title,
        "description": description,
        "datePublished": published,
        "dateModified": updated,
        "image": [img] if img else [],
        "author": {"@type": "Organization", "name": "LocalSpot", "url": "https://www.localspothq.com/"},
        "publisher": {"@type": "Organization", "name": "LocalSpot", "url": "https://www.localspothq.com/"},
        "mainEntityOfPage": canonical
    }, {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": f"LocalSpot {area_name}", "item": f"{base_url}/"},
            {"@type": "ListItem", "position": 2, "name": "Guides", "item": f"{base_url}/guides/"},
            {"@type": "ListItem", "position": 3, "name": title, "item": canonical}
        ]
    }]

    sections_html = '\n'.join(
        f"<h2>{html.escape(s['heading'])}</h2>\n{s['html']}"
        for s in guide.get('sections', []))

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
{GA_SNIPPET}
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{html.escape(seo_title)} | LocalSpot {html.escape(area_name)}</title>
<meta name="description" content="{html.escape(description)}">
<meta name="robots" content="index, follow, max-image-preview:large">
<link rel="canonical" href="{canonical}">
<meta property="og:type" content="article">
<meta property="og:site_name" content="LocalSpot">
<meta property="article:published_time" content="{published}">
<meta property="article:modified_time" content="{updated}">
<meta property="og:url" content="{canonical}">
<meta property="og:title" content="{html.escape(title)}">
<meta property="og:description" content="{html.escape(description)}">
<meta property="og:image" content="{html.escape(img)}">
<meta name="twitter:card" content="summary_large_image">
<script type="application/ld+json">{json.dumps(json_ld, ensure_ascii=False)}</script>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Archivo:wght@500;600;700&family=Newsreader:opsz,wght@6..72,400;6..72,600&display=swap">
<link rel="icon" type="image/png" sizes="192x192" href="../../icon-192.png">
<link rel="apple-touch-icon" href="../../icon-180.png">
<link rel="stylesheet" href="../../localspot.css">
<style>
body{{max-width:var(--wrap);margin:0 auto;padding:24px 16px}}
.crumb{{font-size:13px;color:var(--ink-faint)}}
.crumb a{{color:var(--ink-faint);text-decoration:none}}
.sub{{color:var(--ink-soft);margin-top:2px;font-size:15px}}
img.hero{{border-radius:var(--radius-lg);margin:16px 0}}
.credit{{font-family:var(--body);font-size:12px;color:var(--ink-faint);margin:-6px 0 1.4em}}
.credit a{{color:inherit}}
h1{{font-size:clamp(26px,5vw,36px)}}
main,article{{font-family:var(--article);font-size:18px;line-height:1.65}}
article h2{{font-family:var(--display);font-size:22px;margin:1.7em 0 .5em}}
article a{{color:var(--cool)}}
ol li,ul li{{margin-bottom:.5em}}
.tip{{font-family:var(--body);font-size:15px;background:var(--now-wash);
border-left:3px solid var(--now);border-radius:0 var(--radius) var(--radius) 0;
padding:14px 16px;margin:0 0 1.2em;color:var(--ink-soft)}}
.rank{{font-family:var(--display);font-weight:700}}
footer{{margin-top:32px;padding-top:16px;border-top:1px solid var(--rule);
color:var(--ink-faint);font-size:13px}}
.related{{font-family:var(--body);margin-top:36px;padding-top:18px;border-top:1px solid var(--rule)}}
.related h2{{font-family:var(--display);font-size:20px;margin:0 0 .6em}}
.related ul{{list-style:none;padding:0;margin:0}}
.related li{{margin:0 0 .8em}}
.related li a{{font-weight:600;color:var(--cool);text-decoration:none}}
.related .sub{{font-size:14px;margin:2px 0 0}}
.related .all{{font-size:14px}}
</style>
</head>
<body>
<p class="crumb"><a href="{base_url}/">LocalSpot {html.escape(area_name)}</a> &rsaquo; <a href="../">Guides</a></p>
<h1>{html.escape(title)}</h1>
<p class="sub">{html.escape(guide.get('category', 'Local Guide'))} &middot; updated {updated}</p>
{f'<img class="hero" src="{html.escape(hero_src)}" alt="{html.escape(title)}" referrerpolicy="no-referrer">' if img else ''}
{credit_html}
{sections_html}
{_related_html(related, area_name)}
{signup_card(area_config, 'guide')}
<footer>LocalSpot &middot; <a href="{base_url}/">Everything happening in {html.escape(area_name)} &rarr;</a></footer>
</body>
</html>
"""


def _guides_index(guides, area_config, today=None):
    """Index at /guides/ so the set has a linkable home of its own, grouped
    so this season's guides come first."""
    today = today or date.today()
    area_name = area_config['name']
    base_url = area_config['meta']['canonical_url'].rstrip('/')
    canonical = f"{base_url}/guides/"

    def card(g):
        note = ''
        if guide_group(g, today) == 'past':
            day = _parse_date(g.get('event_date'))
            if day:
                note = f' &middot; was {day.strftime("%b")} {day.day}'
        return f"""<li>
  <a href="{g['slug']}/">{html.escape(g['title'])}</a>
  <p class="sub">{html.escape(g.get('category', 'Local Guide'))}{note} &middot; {html.escape(g.get('description', ''))}</p>
</li>"""

    cards = '\n'.join(
        f"""<h2>{html.escape(label)}</h2>
<ul>
{chr(10).join(card(g) for g in items)}
</ul>""" for _key, label, items in grouped_guides(guides, today, area_name))

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
{GA_SNIPPET}
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{html.escape(area_name)} Local Guides: Festivals, Food &amp; Things to Do | LocalSpot</title>
<meta name="description" content="In-depth guides to {html.escape(in_state(area_name, area_config))}: festival how-tos, ranked restaurant lists and seasonal things to do, written locally and kept current.">
<meta name="robots" content="index, follow">
<link rel="canonical" href="{canonical}">
<meta property="og:type" content="website">
<meta property="og:url" content="{canonical}">
<meta property="og:title" content="{html.escape(area_name)} Local Guides | LocalSpot">
<meta property="og:description" content="Festival how-tos, ranked restaurant lists and seasonal things to do in {html.escape(in_state(area_name, area_config))}.">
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
.sub{{color:var(--ink-soft);margin-top:2px;font-size:15px}}
img.hero{{border-radius:var(--radius-lg);margin:16px 0}}
h1{{font-size:clamp(26px,5vw,36px)}}
main,article{{font-family:var(--article);font-size:18px;line-height:1.65}}
article h2{{font-family:var(--display);font-size:22px;margin:1.7em 0 .5em}}
article a{{color:var(--cool)}}
ol li,ul li{{margin-bottom:.5em}}
.tip{{font-family:var(--body);font-size:15px;background:var(--now-wash);
border-left:3px solid var(--now);border-radius:0 var(--radius) var(--radius) 0;
padding:14px 16px;margin:0 0 1.2em;color:var(--ink-soft)}}
.rank{{font-family:var(--display);font-weight:700}}
footer{{margin-top:32px;padding-top:16px;border-top:1px solid var(--rule);
color:var(--ink-faint);font-size:13px}}
body > h2{{font-family:var(--display);font-size:20px;margin:1.6em 0 .4em;
padding-top:12px;border-top:1px solid var(--rule)}}
</style>
</head>
<body>
<p class="crumb"><a href="{base_url}/">LocalSpot {html.escape(area_name)}</a> &rsaquo; Guides</p>
<h1>Local Guides</h1>
{cards}
{signup_card(area_config, 'guides')}
<footer>LocalSpot &middot; <a href="{base_url}/">Everything happening in {html.escape(area_name)} &rarr;</a></footer>
</body>
</html>
"""


def generate_guide_pages(guides_file, output_dir, area_config, today=None):
    guides = load_guides(guides_file)
    today = today or date.today()

    guides_dir = os.path.join(output_dir, 'guides')
    if os.path.isdir(guides_dir):
        shutil.rmtree(guides_dir)

    slugs = []
    for guide in guides:
        page_dir = os.path.join(guides_dir, guide['slug'])
        os.makedirs(page_dir, exist_ok=True)
        with open(os.path.join(page_dir, 'index.html'), 'w', encoding='utf-8') as f:
            f.write(_guide_page(guide, area_config, related_guides(guide, guides, today)))
        slugs.append(guide['slug'])

    # Only emit the index when there's something to list; the footer link is
    # likewise suppressed for areas with no guides yet.
    if slugs:
        with open(os.path.join(guides_dir, 'index.html'), 'w', encoding='utf-8') as f:
            f.write(_guides_index(guides, area_config, today))

    print(f">> Guide pages: {len(slugs)} -> {guides_dir}")
    return slugs
