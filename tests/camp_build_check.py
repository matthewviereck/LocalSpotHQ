"""An independent check of a "Build my summer" result.

It shares no code with the builder (LOGIC_JS in pipeline/camps.py) on purpose.
Weeks, ages, day types, prices and the family's limits are all worked out
again here, in Python, straight from camps.json and the request. The builder
only hands over its answer.

check(data, req, hand, res) returns a list of problems (empty when the plan
holds). best_possible(...) is a small exact oracle for requests without
camp rules that couple weeks (blocks of weeks) or a per camp limit, used to
show the builder fills as many weeks as can be filled, as cheaply as can be.

The request, as the page sends it to the builder:
  kids    [age, ...]             one entry per child, age this summer
  weeks   [grid index, ...]      weeks that need camp
  day     'full' | 'half' | 'either'
  budget  number or None         whole season, all children
  miles   number or None         farthest drive
  towns   [town, ...] or None    only these towns
  together bool                  siblings at the same camp where it can
  cap     number or None         most weeks for one child at one camp
hand is the parent's own picks, {camp id: [Monday, ...]}.
"""

from datetime import date, timedelta
from itertools import combinations


def grid_mondays(data):
    first = date.fromisoformat(data['grid_start'])
    return [(first + timedelta(days=7 * i)).isoformat() for i in range(int(data['grid_weeks']))]


def weeks_run(camp, data):
    """Grid indexes a camp runs. Last season's Mondays count as the same
    week of summer this season (52 weeks on, so Monday stays Monday)."""
    if camp.get('weeks_year') is None:
        return set()
    years = int(data['season']) - int(camp['weeks_year'])
    where = {m: i for i, m in enumerate(grid_mondays(data))}
    out = set()
    for monday in camp.get('weeks', []):
        moved = (date.fromisoformat(monday) + timedelta(weeks=52 * years)).isoformat()
        if moved in where:
            out.add(where[moved])
    return out


def ages_for(camp, day):
    """(youngest, oldest) the camp takes for that day type, or None when it
    posts no ages. A missing end means no limit that way."""
    lo = camp.get(f'{day}_age_min', camp.get('age_min')) if day else camp.get('age_min')
    hi = camp.get(f'{day}_age_max', camp.get('age_max')) if day else camp.get('age_max')
    if camp.get('age_min') is None and camp.get('age_max') is None:
        return None
    return (lo if lo is not None else 0, hi if hi is not None else 99)


def takes(camp, day, age):
    span = ages_for(camp, day)
    return span is not None and span[0] <= age <= span[1]


def offers(camp, day):
    return camp.get('day') == day or camp.get('day') == 'both'


def day_allowed(mode, day):
    return mode == 'either' or mode == day


def week_price(camp, day):
    if day == 'half' and camp.get('price_half') is not None:
        return camp['price_half']
    return camp.get('price_week')


def place_allowed(camp, req):
    if req.get('miles') is not None and camp['miles'] > req['miles']:
        return False
    if req.get('towns') is not None and camp['town'] not in req['towns']:
        return False
    return True


