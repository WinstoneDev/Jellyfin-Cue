"""Tables of the section "Judged by a viewer", from the times in paper/data/answers.csv.

An answer is a time set or accepted by the viewer. An empty cell means that nothing was proposed, or that nobody
has judged this side. Run: python score.py
"""
import csv
from pathlib import Path

DATA = Path(__file__).parent.parent / 'paper' / 'data' / 'answers.csv'
ROLES = 'recap', 'opening', 'credits'
NEW = 'Dark', 'Andor'                                        # judged after the rules were frozen
BLIND = 'Chernobyl', 'Money Heist'                           # marked by the viewer before seeing any proposal
COVER, OUTSIDE, SHORT = .8, 5, 15                            # share to cover, seconds allowed outside, shortest opening compared
PAUSE = 12                                                   # longest passage between a recap and the opening that is no scene


def rows():
    number = lambda v: float(v) if v else None
    with open(DATA, encoding='utf8') as f:
        return [{k: v if k in ('series', 'episode', 'role', 'present') else number(v) for k, v in r.items()} for r in csv.DictReader(f)]


def span(row, name=''):
    return row[name + 'start'], row[name + 'end']


def edges(table, name):
    """Segments found and that exist, false ones among the absent, then for each side the ends within 1 s, 3 s, and judged."""
    here = [r for r in table if r['present'] == 'yes']
    sides = []
    for side in ('start', 'end'):
        judged = [r for r in here if r[side] is not None]
        off = [abs(r[f'{name}_{side}'] - r[side]) for r in judged if r[f'{name}_{side}'] is not None]
        sides += [sum(d <= 1 for d in off), sum(d <= 3 for d in off), len(judged)]
    absent = [r for r in table if r['present'] == 'no']
    return (sum(r[name + '_start'] is not None for r in here), len(here), sum(r[name + '_start'] is not None for r in absent), len(absent), *sides)


def useful(table, name, allowed=OUTSIDE):
    """Segments a viewer could skip, those that exist, proposals that match none, seconds of the proposals outside."""
    good = false = 0
    lost = 0.
    for r in table:
        a, b = span(r, name + '_')
        if a is None:
            continue
        if r['present'] == 'no':
            false, lost = false + 1, lost + b - a
            continue
        first, last = span(r)
        last = first + 30 if last is None else last
        credits = r['role'] == 'credits'                     # the file may end on a logo or on black: only the start counts
        before, after = max(0, min(b, first) - a), 0 if credits else max(0, b - max(last, a))
        if r['role'] == 'opening':
            before = max(0, before - r.get('free', 0))
        elif r['role'] == 'recap':
            after = max(0, after - r.get('free', 0))
        outside = before + after
        share = max(0, min(b, last) - max(a, first)) / (last - first)
        lost += outside
        ok = outside <= allowed and share >= (.5 if credits else COVER)
        good, false = good + ok, false + (not ok and share < .1)
    return good, sum(r['present'] == 'yes' for r in table), false, lost


def cost(row, name):
    """Seconds of story inside the proposal, then seconds of the true segment left to watch.

    What follows the end of the credits is not counted: the file may end on a logo or on black. A side that nobody
    judged is taken from the proposal."""
    a, b = span(row, name + '_')
    if row['present'] == 'no':
        return (0., 0.) if a is None else (b - a, 0.)
    first, last = span(row)
    if a is None:
        return 0., max(0., last - first) if None not in (first, last) else 0.
    first, last = a if first is None else first, b if last is None else last
    inside = max(0., min(b, last) - max(a, first))
    after = 0. if row['role'] == 'credits' else max(0., b - max(last, a))
    return max(0., min(b, first) - a) + after, max(0., last - first) - inside


def without_pause(table):
    """The same answers, with the passage between a recap and an opening that follows closely counted for neither."""
    at = {(r['series'], r['episode'], r['role']): r for r in table}
    out = []
    for r in table:
        cap, opening = (at.get((r['series'], r['episode'], role)) for role in ('recap', 'opening'))
        pause = opening['start'] - cap['end'] if cap and opening and cap['end'] and opening['start'] else 0
        near = r['role'] in ('recap', 'opening') and 0 < pause <= PAUSE
        out.append(dict(r, free=pause if near else 0))
    return out


def compared(r):
    """Intro Skipper leaves out openings under 15 s by default."""
    return r['role'] != 'opening' or None in span(r) or r['end'] - r['start'] >= SHORT


if __name__ == '__main__':
    everything = rows()
    table = [r for r in everything if r['series'] not in BLIND]  # Intro Skipper was not run on the blind series
    for name, series in (('frozen', NEW), ('final', ('Mr Robot', 'Dexter', *NEW)), ('frozen', BLIND), ('final', BLIND)):
        print(name, '| found, false, then start and end: within 1 s, within 3 s, judged')
        for s in series:
            for role in ROLES:
                n = edges([r for r in everything if r['series'] == s and r['role'] == role], name)
                print(f'  {s:12s}{role:8s} {n[0]}/{n[1]}  {n[2]}/{n[3]}  {n[4]} {n[5]} /{n[6]}  {n[7]} {n[8]} /{n[9]}')
    for name, series in (('frozen', (*NEW, *BLIND)), ('final', ('Mr Robot', 'Dexter', *NEW, *BLIND))):
        print(name, '| seconds of story skipped: recaps, openings, credits, all, worst episode | seconds left to watch')
        for s in series:
            here = [(r, *cost(r, name)) for r in everything if r['series'] == s]
            episode = {}
            for r, lost, _ in here:
                episode[r['episode']] = episode.get(r['episode'], 0) + lost
            worst = max(episode, key=episode.get)
            print(f'  {s:12s}', *(f'{sum(lost for r, lost, _ in here if r["role"] == role):6.1f}' for role in ROLES),
                  f'{sum(episode.values()):6.1f}  {episode[worst]:.1f} ({worst})  | {sum(left for *_, left in here):.1f}')
    skipper = 'skipper_default', 'skipper_recaps', 'skipper_no_chapters'
    for title, part, names in (('new series, pause left out', [r for r in without_pause(table) if r['series'] in NEW], ('frozen', *skipper)),
                               ('all, pause left out', [r for r in without_pause(table) if compared(r)], ('final', *skipper)),
                               ('new series', [r for r in table if r['series'] in NEW], ('frozen', *skipper)),
                               ('all', [r for r in table if compared(r)], ('final', *skipper)),
                               ('all, short titles too', table, ('final', *skipper))):
        for allowed in (OUTSIDE, 2 * OUTSIDE):
            print(f'{title}, {allowed} s allowed outside | useful, exist, false or misplaced, seconds outside')
            for name in names:
                print(f'  {name:20s}', '  '.join('{} {}/{} {} {:.0f} s'.format(role, *useful([r for r in part if r['role'] == role], name, allowed)) for role in ROLES))
