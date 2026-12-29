"""The front page map: where each town sits and what the page script needs.

Coordinates are a flat projection good over the few dozen miles LocalSpot
covers: x and y in thousandths of a degree of latitude, y down.
"""
import json
import math
import os

from pipeline.feeds import _event_date, _event_end

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEST, NORTH, SHRINK = -76.0, 40.36, math.cos(math.radians(40.05))
ASPECT = 1.12          # width over height of the map box
DAYS_AHEAD = 11        # enough for "next 7 days" if a build is missed


def project(lat, lng):
    return (lng - WEST) * SHRINK * 1000, (NORTH - lat) * 1000


def view(points, pad, least=0):
    """[x, y, w, h] around the points, padded and widened to the map's shape."""
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    w = max(max(xs) - min(xs) + 2 * pad, least)
    h = max(max(ys) - min(ys) + 2 * pad, least / ASPECT)
    w, h = max(w, h * ASPECT), max(h, w / ASPECT)
    cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    return [round(v, 1) for v in (cx - w / 2, cy - h / 2, w, h)]


def hull(points):
    """Convex hull, so an area can be shaded as one shape."""
    pts = sorted(set(points))
    if len(pts) < 3:
        return pts

    def half(seq):
        out = []
        for p in seq:
            while len(out) > 1 and ((out[-1][0] - out[-2][0]) * (p[1] - out[-2][1])
                                    - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0])) <= 0:
                out.pop()
            out.append(p)
        return out[:-1]
    return half(pts) + half(pts[::-1])


def map_events(events, today):
    """The dated events of the coming days, in the short form the page uses."""
    out = []
    for e in events:
        d = _event_date(e)
        if not d or not e.get('slug'):
            continue
        end = _event_end(e) or d
        if end < today or (d - today).days > DAYS_AHEAD:
            continue
        row = {'t': e.get('title', ''), 'd': d.isoformat(), 'e': end.isoformat(), 'h': e.get('time') or '',
               'l': e.get('loc') or '', 'n': e.get('town') or '', 's': e['slug']}
        out.append(row)
    return sorted(out, key=lambda r: r['d'])


def map_data(blocks, today):
    """None when no area has a town roster (tests, or a broken config)."""
    areas, every, edge = [], [], []
    for b in blocks:
        towns = [{'n': t['name'], 'lat': t['lat'], 'lng': t['lng'],
                  'p': [round(v, 1) for v in project(t['lat'], t['lng'])]} for t in b.get('towns') or []]
        if not towns:
            continue
        pts = [tuple(t['p']) for t in towns]
        (edge if b.get('map_edge') else every).extend(pts)
        areas.append({'slug': b['slug'], 'name': b['name'], 'edge': bool(b.get('map_edge')), 'towns': towns, 'view': view(pts, 50 if b.get('map_edge') else 24, 130),
                      'hull': 'M' + 'L'.join(f'{x:g} {y:g}' for x, y in hull(pts)) + 'Z',
                      'at': [round(sum(p[i] for p in pts) / len(pts), 1) for i in (0, 1)],
                      'events': map_events(b['events'], today)})
    if not areas:
        return None
    return {'view': view(every or edge, 34), 'areas': areas}


def background():
    with open(os.path.join(ROOT, 'assets', 'hub_map.json'), encoding='utf-8') as f:
        return json.load(f)
