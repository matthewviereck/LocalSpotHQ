"""Per-event SEO pages + area sitemap.

Each dated event gets /events/<slug>/index.html with Event JSON-LD - the
long-tail search surface one aggregate page can't rank for. Slugs come from
pipeline/slugs.py (assigned into the formatted events file before this runs,
pinned by a committed registry so a re-titled event keeps its URL); recurring
events that share a slug (52 Farmers Markets) collapse to ONE page for their
next occurrence rather than a pile of near-duplicate thin pages.
"""

import html
import json
import os
import re
import shutil
from datetime import datetime, date

from pipeline.feeds import _event_date, _event_end, start_iso
from pipeline.analytics import GA_SNIPPET
from pipeline.geo import in_area, in_state, locality, state_code, whats_on
from pipeline.slugs import venue_key


def _slug(title):
    # Fallback only - the pipeline assigns ev['slug'] via pipeline/slugs.py
    return re.sub(r'^-|-$', '', re.sub(r'[^a-z0-9]+', '-', title.lower()))


def _short_range(start, end):
    """"Oct 3–4", "Oct 2–Nov 15" - a multi-day run in title-sized form."""
    tail = str(end.day) if start.month == end.month else f"{end.strftime('%b')} {end.day}"
    return f"{start.strftime('%b')} {start.day}–{tail}"


# Google renders roughly 60 characters of <title> before truncating. Every one
# of these pages used to blow through that: the old pattern spent ~26 chars on
# "Saturday, October 24, 2026" and another ~25 on "| LocalSpot Phoenixville"
# before the event name started, so 100% of pages truncated mid-name and the
# brand suffix - which no one is searching for - was never even visible.
TITLE_BUDGET = 60
DESC_BUDGET = 158

# Long event names usually carry a subtitle after one of these; the head is the
# part people actually search for.
_TITLE_SEPS = (' – ', ' — ', ' -- ', ': ', ' - ', ' | ', ' w/ ', ' feat. ', ' featuring ')


# Words a trimmed title must not end on - "... Victoria Aveyard, Author of"
# reads like a bug, "... Victoria Aveyard" reads like a title.
_DANGLING = {'and', 'or', 'of', 'with', 'the', 'a', 'an', 'at', 'by', 'for',
             'in', 'on', 'to', 'from', 'presents', 'present', 'feat', 'feat.',
             'ft', 'ft.', 'featuring', 'plus', 'vs', 'vs.'}


def _tidy_end(text):
    """Strip trailing punctuation and connector words left by a cut."""
    prev = None
    while text and text != prev:
        prev = text
        text = text.rstrip(' ,;:&+-–—|/')
        last = text.rsplit(' ', 1)[-1] if ' ' in text else ''
        if last and last.lower() in _DANGLING:
            text = text[: -len(last)].rstrip()
    return text


def _short_title(name, budget):
    """Trim an event name to fit `budget`, preferring a natural break."""
    name = ' '.join(name.split())
    if len(name) <= budget:
        return name
    for sep in _TITLE_SEPS:
        head = _tidy_end(name.split(sep)[0].strip())
        if head and len(head) <= budget:
            return head
    cut = _tidy_end(name[:budget].rsplit(' ', 1)[0])
    # A cut that lands just past a comma leaves a fragment ("Victoria Aveyard,
    # Author"); backing up to the comma reads like a name again, as long as it
    # does not cost most of the title.
    if ',' in cut:
        head = _tidy_end(cut.rsplit(',', 1)[0])
        if len(head) >= budget * 0.6:
            return head
    return cut or name[:budget].strip()


def _search_name(title, expansions):
    """The event name as people search for it, for the <title> only.

    Listings say "WCU Homecoming 2026"; searchers type "west chester university
    homecoming 2026", and that query drew ~345 impressions for 0 clicks
    (2026-09-27 reading). Area configs map abbreviations to what people type
    (meta.title_expansions).
    """
    name = ' '.join(title.split())
    for short, full in (expansions or {}).items():
        name = re.sub(rf'\b{re.escape(short)}\b', full, name)
    return name


