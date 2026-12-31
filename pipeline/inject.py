import json
import re
import os
from datetime import datetime, timezone

from pipeline.brand import SITE_NAME, SITE_URL
from pipeline.geo import derive_tagline, in_area, locality, state_code, whats_on
from pipeline.clusters import cluster_label, cluster_line_html
from pipeline.feeds import start_iso as event_start_iso
from pipeline.livedates import DATES_JS


def _build_area_links(area_config):
    """
    Footer links to the other enabled areas.

    Each area page was previously a dead end — no link to a sibling area and
    none back to the hub. Reads the registry directly so a new area appears in
    every other area's footer without touching the template.
    """
    registry_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        'config', 'areas.json')
    try:
        with open(registry_path, 'r', encoding='utf-8') as f:
            registry = json.load(f)
    except Exception as e:
        print(f"   ! Could not read areas registry for footer links: {e}")
        return ''

    links = []
    for area in registry.get('areas', []):
        if not area.get('enabled', False) or area.get('id') == area_config.get('id'):
            continue
        links.append(
            f'<a href="/{area["slug"]}/" class="hover:text-blue-600 underline '
            f'decoration-slate-200">{area["name"]}</a>')
    links.append('<a href="/" class="hover:text-blue-600">All areas</a>')
    return '\n            '.join(links)


def _build_case_link(cases_file):
    """Footer link to the weekend case, only while one is live."""
    from pipeline.cases import live_case
    if not live_case(cases_file):
        return ''
    return '<a href="weekend-case/">The weekend case</a>'


def _build_guides_link(guides):
    """Footer entry point for guides — they were only reachable via Discover."""
    if not guides:
        return ''
    return ('<a href="guides/" class="hover:text-blue-600">'
            '<i class="fa-solid fa-book-open mr-1" aria-hidden="true"></i>'
            f'Local Guides</a>')


def _build_structured_data(area_config, events):
    """Build JSON-LD: a WebPage and a list of upcoming Events.

    Returns a string of one or more <script type="application/ld+json"> blocks,
    safe to drop directly into the HTML <head>.
    """
    meta = (area_config or {}).get('meta', {}) if area_config else {}
    area_name = (area_config or {}).get('name', '') if area_config else ''
    canonical_url = meta.get('canonical_url', '')

    web_page = {
        "@context": "https://schema.org",
        "@type": "WebPage",
        "name": meta.get('title', ''),
        "description": meta.get('description', ''),
        "url": canonical_url,
        "isPartOf": {
            "@type": "WebSite",
            "name": SITE_NAME,
            "url": SITE_URL
        },
        "about": {
            "@type": "Place",
            "name": area_name,
            "address": {
                "@type": "PostalAddress",
                "addressRegion": state_code(area_config),
                "addressCountry": "US"
            }
        }
    }

    event_items = []
    for ev in (events or []):
        if not isinstance(ev, dict):
            continue
        title = ev.get('title') or ev.get('name')
        # transform.py outputs `_sort_date` as a Unix timestamp; fall back to ISO fields
        # for forward-compatibility if the upstream schema gains one.
        start_iso = ev.get('start_iso') or ev.get('date_iso')
        if not start_iso and ev.get('_sort_date'):
            try:
                ts = float(ev['_sort_date'])
                # The sentinel value 9999999999 means "no parseable date" — skip those
                if ts < 9_000_000_000:
                    start_iso = event_start_iso(ev)
            except (TypeError, ValueError):
                pass
        if not title or not start_iso:
            continue
        item = {
            "@context": "https://schema.org",
            "@type": "Event",
            "name": title,
            "startDate": start_iso,
            "eventStatus": "https://schema.org/EventScheduled",
            "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode",
        }
        if ev.get('end_iso'):
            item["endDate"] = ev["end_iso"]
        if ev.get('img'):
            item["image"] = ev["img"]
        if ev.get('link'):
            item["url"] = ev["link"]
        location_name = ev.get('loc') or ev.get('venue')
        if location_name:
            item["location"] = {
                "@type": "Place",
                "name": location_name,
                "address": {
                    "@type": "PostalAddress",
                    "addressLocality": locality(ev, area_config) or location_name,
                    "addressRegion": state_code(area_config),
                    "addressCountry": "US"
                }
            }
        event_items.append(item)

    blocks = [f'<script type="application/ld+json">\n{json.dumps(web_page, indent=4)}\n</script>']
    if event_items:
        blocks.append(
            f'<script type="application/ld+json">\n{json.dumps(event_items, indent=4)}\n</script>'
        )
    return "\n    ".join(blocks)


