"""One menu for every page.

A visitor gets exactly one way to move around, the same on every page:

  * on a phone, the bar along the bottom: Home, Events, Kids, News, More.
    More opens the full list (every section, the other towns, Submit).
  * on a computer, one row of links along the top with every section.

There is no separate Menu button and no grid of section buttons; having
all three at once read as "two menus" and was confusing.

Three places use this module:

  * the town home page keeps its own top row and bottom bar (they switch
    views in place) and takes the More list from more_list()
  * every other built page gets page_bar() through add_to_pages(): the
    brand and link row at the top, the same bottom bar, the same More list
  * the front page has no menu; its town cards are the way in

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

# Below this width the bottom bar is the menu; from it up, the top row is.
WIDE = 900

CSS = """<style>
.sitemenu{font-family:var(--body,system-ui,sans-serif)}
.sitemenu>summary{display:none}
.sitemenu>nav{position:fixed;left:10px;right:10px;bottom:calc(64px + env(safe-area-inset-bottom,0px));
 z-index:60;max-height:calc(100vh - 150px);overflow:auto;
 background:#fff;border:1px solid var(--rule,#d9dee8);border-radius:14px;padding:8px;
 box-shadow:0 14px 40px rgba(16,24,40,.22)}
.sitemenu>nav a{display:block;padding:11px 12px;border-radius:9px;font-size:16px;font-weight:600;
 color:var(--ink,#101828);text-decoration:none}
.sitemenu>nav a:hover,.sitemenu>nav a:focus{background:var(--wash,#eef3fb)}
.sitemenu>nav a.sm-minor{font-weight:500;font-size:15px;color:var(--ink-soft,#475467)}
.sitemenu .sm-h{margin:10px 12px 2px;font-size:11px;font-weight:700;letter-spacing:.09em;
 text-transform:uppercase;color:var(--ink-faint,#667085)}
.sitemenu .sm-h:first-child{margin-top:4px}
.sitebar{display:flex;flex-wrap:wrap;align-items:center;gap:6px 16px;margin:-8px 0 16px;padding:0 0 12px;
 border-bottom:1px solid var(--rule,#d9dee8);font-family:var(--body,system-ui,sans-serif)}
.sitebar .sb-brand{font-family:var(--display,inherit);font-weight:700;font-size:17px;
 color:var(--ink,#101828);text-decoration:none;white-space:nowrap}
.sitebar .sb-brand span{font-weight:600;font-size:12px;letter-spacing:.08em;text-transform:uppercase;
 color:var(--ink-faint,#667085);margin-left:6px}
.sitebar .sb-links{display:none;flex-wrap:wrap;gap:4px 14px;font-size:14px;font-weight:600}
.sitebar .sb-links a{color:var(--ink-soft,#475467);text-decoration:none}
.sitebar .sb-links a:hover,.sitebar .sb-links a[aria-current="page"]{color:var(--ink,#101828)}
.sitetabs{position:fixed;bottom:0;left:0;right:0;z-index:50;display:grid;grid-template-columns:repeat(5,1fr);
 background:var(--chrome,#fff);border-top:1px solid var(--rule,#d9dee8);
 padding-bottom:env(safe-area-inset-bottom,0)}
.sitetabs a{padding:15px 2px 13px;text-align:center;text-decoration:none;color:var(--ink-faint,#667085);
 font-family:var(--display,system-ui,sans-serif);font-size:13px;font-weight:600;
 border-top:3px solid transparent;margin-top:-1px}
.sitetabs a[aria-current="page"],[data-more][aria-expanded="true"]{color:var(--ink,#101828);border-top-color:var(--now,#1f4fd8)}
body:has(>.sitetabs){padding-bottom:84px}
@media(min-width:900px){.sitebar .sb-links{display:flex}.sitetabs,.sitemenu{display:none}
 body:has(>.sitetabs){padding-bottom:24px}}
@media print{.sitebar,.sitemenu,.sitetabs{display:none}}
</style>"""

# More opens and closes the full list; a pick or a tap anywhere else closes
# it. Links to the page being read are marked as the current one.
JS = """<script>
document.addEventListener("click",function(e){
 var d=document.querySelector("details.sitemenu"),m=e.target.closest&&e.target.closest("[data-more]");
 if(!d)return;
 var open=d.hasAttribute("open");
 if(m){e.preventDefault();open=!open;}
 else if(open&&(!d.contains(e.target)||e.target.closest("nav a")))open=false;
 else return;
 if(open)d.setAttribute("open","");else d.removeAttribute("open");
 document.querySelectorAll("[data-more]").forEach(function(b){b.setAttribute("aria-expanded",open?"true":"false");});
});
document.querySelectorAll(".sitebar .sb-links a,.sitetabs a").forEach(function(a){
 if(!a.hash&&a.pathname===location.pathname)a.setAttribute("aria-current","page");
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
    items = [('Home', base, False),
             ('Events', base + '#events', False),
             ('Weekend', base + 'this-weekend/', False)]
    if sections.kids_on(area_config):
        items.append(('Kids', base + 'kids/', False))
    if sections.weather_on(area_config):
        items.append(('Weather', base + 'weather/', False))
    if sections.snow_day_on(area_config):
        items.append(('Snow day chance', base + 'snow-day/', False))
    if camps:
        items.append(('Summer camps', base + 'camps/', False))
    # A new town starts without a news feed or a list of places; the config
    # names what to leave out until it has them ("hide_sections").
    hidden = (area_config or {}).get('hide_sections', [])
    if 'news' not in hidden:
        items.append(('News', base + '#news', False))
    if 'places' not in hidden:
        items.append(('Places', base + '#do', False))
    if guides:
        items.append(('Guides', base + 'guides/', False))
    items.append(('Board', base + '#community', False))
    return items


ROW = ('Home', 'Events', 'Weekend', 'Kids', 'Weather', 'News', 'Places', 'Guides', 'Board')
IN_PAGE = {'Home': 'today', 'Events': 'events', 'News': 'news', 'Places': 'do', 'Board': 'community'}


def row_items(area_config, guides=True):
    """The top row on a computer: every section, in one fixed order."""
    return [i for i in town_items(area_config, guides=guides) if i[0] in ROW]


def nav_row(area_config, guides=True):
    """The same row for the town home page itself, where five of the
    sections are views of that page and switch without a reload."""
    base = f"/{area_config.get('slug', '')}/"
    out = []
    for label, href, _ in row_items(area_config, guides=guides):
        view = IN_PAGE.get(label)
        if view:
            out.append(f'<a href="#{view}" data-nav="{view}">{label}</a>')
        else:
            out.append(f'<a href="{html.escape(href[len(base):])}">{label}</a>')
    return '\n                '.join(out)


def _links(items):
    out = ''
    for label, href, minor in items:
        cls = ' class="sm-minor"' if minor else ''
        out += f'<a href="{html.escape(href)}"{cls}>{html.escape(label)}</a>'
    return out


def _details(inner):
    return (f'<details class="sitemenu" {MARK}><summary>More</summary>'
            f'<nav aria-label="Everything on the site">{inner}</nav></details>')


def more_list(area_config, areas=None, guides=True, camps=False, assets=True):
    """The full list the More button opens: this town's sections, then the
    other towns and Submit."""
    areas = enabled_areas() if areas is None else areas
    slug = area_config.get('slug', '')
    inner = f'<p class="sm-h">{html.escape(area_config.get("name", ""))}</p>'
    inner += _links(town_items(area_config, guides=guides, camps=camps))
    others = [(a.get('name', ''), f"/{a.get('slug', '')}/", True) for a in areas if a.get('slug') != slug]
    inner += '<p class="sm-h">More</p>'
    inner += _links(others + [('All towns', '/?towns', True), ('Submit an event', f'/submit.html?area={slug}', True)])
    return (CSS if assets else '') + _details(inner) + (JS if assets else '')


def page_bar(area_config, areas=None, guides=True, camps=False):
    """What every page other than a town home page gets: the brand and the
    link row at the top, the phone bar at the bottom, and the More list."""
    slug = area_config.get('slug', '')
    name = html.escape(area_config.get('name', ''))
    links = ''.join(f'<a href="{html.escape(h)}">{html.escape(l)}</a>'
                    for l, h, _ in row_items(area_config, guides=guides))
    return (f'{CSS}<div class="sitebar" {MARK}>'
            f'<a class="sb-brand" href="/{html.escape(slug)}/">LocalSpot<span>{name}</span></a>'
            f'<span class="sb-links">{links}</span></div>'
            f'<nav class="sitetabs" aria-label="Sections">{sections.tab_bar(area_config, base=f"/{slug}/")}</nav>'
            f'{more_list(area_config, areas, guides=guides, camps=camps, assets=False)}{JS}')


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
