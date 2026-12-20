"""One menu for every page.

Before this, only the town home page had a menu, and it differed between a
phone (five tabs along the bottom) and a computer (links along the top).
Event pages, guides, the weekend page, weather, kids and snow day had no
menu at all, only a small link back home, and the front page had none.

This module builds one "Menu" button that opens the same list everywhere:
the town's sections first, then the other towns. Three places use it:

  * the town home page, through the {{SITE_MENU}} slot in the top bar
  * the front page (pipeline/hub.py), with one group per town
  * every other built page, through add_to_pages(), which puts a slim bar
    with the brand, a few links and the Menu button at the top of the body

The block carries its own styles so it looks the same whatever stylesheet
the page uses.
"""

import html
import json
import os
import re

from pipeline import sections

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MARK = 'data-site-menu'

CSS = """<style>
.sitemenu{position:relative;font-family:var(--body,system-ui,sans-serif)}
.sitemenu>summary{list-style:none;cursor:pointer;display:inline-flex;align-items:center;gap:7px;
 font-weight:600;font-size:14px;line-height:1;padding:9px 13px;border-radius:10px;
 border:1px solid var(--rule,#d9dee8);background:var(--chrome,#fff);color:var(--ink,#101828);
 user-select:none;-webkit-tap-highlight-color:transparent}
.sitemenu>summary::-webkit-details-marker{display:none}
.sitemenu>summary::before{content:"";width:15px;height:11px;
 background:linear-gradient(currentColor,currentColor) 0 0/100% 2px no-repeat,
 linear-gradient(currentColor,currentColor) 0 50%/100% 2px no-repeat,
 linear-gradient(currentColor,currentColor) 0 100%/100% 2px no-repeat}
.sitemenu[open]>summary{background:var(--ink,#101828);color:#fff;border-color:var(--ink,#101828)}
.sitemenu>nav{position:absolute;right:0;top:calc(100% + 8px);z-index:60;
 width:min(300px,calc(100vw - 24px));max-height:calc(100vh - 90px);overflow:auto;
 background:#fff;border:1px solid var(--rule,#d9dee8);border-radius:14px;padding:8px;
 box-shadow:0 14px 40px rgba(16,24,40,.18)}
.sitemenu>nav a{display:block;padding:11px 12px;border-radius:9px;font-size:16px;font-weight:600;
 color:var(--ink,#101828);text-decoration:none}
.sitemenu>nav a:hover,.sitemenu>nav a:focus{background:var(--wash,#eef3fb)}
.sitemenu>nav a.sm-minor{font-weight:500;font-size:15px;color:var(--ink-soft,#475467)}
.sitemenu .sm-h{margin:10px 12px 2px;font-size:11px;font-weight:700;letter-spacing:.09em;
 text-transform:uppercase;color:var(--ink-faint,#667085)}
.sitemenu .sm-h:first-child{margin-top:4px}
.sitebar{display:flex;align-items:center;gap:14px;margin:-8px 0 16px;padding:0 0 12px;
 border-bottom:1px solid var(--rule,#d9dee8);font-family:var(--body,system-ui,sans-serif)}
.sitebar .sb-brand{font-family:var(--display,inherit);font-weight:700;font-size:17px;
 color:var(--ink,#101828);text-decoration:none;white-space:nowrap}
.sitebar .sb-brand span{font-weight:600;font-size:12px;letter-spacing:.08em;text-transform:uppercase;
 color:var(--ink-faint,#667085);margin-left:6px}
.sitebar .sb-links{display:none;gap:14px;font-size:14px;font-weight:600}
.sitebar .sb-links a{color:var(--ink-soft,#475467);text-decoration:none}
.sitebar .sb-links a:hover{color:var(--ink,#101828)}
.sitebar .sitemenu{margin-left:auto}
@media(min-width:760px){.sitebar .sb-links{display:flex}}
/* On a phone the top bar has no room for both; Submit is in the list. */
@media(max-width:560px){.topbar-actions>.btn{display:none}}
@media print{.sitebar,.sitemenu{display:none}}
</style>"""

# Closes the list after a pick (the town home page switches views without
# loading a new page) and on a tap anywhere else.
JS = """<script>
document.addEventListener("click",function(e){
 document.querySelectorAll("details.sitemenu[open]").forEach(function(d){
  if(!d.contains(e.target)||e.target.closest("nav a"))d.removeAttribute("open");});
});
</script>"""


def _load(path, default):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return default


def enabled_areas():
    """Config of every public town, in registry order."""
    registry = _load(os.path.join(PROJECT_ROOT, 'config', 'areas.json'), {})
    out = []
    for area in registry.get('areas', []):
        if not area.get('enabled'):
            continue
        cfg = _load(os.path.join(PROJECT_ROOT, 'config', f"{area['id']}.json"), {})
        cfg.setdefault('slug', area.get('slug', area['id']))
        cfg.setdefault('name', area.get('name', area['id']))
        out.append(cfg)
    return out


