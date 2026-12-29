"""Draw the front page map's background (assets/hub_map.json) once.

County lines, rivers and main roads come from the U.S. Census Bureau's
TIGERweb service (public domain), simplified and saved as SVG paths, so the
page needs no map provider, key or tracking. Rerun only when the map has to
cover more ground: widen BBOX, run, commit the file.

    python scripts/build_hub_map.py
"""
import json
import math
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from pipeline.hubmap import project  # noqa: E402

BASE = 'https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb'
BBOX = (-76.0, 39.72, -75.05, 40.36)
OUT = os.path.join(ROOT, 'assets', 'hub_map.json')
LAYERS = {
    'county': ('State_County', 1, '1=1'),
    'main': ('Transportation', 2, '1=1'),
    'minor': ('Transportation', 4, '1=1'),
    'water': ('Hydro', 1, '1=1'),
    'river': ('Hydro', 0, "NAME LIKE '%Brandywine C%' OR NAME LIKE 'Perkiomen Crk%' OR NAME LIKE 'French Crk%'"),
}
WATER = re.compile(r'Schuylkill Riv|Delaware Riv|Marsh Creek|Green Ln|Springton|Brandywine Crk|Christina')


def fetch(layer):
    service, number, where = LAYERS[layer]
    r = requests.get(f'{BASE}/{service}/MapServer/{number}/query', timeout=120, params={
        'where': where, 'geometry': ','.join(map(str, BBOX)), 'geometryType': 'esriGeometryEnvelope',
        'inSR': 4326, 'outSR': 4326, 'spatialRel': 'esriSpatialRelIntersects', 'outFields': 'NAME',
        'returnGeometry': 'true', 'maxAllowableOffset': 0.001, 'geometryPrecision': 4, 'f': 'geojson'})
    r.raise_for_status()
    return r.json()['features']


def lines(geometry):
    kind, c = geometry['type'], geometry['coordinates']
    return {'LineString': lambda: [c], 'MultiLineString': lambda: c, 'Polygon': lambda: c,
            'MultiPolygon': lambda: [ring for poly in c for ring in poly]}[kind]()


def path(points, closed=False):
    """Clip loosely to the box, drop points that do not move, one decimal."""
    x0, y0, x1, y1 = BBOX
    pad = 0.05
    runs, run = [], []
    for lng, lat in points:
        if closed or (x0 - pad <= lng <= x1 + pad and y0 - pad <= lat <= y1 + pad):
            lng, lat = min(max(lng, x0 - pad), x1 + pad), min(max(lat, y0 - pad), y1 + pad)
            p = tuple(round(v, 1) for v in project(lat, lng))
            if not run or math.dist(p, run[-1]) >= 0.8:
                run.append(p)
        elif run:
            runs.append(run)
            run = []
    runs.append(run)
    return ''.join('M' + 'L'.join(f'{x:g} {y:g}' for x, y in r) + ('Z' if closed else '')
                   for r in runs if len(r) > 1)


def main():
    with ThreadPoolExecutor() as pool:
        got = dict(zip(LAYERS, pool.map(fetch, LAYERS)))
    out = {}
    for layer, features in got.items():
        parts = set()
        for f in features:
            name = f['properties'].get('NAME') or ''
            if layer == 'water' and not WATER.search(name):
                continue
            if layer == 'minor' and not name.startswith(('US Hwy', 'State R')):
                continue
            for line in lines(f['geometry']):
                parts.add(path(line, closed=layer in ('water',)))
        out[layer] = ''.join(sorted(p for p in parts if p))
        print(f'{layer}: {len(out[layer]):,} characters')
    with open(OUT, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(out, f)


if __name__ == '__main__':
    main()
