"""Town clusters: how an area names the group of towns it covers.

An area (config/<area>.json) already holds a roster of towns, and
pipeline/geo.py places every event in the nearest one. A cluster is the
reader-facing side of that roster: the area is called "Phoenixville area",
and the pages name the towns people actually look for (Collegeville,
Royersford, Oaks) instead of only the hub town.

Optional config block (an area without it renders exactly as before):

    "cluster": {
        "label": "Phoenixville area",
        "towns": ["Phoenixville", "Collegeville", "Royersford", "Oaks"]
    }

URLs and slugs never change with a cluster: the label is display text only.
"""

import html


def cluster_label(area_config):
    """Display name of the area: the cluster label, else the area name."""
    cluster = (area_config or {}).get('cluster') or {}
    return cluster.get('label') or (area_config or {}).get('name', '')


def cluster_towns(area_config):
    """The named towns of the cluster, hub town first (may be empty)."""
    cluster = (area_config or {}).get('cluster') or {}
    return list(cluster.get('towns') or [])


def cluster_line(area_config):
    """'Phoenixville, Collegeville, Royersford, Oaks and nearby towns', or ''."""
    towns = cluster_towns(area_config)
    if len(towns) < 2:
        return ''
    return ', '.join(towns) + ' and nearby towns'


def cluster_line_html(area_config):
    """A short meta line for page headers, escaped; '' when no cluster."""
    line = cluster_line(area_config)
    return f'<p class="meta cluster-line">{html.escape(line)}</p>' if line else ''


def town_chips_html(area_config, town_counts):
    """Filter buttons for a weekend list: All, then each named cluster town
    that has at least one event, then 'More towns' for the rest.

    town_counts maps town name to events in the list. Returns '' when the
    area has no cluster or fewer than two towns have events (a filter with
    one choice is noise). The buttons filter <li data-town> rows; the list
    itself is complete without JavaScript."""
    towns = cluster_towns(area_config)
    if not towns:
        return ''
    named = [t for t in towns if town_counts.get(t)]
    others = sum(n for t, n in town_counts.items() if t not in towns)
    if len(named) + (1 if others else 0) < 2:
        return ''
    total = sum(town_counts.values())
    buttons = [f'<button type="button" class="chip on" data-filter="">All ({total})</button>']
    for t in named:
        buttons.append(f'<button type="button" class="chip" data-filter="{html.escape(t)}">'
                       f'{html.escape(t)} ({town_counts[t]})</button>')
    if others:
        buttons.append(f'<button type="button" class="chip" data-filter="__more">'
                       f'More towns ({others})</button>')
    named_js = ','.join('"' + t.replace('"', '') + '"' for t in towns)
    return ('<div class="town-chips" role="group" aria-label="Filter by town">'
            + ''.join(buttons) + '</div>\n'
            '<script>(function(){var named=[' + named_js + '];'
            'var bs=document.querySelectorAll(".town-chips .chip");'
            'bs.forEach(function(b){b.addEventListener("click",function(){'
            'var f=b.getAttribute("data-filter");'
            'bs.forEach(function(x){x.classList.toggle("on",x===b);});'
            'document.querySelectorAll("li[data-town]").forEach(function(li){'
            'var t=li.getAttribute("data-town");'
            'var show=!f||(f==="__more"?named.indexOf(t)<0:t===f);'
            'li.style.display=show?"":"none";});'
            'document.querySelectorAll("section.day").forEach(function(s){'
            'var any=Array.prototype.some.call(s.querySelectorAll("li[data-town]"),'
            'function(li){return li.style.display!=="none";});'
            's.style.display=any?"":"none";});'
            '});});})();</script>')