def check(data, req, hand, res):
    problems = []
    camps = {c['id']: c for c in data['camps']}
    mondays = grid_mondays(data)
    index = {m: i for i, m in enumerate(mondays)}
    kids, need = req['kids'], set(req['weeks'])
    plan = res['plan']

    if len(plan) != len(kids) or any(len(row) != len(mondays) for row in plan):
        return ['plan is not one row of grid weeks per child']

    hand_weeks = {(cid, m) for cid, ms in hand.items() for m in ms}
    picks = {(cid, m) for cid, ms in res['picks'].items() for m in ms}
    added = {(cid, m) for cid, ms in res['added'].items() for m in ms}

    # The parent's own picks are never touched.
    for cw in sorted(hand_weeks - picks):
        problems.append(f'hand pick {cw} was removed')
    if added & hand_weeks:
        problems.append(f'hand picks listed as added by the build: {sorted(added & hand_weeks)}')
    if picks != hand_weeks | added:
        problems.append('picks are not the hand picks plus what the build added')

    # Every plan cell is either a hand pick or a built placement, one camp per child per week.
    built_cells = {}
    assigned_hand = {}
    for k, row in enumerate(plan):
        for w, cell in enumerate(row):
            if cell is None:
                continue
            cw = (cell['id'], mondays[w])
            if cell['hand']:
                if cw not in hand_weeks:
                    problems.append(f'child {k} week {w}: marked as a hand pick but it is not one')
                if cw in assigned_hand:
                    problems.append(f'hand pick {cw} given to two children')
                assigned_hand[cw] = k
            else:
                built_cells[(k, w)] = cell
    for b in res['built']:
        w = index.get(b['iso'])
        cell = built_cells.get((b['k'], w))
        if w is None or cell is None or cell['id'] != b['id'] or cell['day'] != b['day']:
            problems.append(f'built entry {b} does not match the plan')
    if len(res['built']) != len(built_cells):
        problems.append('built list and plan disagree on how many placements were made')
    if {(c['id'], mondays[w]) for (k, w), c in built_cells.items()} - picks:
        problems.append('a built placement is missing from the picks')
    if added - {(c['id'], mondays[w]) for (k, w), c in built_cells.items()}:
        problems.append('a camp week was added with no child placed there')
    floating = {(f['id'], f['iso']) for f in res['floating']}
    if floating != hand_weeks - set(assigned_hand):
        problems.append('floating hand picks are not exactly the hand picks given to no child')

    # Each built placement keeps to the camp's facts and the family's limits.
    per_camp = {}
    for (k, w), cell in sorted(built_cells.items()):
        c = camps.get(cell['id'])
        where = f"child {k} week {w} ({cell['id']})"
        if c is None:
            problems.append(f'{where}: no such camp')
            continue
        if c.get('weeks_year') is None:
            problems.append(f'{where}: camp posts no dates and must stay out of the build')
        if w not in weeks_run(c, data):
            problems.append(f'{where}: camp does not run that week')
        if w not in need:
            problems.append(f'{where}: week was not asked for')
        if cell['day'] not in ('full', 'half') or not offers(c, cell['day']):
            problems.append(f'{where}: camp has no {cell["day"]} day')
        if not day_allowed(req['day'], cell['day']):
            problems.append(f'{where}: {cell["day"]} day but the family asked for {req["day"]}')
        if not takes(c, cell['day'], kids[k]):
            problems.append(f'{where}: does not take a {kids[k]} year old')
        if not place_allowed(c, req):
            problems.append(f'{where}: outside the distance or towns chosen')
        if req.get('budget') is not None and week_price(c, cell['day']) is None:
            problems.append(f'{where}: no price posted, so it cannot be held to the budget')
        per_camp.setdefault((k, cell['id']), []).append(w)

    # Camp rules and the per camp limit, for every child and camp the build used.
    for (k, cid), built_weeks in per_camp.items():
        c = camps[cid]
        at_camp = [w for w in range(len(mondays)) if plan[k][w] and plan[k][w]['id'] == cid]
        if c.get('whole_session') and set(at_camp) != weeks_run(c, data):
            problems.append(f'child {k} at {cid}: whole session camp but not every week of it')
        if c.get('min_weeks') and len(at_camp) < c['min_weeks']:
            problems.append(f'child {k} at {cid}: sold in blocks of {c["min_weeks"]}, has {len(at_camp)}')
        if req.get('cap') is not None and len(at_camp) > req['cap']:
            problems.append(f'child {k} at {cid}: {len(at_camp)} weeks, over the limit of {req["cap"]}')

    # Money, worked out again: hand picks at the camp's week price, built
    # placements at the price for the day type chosen.
    hand_cost = hand_unpriced = 0
    for cid, m in hand_weeks:
        p = camps[cid].get('price_week') if cid in camps else None
        if p is None:
            hand_unpriced += 1
        else:
            hand_cost += p
    built_cost = built_unpriced = 0
    for (k, w), cell in built_cells.items():
        c = camps.get(cell['id'])
        p = week_price(c, cell['day']) if c else None
        if p is None:
            built_unpriced += 1
        else:
            built_cost += p
    if res['cost'] != hand_cost + built_cost:
        problems.append(f"cost {res['cost']} but the picks come to {hand_cost + built_cost}")
    if res['unpriced'] != hand_unpriced + built_unpriced:
        problems.append(f"unpriced {res['unpriced']} but {hand_unpriced + built_unpriced} weeks have no price")
    if req.get('budget') is not None:
        if hand_cost <= req['budget'] and hand_cost + built_cost > req['budget']:
            problems.append(f"over budget: {hand_cost + built_cost} against {req['budget']}")
        if hand_cost > req['budget'] and built_cost > 0:
            problems.append('hand picks were already over budget, yet the build added priced weeks')

    filled = sum(1 for k in range(len(kids)) for w in need if plan[k][w] is not None)
    if res['filled'] != filled:
        problems.append(f"filled {res['filled']} but {filled} asked for weeks have a camp")
    if res['slots'] != len(kids) * len(need):
        problems.append('slots is not children times weeks asked for')
    together = sum(1 for w in range(len(mondays))
                   if all(plan[k][w] for k in range(len(kids)))
                   and len({plan[k][w]['id'] for k in range(len(kids))}) == 1) if len(kids) > 1 else 0
    if res['together'] != together:
        problems.append(f"together {res['together']} but {together} weeks have every child at one camp")
    return problems


