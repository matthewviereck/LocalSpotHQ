"""Forward test log for the snow day page.

    python -m pipeline.snowday_log <csv path>

Appends tonight's prediction for every district in every area config (on or
off) to a CSV, one row per district, with the forecast numbers the score
used. The "outcome" and "source" columns are left blank to be filled in
after the morning: closed, remote, delay, early or open.
"""
import csv
import glob
import json
import os
import sys

from pipeline import snowday

FIELDS = ['logged_at', 'target_date', 'early_look', 'area', 'district', 'pct', 'delay_pct',
          'overnight_in', 'late_in', 'daytime_in', 'ice_in', 'temp_f', 'wind_chill_f',
          'reasons', 'outcome', 'source']


def rows_for(area_config, now_utc=None, fetch=snowday.fetch_grid):
    snow_config = area_config.get('snow_day') or {}
    if not snow_config.get('districts'):
        return []
    p = snowday.predict(snow_config, now_utc=now_utc, fetch=fetch)
    out = []
    for r in p['districts']:
        s = r.get('summary') or {}
        num = lambda k: '' if s.get(k) is None else round(s[k], 2)
        out.append({
            'logged_at': p['updated'].strftime('%Y-%m-%d %H:%M'),
            'target_date': p['target'].isoformat(),
            'early_look': 'yes' if p['early'] else 'no',
            'area': area_config['name'], 'district': r['name'],
            'pct': '' if r['pct'] is None else r['pct'],
            'delay_pct': '' if r['delay'] is None else r['delay'],
            'overnight_in': num('overnight_in'), 'late_in': num('late_in'),
            'daytime_in': num('daytime_in'), 'ice_in': num('ice_in'),
            'temp_f': num('temp_f'), 'wind_chill_f': num('wind_chill_f'),
            'reasons': '; '.join(r['reasons']) or r['note'],
            'outcome': '', 'source': ''})
    return out


def append(csv_path, rows):
    new = not os.path.exists(csv_path)
    with open(csv_path, 'a', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerows(rows)


def main(csv_path, config_dir='config'):
    rows = []
    for path in sorted(glob.glob(os.path.join(config_dir, '*.json'))):
        with open(path, encoding='utf-8') as f:
            cfg = json.load(f)
        if isinstance(cfg, dict) and cfg.get('snow_day'):
            rows += rows_for(cfg)
    append(csv_path, rows)
    print(f"logged {len(rows)} rows to {csv_path}")
    for r in rows:
        print(f"  {r['target_date']} {r['district']}: {r['pct']}%")


if __name__ == '__main__':
    main(sys.argv[1])