def _price_note(price):
    """'Free' / '$12' / '' from the messy free-text price field."""
    p = (price or '').strip()
    if not p:
        return ''
    if p.lower().startswith('free'):
        return 'Free'
    m = re.search(r'\$\s?\d+(?:\.\d{2})?', p)
    return m.group(0).replace(' ', '') if m else ''


def _offer(price, url):
    """Schema.org Offer, so the price can surface in the rich result."""
    p = (price or '').strip()
    if p.lower().startswith('free'):
        amount = '0'
    else:
        m = re.search(r'\$\s?(\d+(?:\.\d{2})?)', p)
        if not m:
            return None
        amount = m.group(1)
    return {
        "@type": "Offer",
        "price": amount,
        "priceCurrency": "USD",
        "availability": "https://schema.org/InStock",
        "url": url,
    }


RELATED_COUNT = 5


def _pick_related(slug, ev, d, catalog, n=RELATED_COUNT):
    """Other upcoming pages worth linking from this one: same venue first,
    then same town, then whatever is nearest in date across the area.

    Search Console's internal-links report read "89 links, all to the
    homepage" (2026-09-03): event pages linked the area hub and nothing
    else, so Google had no crawl path between events and 52 pages sat in
    "Discovered". `catalog` is [(slug, ev, date)] - one entry per page.
    """
    vk = venue_key(ev.get('loc'))
    town = (ev.get('town') or '').strip().lower()
    ranked = []
    for oslug, oev, od in catalog:
        if oslug == slug:
            continue
        same_venue = bool(vk) and venue_key(oev.get('loc')) == vk
        same_town = bool(town) and (oev.get('town') or '').strip().lower() == town
        tier = 0 if same_venue else 1 if same_town else 2
        ranked.append((tier, abs((od - d).days), od, oslug, oev, same_venue))
    ranked.sort(key=lambda r: r[:4])
    return [(oslug, oev, od, same_venue) for _, _, od, oslug, oev, same_venue in ranked[:n]]


SIGNUP_HTML = """<div class="card card-pad signup-card">
<p class="eyebrow">The Thursday email</p>
<p class="meta" style="margin:6px 0 10px;">What's on __AREA__ this week, every Thursday morning. One click to leave.</p>
<form class="signup" id="signup-form"><input type="email" id="signup-email" placeholder="you@example.com" required autocomplete="email" aria-label="Email address"><button type="submit" class="btn btn-primary">Sign up</button></form>
<p class="meta" id="signup-done" hidden>You're on the list. First email arrives Thursday.</p>
</div>
<script>
(function(){var f=document.getElementById("signup-form");if(!f)return;f.addEventListener("submit",function(ev){ev.preventDefault();var i=document.getElementById("signup-email"),b=f.querySelector("button"),d=document.getElementById("signup-done");var email=(i.value||"").trim();if(!email)return;b.disabled=true;fetch("/subscribe.php",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({email:email,source:"__SOURCE__"})}).then(function(r){return r.json()}).then(function(o){if(!o.success)throw new Error(o.error||"failed");f.hidden=true;f.style.display="none";d.hidden=false;}).catch(function(){b.disabled=false;d.textContent="Couldn't sign you up just now. Try again in a minute.";d.hidden=false;});});})();
</script>"""


def signup_card(area_config, source_kind):
    """The same signup card for the other pages readers land on (the weekend
    page, guides). `source_kind` is stored with the address as
    "<kind>:<area-slug>"; the Thursday sender routes on the area slug inside
    it, so a new kind needs no change there. An area with `facebook_page` in
    its config also gets a follow link under the form."""
    area_name = area_config.get('name', '')
    area_slug = area_config.get('slug') or area_config.get('id', '')
    card = (SIGNUP_HTML.replace('__AREA__', html.escape(whats_on(area_config)))
                       .replace('__SOURCE__', f"{source_kind}:{area_slug}"))
    fb = area_config.get('facebook_page')
    if fb:
        follow = (f'<p class="meta signup-follow">Or follow <a href="{html.escape(fb)}" '
                  f'rel="noopener">LocalSpot {html.escape(area_name)} on Facebook</a> '
                  f'for the weekend picks every Thursday.</p>\n</div>\n<script>')
        card = card.replace('</div>\n<script>', follow, 1)
    return card


