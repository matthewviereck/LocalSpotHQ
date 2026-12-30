"""
Geographic routing for LocalSpot areas.

Every event source (scrapers, recurring, discovery) writes lat/lng under
venue_info.location, so an event's town is decided by coordinates rather than
by parsing the venue string. That matters: discovery labels venues things like
"Eagleview Town Center, Exton (near Phoenixville)", and substring matching on
that lands an Exton event in the Phoenixville feed.

Each area config carries a `towns` roster. An event belongs to the area whose
roster contains its nearest town; events with no town inside `radius_miles`
are dropped as out-of-region.

Areas that touch list each other under geo.neighbors, and then an event goes
to whichever roster holds the nearer town, so Newark and Wilmington (or
Hockessin and Kennett Square) never both carry it.
"""

import json
import math
import os

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE_NAMES = {'PA': 'Pennsylvania', 'DE': 'Delaware'}


def state_code(area_config):
    """Two letter state of an area; Pennsylvania unless its config says."""
    return (area_config or {}).get('state') or 'PA'


def in_state(place, area_config, sep=', '):
    """'Newark, DE'; just 'Delaware Beaches' when the name says the state."""
    code = state_code(area_config)
    if STATE_NAMES.get(code, code) in place:
        return place
    return f'{place}{sep}{code}'


def locality(event, area_config):
    """Town for an event's structured address. An area named for a region
    ("name_is_region") has no such town, so the event's own town is used."""
    config = area_config or {}
    if config.get('name_is_region') and event.get('town'):
        return event['town']
    return config.get('name', '')


def in_area(area_config, near='in'):
    """'in Phoenixville'; an area named for a region says it its own way
    ("in_phrase": "on the Main Line"; "around the Main Line" when the
    sentence wants near or around, or would otherwise say "on on")."""
    config = area_config or {}
    phrase = config.get('in_phrase')
    if not phrase:
        return f"{near} {config.get('name', '')}"
    return phrase if near == 'in' else 'around ' + phrase.split(' ', 1)[1]


def whats_on(area_config):
    """The words after "What's on": "in Phoenixville", "around the Main Line"."""
    return in_area(area_config, 'around' if (area_config or {}).get('in_phrase') else 'in')


def neighbor_towns(area_config):
    """Roster towns of the areas this one shares a border with."""
    towns = []
    for area_id in (area_config.get('geo') or {}).get('neighbors') or []:
        path = os.path.join(REPO, 'config', f'{area_id}.json')
        with open(path, encoding='utf-8') as f:
            towns += json.load(f).get('towns') or []
    return towns

# Rough conversion at SE Pennsylvania's latitude. Equirectangular is plenty
# accurate over the ~30 miles that separate these towns.
_MILES_PER_DEG_LAT = 69.0


def distance_miles(lat1, lng1, lat2, lng2):
    """Approximate great-circle distance in miles."""
    mid_lat = math.radians((lat1 + lat2) / 2)
    dx = (lng2 - lng1) * math.cos(mid_lat) * _MILES_PER_DEG_LAT
    dy = (lat2 - lat1) * _MILES_PER_DEG_LAT
    return math.hypot(dx, dy)


def event_coords(event):
    """Pull (lat, lng) off an event, or None when the source omitted them."""
    location = (event.get('venue_info') or {}).get('location') or {}
    lat, lng = location.get('lat'), location.get('lng')
    if isinstance(lat, (int, float)) and isinstance(lng, (int, float)):
        return float(lat), float(lng)
    return None


def geo_config(area_config):
    """Return (towns, radius_miles, tagline_count) for an area."""
    towns = area_config.get('towns') or []
    settings = area_config.get('geo') or {}
    return (
        towns,
        float(settings.get('radius_miles', 6)),
        int(settings.get('tagline_towns', 5)),
    )


def town_distance(lat, lng, town):
    """Miles to a town: to its center, or to one of its "also" points. A city
    is wider than a village, so its north side can sit nearer the village's
    center than its own; "also": [[lat, lng], ...] marks those parts."""
    points = [(town['lat'], town['lng'])] + [tuple(p) for p in town.get('also') or []]
    return min(distance_miles(lat, lng, *p) for p in points)


def nearest_town(lat, lng, towns, radius_miles):
    """Closest town within radius_miles, or None."""
    best_name, best_dist = None, None
    for town in towns:
        dist = town_distance(lat, lng, town)
        if best_dist is None or dist < best_dist:
            best_name, best_dist = town['name'], dist
    if best_dist is not None and best_dist <= radius_miles:
        return best_name
    return None


def _nearest_distance(coords, towns):
    return min(town_distance(coords[0], coords[1], t) for t in towns)


def route_events(events, area_config):
    """
    Tag each event with its town and drop those outside the area's roster.

    Returns (kept, dropped). Events without coordinates are kept and left
    untagged rather than silently discarded — a source that stops emitting
    lat/lng should degrade to the old behavior, not empty the feed.
    """
    towns, radius, _ = geo_config(area_config)
    if not towns:
        return list(events), []

    neighbors = neighbor_towns(area_config)
    kept, dropped = [], []
    for event in events:
        coords = event_coords(event)
        if coords is None:
            kept.append(event)
            continue
        town = nearest_town(coords[0], coords[1], towns, radius)
        if town is None:
            dropped.append((event, None))
            continue
        if neighbors and (_nearest_distance(coords, neighbors)
                          < _nearest_distance(coords, towns)):
            dropped.append((event, None))
            continue
        event['town'] = town
        kept.append(event)
    return kept, dropped


def route_area_events(events, area_config, verbose=True):
    """route_events plus a build-log summary of what was dropped and why."""
    kept, dropped = route_events(events, area_config)
    if verbose and dropped:
        print(f"   Dropped {len(dropped)} events outside the "
              f"{area_config.get('name', 'area')} roster:")
        for event, _ in dropped[:8]:
            venue = (event.get('venue_info') or {}).get('name', '?')
            print(f"     - {str(event.get('title', '?'))[:48]:48} @ {venue[:36]}")
        if len(dropped) > 8:
            print(f"     ... and {len(dropped) - 8} more")
    return kept


def town_counts(events):
    """Event count per town, most events first."""
    counts = {}
    for event in events:
        town = event.get('town')
        if town:
            counts[town] = counts.get(town, 0) + 1
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))


def derive_tagline(events, area_config):
    """
    Build the header tagline from the towns that actually have events.

    Falls back to the config's static `tagline` when routing produced nothing,
    so a bad build never renders an empty header.
    """
    towns, _, tagline_count = geo_config(area_config)
    if not towns:
        return area_config.get('tagline', '')

    # The area's own town leads regardless of count; the rest follow by volume.
    anchor = area_config.get('name', '')
    ranked = [name for name, _ in town_counts(events)]
    ordered = ([anchor] if anchor in ranked else []) + [t for t in ranked if t != anchor]

    if not ordered:
        return area_config.get('tagline', '')
    return ' • '.join(ordered[:tagline_count])