def weather_place(area_config):
    """The page script that finds where to read the weather for.

    By default the page looks the area up by name. That finds Newark, New
    Jersey and Wilmington, North Carolina, so an area whose name belongs to a
    bigger place elsewhere sets "weather": {"lat": .., "lng": ..}.
    """
    spot = area_config.get('weather')
    if spot:
        return (f'Promise.resolve({{ results: [{{ latitude: {float(spot["lat"])}, '
                f'longitude: {float(spot["lng"])} }}] }})')
    return ('fetch("https://geocoding-api.open-meteo.com/v1/search?name="\n'
            '            + encodeURIComponent(AREA) + "&count=1&countryCode=US")\n'
            '            .then(r => r.json())')


def inject_all_data(events_file, dining_file, outings_file, plans_file,
                    template_file, output_file, area_config=None, news_file=None,
                    guides_file=None, town_file=None, cases_file=None):
    """
    Inject events, dining, outings, curated plans, and area news into the
    HTML template. Optionally substitutes area placeholders from area_config.
    """
    print("=" * 60)
    print("INJECTING DATA INTO HTML")
    print("=" * 60)

    # 1. Load all JSON data
    print("\n1. Loading JSON data...")
    events = _load_json(events_file, "events")
    dining = _load_json(dining_file, "dining spots")
    outings = _load_json(outings_file, "outings")
    plans = _load_json(plans_file, "curated plans")
    # News and guides are optional - areas without the files hide the sections
    news = _load_json(news_file, "news items") if news_file and os.path.exists(news_file) else []
    guides = _load_json(guides_file, "guides") if guides_file and os.path.exists(guides_file) else []
    town = _load_json_obj(town_file, "town facts") if town_file and os.path.exists(town_file) else {}
    # The app only needs plan cards; the itinerary lives on /plans/<slug>/
    from pipeline.plans import plan_slug, plan_description, plan_category
    plans = [{'slug': plan_slug(p), 'title': p.get('title', ''), 'category': plan_category(p),
              'description': plan_description(p), 'duration': p.get('duration', ''), 'budget': p.get('budget', '')}
             for p in plans]
    # The app only needs guide cards, not the full page bodies
    guides = [{k: g.get(k, '') for k in ('slug', 'title', 'category', 'description', 'img', 'updated')}
              for g in guides]

    # 2. Load HTML template
    print("\n2. Loading HTML template...")
    with open(template_file, 'r', encoding='utf-8') as f:
        html = f.read()
    print(f"   Loaded template ({len(html)} characters)")

    # 3. Substitute area placeholders if config provided
    if area_config:
        print("\n3. Substituting area placeholders...")
        meta = area_config.get('meta', {})
        from pipeline import menu, sections
        build_timestamp = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        structured_data = _build_structured_data(area_config, events)
        replacements = {
            '{{AREA_NAME}}': area_config.get('name', ''),
            '{{AREA_SLUG}}': area_config.get('slug', ''),
            '{{NEAR_AREA}}': in_area(area_config, 'near'),
            '{{WEATHER_PLACE}}': weather_place(area_config),
            '{{HIDE_SECTIONS}}': json.dumps(area_config.get('hide_sections', [])),
            '{{WHATS_ON}}': whats_on(area_config),
            '{{AREA_LABEL}}': cluster_label(area_config),
            '{{CLUSTER_LINE}}': cluster_line_html(area_config),
            '{{AREA_TAGLINE}}': derive_tagline(events, area_config),
            '{{META_TITLE}}': meta.get('title', ''),
            '{{META_DESCRIPTION}}': meta.get('description', ''),
            '{{META_KEYWORDS}}': meta.get('keywords', ''),
            '{{OG_IMAGE}}': meta.get('og_image', ''),
            '{{CANONICAL_URL}}': meta.get('canonical_url', ''),
            '{{DATES_JS}}': DATES_JS,
            '{{BUILD_TIMESTAMP}}': build_timestamp,
            '{{STRUCTURED_DATA}}': structured_data,
            '{{AREA_LINKS}}': _build_area_links(area_config),
            '{{GUIDES_LINK}}': _build_guides_link(guides),
            '{{CASE_LINK}}': _build_case_link(cases_file),
            '{{SECTION_LINKS}}': sections.footer_links(area_config),
            '{{NAV_ROW}}': menu.nav_row(area_config, guides=bool(guides)),
            '{{NOW_TILES}}': sections.now_tiles(area_config),
            '{{TAB_BAR}}': sections.tab_bar(area_config),
            '{{MORE_LIST}}': menu.more_list(area_config, guides=bool(guides)),
        }
        for placeholder, value in replacements.items():
            if placeholder in html:
                html = html.replace(placeholder, value)
                print(f"   Replaced {placeholder}")
        # Warn for any leftover placeholders (catches typos and missing config keys)
        leftover = re.findall(r'\{\{[A-Z_]+\}\}', html)
        if leftover:
            print(f"   WARNING: unsubstituted placeholders remain: {sorted(set(leftover))}")

    # 4. Convert to JS and inject
    data_injections = [
        ('eventsData', events, 'events'),
        ('diningData', dining, 'dining spots'),
        ('outingsData', outings, 'outings'),
        ('plansData', plans, 'curated plans'),
        ('newsData', news, 'news items'),
        ('guidesData', guides, 'guides'),
        ('townData', town, 'town facts'),
        # Town names only — the app matches dining `loc` strings against these.
        ('areaTowns', [t['name'] for t in (area_config or {}).get('towns', [])], 'town roster'),
        # Towns that share a dining pool with a neighbor (Mont Clare is across
        # the bridge from Phoenixville, so its restaurants count as walkable).
        ('townGroups', {t['name']: t['dining_group']
                        for t in (area_config or {}).get('towns', [])
                        if t.get('dining_group')}, 'dining groups'),
    ]

    step = 4
    for var_name, data, label in data_injections:
        print(f"\n{step}. Injecting {label}...")
        # Match either an array or object literal so dict-valued injections
        # (townGroups) work alongside the list-valued ones.
        pattern = rf'const {var_name} = [\[{{][\s\S]*?[\]}}];'
        data_js = json.dumps(data, indent=12, ensure_ascii=False)
        replacement = f'const {var_name} = {data_js};'

        if re.search(pattern, html):
            html = re.sub(pattern, replacement, html, count=1)
            print(f"   SUCCESS: Injected {len(data)} {label}")
        else:
            print(f"   WARNING: Could not find {var_name} pattern!")
        step += 1

    # 5. Save
    print(f"\n{step}. Saving...")
    os.makedirs(os.path.dirname(output_file) or '.', exist_ok=True)
    with open(output_file, 'w', encoding='utf-8') as f:
        f.write(html)
    print(f"   Saved to {output_file} ({len(html)} characters)")

    # 6. Verify
    _verify(output_file, events, dining, plans)

    return True