def _signup_block(area_config):
    """The email signup card that closes every event page. These are the pages
    organic search lands on, so this is where the list actually grows; the
    source tag routes the subscriber to this area's Thursday email."""
    area_name = area_config.get('name', '')
    area_slug = area_config.get('slug') or area_config.get('id', '')
    return (SIGNUP_HTML.replace('__AREA__', html.escape(whats_on(area_config)))
                       .replace('__SOURCE__', f"event-page:{area_slug}"))


def _event_page(ev, d, area_config, related=()):
    area_name = area_config['name']
    base_url = area_config['meta']['canonical_url'].rstrip('/')
    og_image = area_config['meta'].get('og_image', '')
    slug = ev.get('slug') or _slug(ev['title'])
    canonical = f"{base_url}/events/{slug}/"

    title = ev['title']
    loc = ev.get('loc', area_name)
    typ = ev.get('type', 'Event')
    date_label = d.strftime('%A, %B %d, %Y').replace(' 0', ' ')
    end = _event_end(ev)
    run = end is not None and end > d
    img = ev.get('img', '')
    real_img = img and 'placehold.co' not in img

    town = (ev.get('town') or '').strip()
    when = (ev.get('time') or '').strip()
    price_note = _price_note(ev.get('price'))

    # "Sat Aug 29" - %-d is not portable to Windows, so build the day by hand.
    short_date = f"{d.strftime('%a %b')} {d.day}"
    if run:
        # A run is searched as a run: "Oct 2–Nov 15", not its opening night.
        short_date = _short_range(d, end)
        date_label = (f"{d.strftime('%B')} {d.day} – {end.strftime('%B')} {end.day}, {end.year}"
                      if d.year == end.year else
                      f"{d.strftime('%B')} {d.day}, {d.year} – {end.strftime('%B')} {end.day}, {end.year}")

    # The town is the highest-value token in a local search, but repeating it
    # when it is already in the name ("Phoenixville Punk Rock Flea Market")
    # just burns budget.
    def _tail(name):
        show_town = bool(town) and town.lower() not in name.lower()
        return f" — {town}, {short_date}" if show_town else f" — {short_date}"

    page_title = _short_title(title, max(24, TITLE_BUDGET - len(_tail(title)))) + _tail(title)
    # The searched-for name ("West Chester University", not "WCU"), but only
    # when it fits whole: trimmed, the town check above can be fooled by a
    # town that sat in the part the trim dropped, and a cut name costs more
    # than an abbreviation.
    name = _search_name(title, area_config.get('meta', {}).get('title_expansions'))
    if name != ' '.join(title.split()) and len(name + _tail(name)) <= TITLE_BUDGET:
        page_title = name + _tail(name)

    # Lead the snippet with what a searcher actually wants to know - when,
    # where, how much - instead of the old boilerplate that read identically
    # on all 176 pages.
    long_date = (f"{d.strftime('%B')} {d.day} – {end.strftime('%B')} {end.day}" if run
                 else f"{d.strftime('%A, %B')} {d.day}")
    facts = [f"{long_date} at {when}" if when else long_date]
    facts.append(loc if (not town or town.lower() in loc.lower()) else f"{loc}, {town}")
    if price_note:
        facts.append('Free admission' if price_note == 'Free' else price_note)
    where = town or area_name
    context = (f"{typ} in {in_state(where, area_config)}." if typ and typ != 'Event'
               else f"Things to do in {in_state(where, area_config)}.")
    description = f"{' · '.join(facts)}. {context} Full details and tickets."
    if len(description) > DESC_BUDGET:
        description = f"{' · '.join(facts)}. {context}"[:DESC_BUDGET].rstrip(' ·,-')

    json_ld = {
        "@context": "https://schema.org",
        "@type": "Event",
        "name": title,
        "startDate": start_iso(ev),
        **({"endDate": end.isoformat()} if run else {}),
        "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode",
        "eventStatus": "https://schema.org/EventScheduled",
        "location": {
            "@type": "Place",
            "name": loc,
            "address": {"@type": "PostalAddress", "addressLocality": locality(ev, area_config),
                        "addressRegion": state_code(area_config), "addressCountry": "US"}
        },
        "url": ev.get('link') or canonical
    }
    if real_img:
        json_ld["image"] = [img]
    # `organizer: LocalSpot HQ` used to sit here and was simply false - we
    # aggregate these events, we don't run them. Dropped rather than guessed
    # at; `offers` is the recommended field that actually earns something,
    # since the price can render in the event rich result.
    offer = _offer(ev.get('price'), ev.get('link') or canonical)
    if offer:
        json_ld["offers"] = offer

    out_link = (f'<p><a class="cta" href="{html.escape(ev["link"])}" rel="nofollow">'
                f'Tickets &amp; details &rarr;</a></p>') if ev.get('link') else ''
    img_html = (f'<img src="{html.escape(img)}" alt="{html.escape(title)}" '
                f'referrerpolicy="no-referrer" loading="lazy">') if real_img else ''

    # Crawl paths: a breadcrumb up to the area hub, and a handful of other
    # event pages (same venue, then same town) so the hub is not the only
    # thing Google can reach from here.
    breadcrumb_ld = {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": f"LocalSpot {area_name}", "item": f"{base_url}/"},
            {"@type": "ListItem", "position": 2, "name": f"{area_name} events", "item": f"{base_url}/#events"},
            {"@type": "ListItem", "position": 3, "name": title, "item": canonical},
        ],
    }
    related_html = ''
    if related:
        items = []
        for rslug, rev, rd, same_venue in related:
            rend = _event_end(rev)
            rdate = _short_range(rd, rend) if rend and rend > rd else f"{rd.strftime('%a %b')} {rd.day}"
            rwhere = '' if same_venue else f" &middot; {html.escape(rev.get('loc') or rev.get('town') or '')}"
            items.append(f'<li><a href="{base_url}/events/{rslug}/">{html.escape(rev["title"])}</a>'
                         f'<span>{rdate}{rwhere}</span></li>')
        heading = f"More at {html.escape(loc)}" if related[0][3] else f"More in {html.escape(where)}"
        related_html = f'<h2 class="more">{heading}</h2>\n<ul class="related">\n' + '\n'.join(items) + '\n</ul>'

    return slug, f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
{GA_SNIPPET}
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{html.escape(page_title)}</title>
<meta name="description" content="{html.escape(description)}">
<meta name="robots" content="index, follow">
<link rel="canonical" href="{canonical}">
<meta property="og:type" content="website">
<meta property="og:url" content="{canonical}">
<meta property="og:title" content="{html.escape(page_title)}">
<meta property="og:description" content="{html.escape(description)}">
<meta property="og:image" content="{html.escape(img if real_img else og_image)}">
<meta name="twitter:card" content="summary_large_image">
<script type="application/ld+json">{json.dumps(json_ld, ensure_ascii=False)}</script>
<script type="application/ld+json">{json.dumps(breadcrumb_ld, ensure_ascii=False)}</script>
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
img{{border-radius:var(--radius);margin-top:14px}}
a{{color:var(--cool)}}
.cta{{display:inline-block;margin-top:16px;background:var(--ink);color:var(--paper);
padding:10px 18px;border-radius:var(--radius);font-weight:600;font-family:var(--display);
text-decoration:none}}
h2.more{{margin-top:32px;font-size:17px}}
.related{{list-style:none;padding:0;margin:8px 0 0}}
.related li{{padding:8px 0;border-top:1px solid var(--rule)}}
.related li span{{display:block;color:var(--ink-faint);font-size:13px}}
.hubs{{margin-top:20px;font-size:14px}}
footer{{margin-top:32px;padding-top:16px;border-top:1px solid var(--rule);
color:var(--ink-faint);font-size:13px}}
</style>
</head>
<body>
<p class="crumb"><a href="{base_url}/">LocalSpot {html.escape(area_name)}</a> &rsaquo; <a href="{base_url}/#events">Events</a></p>
<h1>{html.escape(title)}</h1>
<p class="sub">{date_label}{' &middot; ' + html.escape(when) if when else ''} &middot; {html.escape(loc)}{' &middot; ' + html.escape(typ) if typ and typ != 'Event' else ''}</p>
{img_html}
{out_link}
<p><a href="{base_url}/#event={slug}">See this event in the {html.escape(area_name)} app &rarr;</a></p>
{related_html}
<p class="hubs"><a href="{base_url}/">All {html.escape(area_name)} events</a> &middot; <a href="{base_url}/this-weekend/">This weekend {html.escape(in_area(area_config))}</a> &middot; <a href="{base_url}/promote/?event={slug}">Promote this event</a></p>
{_signup_block(area_config)}
<footer>LocalSpot &middot; updated {date.today().isoformat()}</footer>
</body>
</html>
"""


def generate_event_pages(events_file, output_dir, area_config):
    with open(events_file, 'r', encoding='utf-8') as f:
        events = json.load(f)

    events_dir = os.path.join(output_dir, 'events')
    # Regenerate from scratch so pages for past/removed events don't linger
    # (the deploy rsync uses --delete, so they disappear from the server too).
    # pipeline/slugs.emit_retired runs afterwards and gives every URL that
    # disappears a redirect, a stub or a 410 - never a bare 404.
    if os.path.isdir(events_dir):
        shutil.rmtree(events_dir)

    # One page per slug: recurring and multi-day slugs collapse to their next
    # occurrence. Collect the catalog first so every page can link others.
    seen = set()
    catalog = []
    for ev in events:
        d = _event_date(ev)
        slug = ev.get('slug') or _slug(ev['title'])
        if not d or not slug or slug in seen:
            continue
        seen.add(slug)
        catalog.append((slug, ev, d))

    pages = []
    for slug, ev, d in catalog:
        related = _pick_related(slug, ev, d, catalog)
        slug, page = _event_page(ev, d, area_config, related=related)
        page_dir = os.path.join(events_dir, slug)
        os.makedirs(page_dir, exist_ok=True)
        with open(os.path.join(page_dir, 'index.html'), 'w', encoding='utf-8') as f:
            f.write(page)
        pages.append(slug)

    print(f">> Event pages: {len(pages)} -> {events_dir}")
    return pages


def generate_area_sitemap(output_dir, area_config, event_slugs, guide_slugs=(), plan_slugs=(), case_slugs=(),
                          camps_live=False, snow_day_live=False, weather_live=False, kids_live=False):
    base_url = area_config['meta']['canonical_url'].rstrip('/')
    today = date.today().isoformat()

    def url(loc, freq, priority):
        return (f"  <url>\n    <loc>{loc}</loc>\n    <lastmod>{today}</lastmod>\n"
                f"    <changefreq>{freq}</changefreq>\n    <priority>{priority}</priority>\n  </url>")

    entries = [
        url(f"{base_url}/", 'daily', '1.0'),
        url(f"{base_url}/this-weekend/", 'daily', '0.9'),
    ]
    entries.extend(url(f"{base_url}/guides/{slug}/", 'monthly', '0.8') for slug in guide_slugs)
    entries.extend(url(f"{base_url}/plans/{slug}/", 'monthly', '0.7') for slug in plan_slugs)
    if case_slugs:  # the index is a teaser (noindex) until the first case is live
        entries.append(url(f"{base_url}/weekend-case/", 'weekly', '0.7'))
        entries.extend(url(f"{base_url}/weekend-case/{slug}/", 'monthly', '0.5') for slug in case_slugs)
    if camps_live:  # the camp planner is noindex until its data file says live
        entries.append(url(f"{base_url}/camps/", 'weekly', '0.8'))
    if snow_day_live:  # only once the area config turns the page on
        entries.append(url(f"{base_url}/snow-day/", 'daily', '0.8'))
    if weather_live:
        entries.append(url(f"{base_url}/weather/", 'daily', '0.7'))
    if kids_live:
        entries.append(url(f"{base_url}/kids/", 'daily', '0.8'))
    entries.extend(url(f"{base_url}/events/{slug}/", 'weekly', '0.6') for slug in event_slugs)

    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n'
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
           + '\n'.join(entries) + '\n</urlset>\n')

    out_file = os.path.join(output_dir, 'sitemap.xml')
    with open(out_file, 'w', encoding='utf-8') as f:
        f.write(xml)
    print(f">> Area sitemap: {len(entries)} URLs -> {out_file}")
    return out_file
