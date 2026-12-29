"""Events per weekend, by town, for an area: the launch gate for a new area.

A new area is built hidden (enabled false in config/areas.json, never
deployed) until its own sources prove there is enough to show. This reads the
area's last build (data/<area>/generated/events_formatted.json) and counts, for
each of the next N weekends (Friday to Sunday), how many events fall in each
town, then says whether the gate passes:

    python scripts/area_weekend_report.py --area main_line
    python scripts/area_weekend_report.py --area main_line --json out.json

An area that is quiet in winter is judged on its season instead:

    python scripts/area_weekend_report.py --area delaware_beaches --start 2027-04-09

counts the weekends from the one holding that date (events already published
for it), rather than from this weekend.

Gate (2026-12-18 plan, vault: LocalSpot Town Clusters Plan): every weekend
counted has at least --min-total events, and at least --min-town in each town
named in the area's "cluster" block. The area goes public only after three
weekends in a row pass, read on three separate days the weekend arrives (the
routine keeps a history in data/<area>/gate_history.json).
"""

import argparse
import json
import os
import sys
from datetime import date, datetime, timedelta

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from pipeline.feeds import weekend_range, _event_date, _event_end  # noqa: E402


def weekend_counts(events, friday):
    """{town: n} for events open on the weekend starting at friday."""
    sunday = friday + timedelta(days=2)
    counts = {}
    for ev in events:
        d = _event_date(ev)
        if not d or d > sunday or (_event_end(ev) or d) < friday:
            continue
        town = ev.get('town') or '(no town)'
        counts[town] = counts.get(town, 0) + 1
    return counts


def report(area, weekends=4, min_total=20, min_town=5, today=None):
    with open(os.path.join(REPO, 'config', f'{area}.json'), encoding='utf-8') as f:
        config = json.load(f)
    named = (config.get('cluster') or {}).get('towns') or []
    path = os.path.join(REPO, 'data', area, 'generated', 'events_formatted.json')
    with open(path, encoding='utf-8') as f:
        events = json.load(f)
    friday, _ = weekend_range(today)
    rows = []
    for i in range(weekends):
        fri = friday + timedelta(days=7 * i)
        counts = weekend_counts(events, fri)
        total = sum(counts.values())
        short = [t for t in named if counts.get(t, 0) < min_town]
        rows.append({
            'friday': fri.isoformat(),
            'total': total,
            'by_town': dict(sorted(counts.items(), key=lambda kv: -kv[1])),
            'passes': total >= min_total and not short,
            'short_towns': short,
        })
    return {
        'area': area,
        'built': datetime.fromtimestamp(os.path.getmtime(path)).isoformat(timespec='minutes'),
        'gate': {'min_total': min_total, 'min_town': min_town, 'named_towns': named},
        'weekends': rows,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--area', required=True)
    ap.add_argument('--weekends', type=int, default=4)
    ap.add_argument('--min-total', type=int, default=20)
    ap.add_argument('--min-town', type=int, default=5)
    ap.add_argument('--start', type=date.fromisoformat,
                    help='count weekends from this date (YYYY-MM-DD), not from today')
    ap.add_argument('--json', help='also write the report here')
    args = ap.parse_args()
    out = report(args.area, args.weekends, args.min_total, args.min_town, today=args.start)
    print(f"{args.area}: last build {out['built']}")
    for r in out['weekends']:
        towns = ', '.join(f'{t} {n}' for t, n in r['by_town'].items()) or 'none'
        verdict = 'PASS' if r['passes'] else 'short: ' + (', '.join(r['short_towns']) or 'total')
        print(f"  weekend of {r['friday']}: {r['total']} events ({towns}) {verdict}")
    if args.json:
        with open(args.json, 'w', encoding='utf-8') as f:
            json.dump(out, f, indent=2)


if __name__ == '__main__':
    main()