def town_items(area_config, guides=True, camps=False):
    """(label, address, minor) for one town's sections, most used first."""
    base = f"/{area_config.get('slug', '')}/"
    items = [('Today', base, False),
             ('All events', base + '#events', False),
             ('This weekend', base + 'this-weekend/', False)]
    if sections.kids_on(area_config):
        items.append(('Kids', base + 'kids/', False))
    if sections.weather_on(area_config):
        items.append(('Weather', base + 'weather/', False))
    if sections.snow_day_on(area_config):
        items.append(('Snow day chance', base + 'snow-day/', False))
    if camps:
        items.append(('Summer camps', base + 'camps/', False))
    items.append(('News', base + '#news', False))
    items.append(('Places to go', base + '#do', False))
    if guides:
        items.append(('Guides', base + 'guides/', False))
    items.append(('Community board', base + '#community', False))
    return items


def short_items(area_config):
    """The few links shown beside the Menu button on a wide screen."""
    keep = ('All events', 'This weekend', 'Kids', 'Weather')
    return [i for i in town_items(area_config) if i[0] in keep]


def _links(items):
    out = ''
    for label, href, minor in items:
        cls = ' class="sm-minor"' if minor else ''
        out += f'<a href="{html.escape(href)}"{cls}>{html.escape(label)}</a>'
    return out


def _details(inner):
    return (f'<details class="sitemenu" {MARK}><summary>Menu</summary>'
            f'<nav aria-label="Site menu">{inner}</nav></details>')


def town_menu(area_config, areas=None, guides=True, camps=False, assets=True):
    """The Menu button for any page that belongs to one town."""
    areas = enabled_areas() if areas is None else areas
    slug = area_config.get('slug', '')
    inner = f'<p class="sm-h">{html.escape(area_config.get("name", ""))}</p>'
    inner += _links(town_items(area_config, guides=guides, camps=camps))
    others = [(a.get('name', ''), f"/{a.get('slug', '')}/", True) for a in areas if a.get('slug') != slug]
    inner += '<p class="sm-h">More</p>'
    inner += _links(others + [('All towns', '/', True), ('Submit an event', '/submit.html', True)])
    return (CSS if assets else '') + _details(inner) + (JS if assets else '')


def hub_menu(areas=None):
    """The Menu button for the front page: one short group per town."""
    areas = enabled_areas() if areas is None else areas
    inner = ''
    for a in areas:
        keep = ('Today', 'This weekend', 'Kids', 'Weather', 'Snow day chance')
        inner += f'<p class="sm-h">{html.escape(a.get("name", ""))}</p>'
        inner += _links([i for i in town_items(a) if i[0] in keep])
    inner += '<p class="sm-h">More</p>' + _links([('Submit an event', '/submit.html', True)])
    return CSS + _details(inner) + JS


def page_bar(area_config, areas=None, guides=True, camps=False):
    """Slim top bar for pages that had no menu: brand, a few links, Menu."""
    slug = area_config.get('slug', '')
    name = html.escape(area_config.get('name', ''))
    links = ''.join(f'<a href="{html.escape(h)}">{html.escape(l)}</a>' for l, h, _ in short_items(area_config))
    return (f'{CSS}<div class="sitebar" {MARK}>'
            f'<a class="sb-brand" href="/{html.escape(slug)}/">LocalSpot<span>{name}</span></a>'
            f'<span class="sb-links">{links}</span>'
            f'{town_menu(area_config, areas, guides=guides, camps=camps, assets=False)}</div>{JS}')


_BODY = re.compile(r'<body[^>]*>', re.I)


def add_to_html(page, bar):
    """Put the bar right after <body>. Pages that already have a menu, and
    stub pages that only forward somewhere else, are left alone."""
    if MARK in page or 'http-equiv="refresh"' in page.lower():
        return page
    m = _BODY.search(page)
    if not m:
        return page
    return page[:m.end()] + '\n' + bar + page[m.end():]


def add_to_pages(output_dir, area_config, areas=None, camps=False):
    """Add the bar to every built page of a town that has no menu yet."""
    guides = os.path.exists(os.path.join(output_dir, 'guides', 'index.html'))
    bar = page_bar(area_config, areas, guides=guides, camps=camps)
    changed = 0
    for root, _dirs, files in os.walk(output_dir):
        for name in files:
            if not name.endswith('.html'):
                continue
            path = os.path.join(root, name)
            with open(path, 'r', encoding='utf-8') as f:
                page = f.read()
            new = add_to_html(page, bar)
            if new != page:
                with open(path, 'w', encoding='utf-8') as f:
                    f.write(new)
                changed += 1
    print(f"   menu: added to {changed} pages")
    return changed
