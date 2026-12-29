"""Does each feed's site allow the address we read? Run before adding feeds.

    python scripts/check_feed_robots.py --area delaware_beaches

Reads every feed host's robots.txt once and tests the exact address against
the rules for all robots ("User-agent: *"). Paths are compared without regard
to case: on 2026-12-29 one city's rule read /common/modules/icalendar/ while
its own links say /iCalendar/, and the plain reading missed it. Also notes
sites that shut out AI crawlers by name, which a discovery routine must skip.
Read only; exits 1 when any address is disallowed.
"""

import argparse
import json
import os
import re
import sys
import time
from urllib.parse import urlsplit

import requests

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from scrapers.http_headers import BROWSER_HEADERS  # noqa: E402

AI_NAMES = {'claudebot', 'anthropic-ai', 'claude-web', 'claude-user', 'gptbot'}
READ_PATHS = {'tribe': '/wp-json/tribe/events/v1/events'}


def parse_robots(text):
    """{agent: [(allow, pattern)]}, plus the '*' crawl delay."""
    groups, agents, in_rules, delay = {}, [], False, None
    for line in text.splitlines():
        key, _, value = line.split('#')[0].partition(':')
        key, value = key.strip().lower(), value.strip()
        if key == 'user-agent':
            if in_rules:
                agents, in_rules = [], False
            agents.append(value.lower())
            groups.setdefault(value.lower(), [])
        elif key in ('allow', 'disallow'):
            in_rules = True
            for a in agents:
                if value:
                    groups[a].append((key == 'allow', value))
        elif key == 'crawl-delay':
            in_rules = True
            if '*' in agents:
                delay = value
    return groups, delay


def verdict(rules, path):
    """The longest matching rule wins; allow wins a tie. (allowed, rule)."""
    best = (0, True, '')
    for allow, pattern in rules:
        regex = re.escape(pattern).replace(r'\*', '.*')
        regex = regex[:-2] + '$' if regex.endswith(r'\$') else regex
        if re.match(regex, path, re.I) and (len(pattern), allow) > best[:2]:
            best = (len(pattern), allow, pattern)
    return best[1], best[2]


def read_path(feed):
    """The path and query this feed is really fetched at."""
    parts = urlsplit(feed['url'])
    path = READ_PATHS.get(feed['format']) or parts.path or '/'
    query = parts.query
    if feed['format'] == 'squarespace':
        query = 'format=json'
    return path + ('?' + query if query else '')


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--area', required=True)
    args = ap.parse_args()
    with open(os.path.join(REPO, 'config', f'{args.area}.json'), encoding='utf-8') as f:
        scrapers = json.load(f).get('scrapers', [])
    hosts, bad = {}, 0
    for feed in filter(None, ((s.get('options') or {}).get('feed') for s in scrapers)):
        root = '{0.scheme}://{0.netloc}'.format(urlsplit(feed['url']))
        if root not in hosts:
            try:
                r = requests.get(root + '/robots.txt', headers=BROWSER_HEADERS, timeout=20)
                hosts[root] = (r.status_code, r.text if r.status_code == 200 else '')
            except requests.RequestException as e:
                hosts[root] = (type(e).__name__, '')
            time.sleep(1)
        status, text = hosts[root]
        groups, delay = parse_robots(text)
        allowed, rule = verdict(groups.get('*', []), read_path(feed))
        shut = sorted(n for n in AI_NAMES if any(not a and p == '/' for a, p in groups.get(n, [])))
        notes = [f'robots.txt {status}'] if status != 200 else []
        notes += [f'rule {rule}'] if rule else []
        notes += [f'crawl delay {delay}, feed waits {feed.get("crawl_delay", 0)}'] if delay else []
        notes += ['shuts out ' + ', '.join(shut)] if shut else []
        bad += not allowed
        print(f"{'ok      ' if allowed else 'DISALLOW'} {feed['id']:28s} {'; '.join(notes)}")
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