def _load_json_obj(filepath, label):
    """Load a dict-shaped JSON file (town.json).

    Missing file -> empty dict, so an area with no town.json still builds and
    the template simply renders those blocks empty.
    """
    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            data = json.load(f)
        print(f"   Loaded {label} from {os.path.basename(filepath)}")
        return data
    except FileNotFoundError:
        print(f"   WARNING: {filepath} not found, using empty object")
        return {}


def _load_json(filepath, label):
    """Load a JSON file and print count."""
    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            data = json.load(f)
        print(f"   Loaded {len(data)} {label} from {os.path.basename(filepath)}")
        return data
    except FileNotFoundError:
        print(f"   WARNING: {filepath} not found, using empty list")
        return []


def _verify(output_file, events, dining, plans):
    """Quick verification that data was injected."""
    print("\nVerification...")
    with open(output_file, 'r', encoding='utf-8') as f:
        html = f.read()

    checks = [
        (events, "Events"),
        (dining, "Dining"),
        (plans, "Plans"),
    ]
    all_ok = True
    for data, label in checks:
        if data and data[0].get('title'):
            if data[0]['title'] in html:
                print(f"   {label} verified (found '{data[0]['title']}')")
            else:
                print(f"   WARNING: {label} data may not have been injected!")
                all_ok = False

    if all_ok:
        print("\nSUCCESS! All data injected.")
    else:
        print("\nWARNING: Some data may not have been injected correctly.")


if __name__ == "__main__":
    inject_all_data(
        events_file='events_formatted.json',
        dining_file='dining_curated.json',
        outings_file='outings_curated.json',
        plans_file='curated_plans.json',
        template_file='phoenixville.html',
        output_file='phoenixville_updated.html'
    )