def best_possible(data, req):
    """Exact best (filled, unpriced, cost) for a request with no hand picks,
    no per camp limit and no siblings rule. Camps sold in blocks of weeks are
    not modelled, so the caller makes sure none is in reach. Every child week
    is then its own choice except whole session camps, which are tried in
    every combination."""
    assert not req.get('cap') and not req.get('together')
    need = sorted(set(req['weeks']))
    budget = req.get('budget')

    def options(age, w):
        out = []
        for c in data['camps']:
            if c.get('weeks_year') is None or w not in weeks_run(c, data) or not place_allowed(c, req):
                continue
            for day in ('full', 'half'):
                if not offers(c, day) or not day_allowed(req['day'], day) or not takes(c, day, age):
                    continue
                if req['day'] == 'either' and day == 'half' and offers(c, 'full') and takes(c, 'full', age):
                    continue  # with either, a camp that offers both goes full day
                p = week_price(c, day)
                if budget is not None and p is None:
                    continue
                assert not c.get('min_weeks') or c['min_weeks'] <= 1, 'blocks of weeks are not modelled'
                out.append((c, day, p))
        return out

    per_kid_blocks = []
    for age in req['kids']:
        blocks = []
        for c in data['camps']:
            if not c.get('whole_session'):
                continue
            ws = weeks_run(c, data)
            choices = [o for o in options(age, min(ws)) if o[0] is c] if ws and ws <= set(need) else []
            if choices:
                blocks.append((ws, choices[0][2]))
        per_kid_blocks.append(blocks)

    best = None
    def choose(k, taken):
        nonlocal best
        if k == len(req['kids']):
            score = settle(taken)
            if score is not None and (best is None or better(score, best)):
                best = score
            return
        blocks = per_kid_blocks[k]
        for r in range(len(blocks) + 1):
            for combo in combinations(blocks, r):
                weeks = [w for ws, _ in combo for w in ws]
                if len(weeks) != len(set(weeks)):
                    continue
                choose(k + 1, taken + [(k, combo)])

    def settle(taken):
        fixed_cost = fixed_unpriced = fixed_filled = 0
        busy = set()
        for k, combo in taken:
            for ws, p in combo:
                busy |= {(k, w) for w in ws}
                fixed_filled += len(ws)
                if p is None:
                    fixed_unpriced += len(ws)
                else:
                    fixed_cost += p * len(ws)
        if budget is not None and fixed_cost > budget:
            return None
        singles = []
        for k, age in enumerate(req['kids']):
            for w in need:
                if (k, w) in busy:
                    continue
                opts = [o for o in options(age, w) if not o[0].get('whole_session')]
                priced = [o[2] for o in opts if o[2] is not None]
                if priced:
                    singles.append((min(priced), False))
                elif opts:
                    singles.append((0, True))
        if budget is None:
            unpriced = sum(1 for p, u in singles if u)
            return (fixed_filled + len(singles), -(fixed_unpriced + unpriced),
                    -(fixed_cost + sum(p for p, u in singles)))
        left, n, spent = budget - fixed_cost, 0, 0
        for p, _ in sorted(singles):
            if spent + p > left:
                break
            spent += p
            n += 1
        return (fixed_filled + n, -fixed_unpriced, -(fixed_cost + spent))

    def better(a, b):
        return a > b

    choose(0, [])
    filled, neg_unpriced, neg_cost = best
    return {'filled': filled, 'unpriced': -neg_unpriced, 'cost': -neg_cost}
