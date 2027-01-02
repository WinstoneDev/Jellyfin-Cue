"""First measurements on real seasons. Run: python real.py <folder with one sub-folder per season>

Needs ffmpeg and ffprobe on the path. Fingerprints are cached; the files are only read.
Chapters named OP, ED or Recap, when present, serve as a reference made by someone else.
"""
import itertools
import json
import re
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path
import experiments as ex                                     # first: it sets the thread count
import core
import picture
import numpy as np

CACHE = ex.CACHE / 'real'
CENTRE = (core.WINDOW / 2 - core.LAG * core.HOP / 2) / core.RATE
VIDEO = {'.mkv', '.mp4', '.avi', '.m4v'}

CHAPTER_ROLES = {
    'recap': re.compile(r'\b(recap|previously|r[eé]sum[eé]|resumen)\b', re.I),
    'opening': re.compile(r'\b(op|opening|intro|g[eé]n[eé]rique(?:\s+de\s+d[eé]but)?|t[ií]tulos|vorspann)\b', re.I),
    'credits': re.compile(r'\b(ed|ending|credits|outro|g[eé]n[eé]rique\s+de\s+fin|cr[eé]ditos|abspann)\b', re.I),
}


def chapters(path):
    """Chapter list (title, start, end) from ffprobe, or empty list."""
    info = subprocess.run(['ffprobe', '-v', 'error', '-show_chapters', '-of', 'json', str(path)],
                          capture_output=True, check=True).stdout
    return [(c.get('tags', {}).get('title', ''), float(c['start_time']), float(c['end_time']))
            for c in json.loads(info).get('chapters', [])]


def is_periodic(chaps):
    """True if chapters look auto-generated at a fixed spacing (e.g. every 5 or 10 minutes)."""
    if len(chaps) < 4:
        return False
    lengths = np.array([b - a for _, a, b in chaps[:-1] if b - a > 30], float)
    return len(lengths) >= 3 and float(lengths.std() / max(lengths.mean(), 1.)) < .05


def named_chapters(chaps):
    """Map of role -> (start, end) from non-periodic named chapters."""
    if not chaps or is_periodic(chaps):
        return {}
    out = {}
    for title, a, b in chaps:
        for role, pattern in CHAPTER_ROLES.items():
            if role not in out and b - a >= 5 and pattern.search(title or ''):
                out[role] = (float(a), float(b))
    return out


def sync_blocks(found, count):
    """Synchronized opening-like block lags using core.align() across all pairs."""
    edges, lags = [], []
    best = {}
    for q in range(count):
        for _, a, b, ref, lag in found[q]:
            if b - a >= 100 and a < 9000 and ref != q:
                pair = (min(q, ref), max(q, ref))
                signed = lag if q < ref else -lag
                if pair not in best or b - a > best[pair][0]:
                    best[pair] = (b - a, signed)
    for pair, (_, lag) in sorted(best.items()):
        edges.append(pair)
        lags.append(lag)
    if len(edges) < 3:
        return np.zeros(count), [], list(range(count))
    return core.align(count, edges, lags)


def load(path):
    """Fingerprint at two phases, and chapters, of one file."""
    saved = CACHE / f'{path.parent.name[:24]}__{path.stem[:60]}.npz'
    if not saved.exists():
        raw = subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-i', str(path), '-map', '0:a:0', '-ac', '1',
                              '-ar', str(core.RATE), '-f', 's16le', '-'], capture_output=True, check=True).stdout
        info = subprocess.run(['ffprobe', '-v', 'error', '-show_chapters', '-of', 'json', str(path)],
                              capture_output=True, check=True).stdout
        chapters = [(c.get('tags', {}).get('title', ''), float(c['start_time']), float(c['end_time']))
                    for c in json.loads(info).get('chapters', [])]
        x = np.frombuffer(raw, '<i2') / 32768
        np.savez(saved, m=core.fingerprint(x).astype('f4'),
                 half=core.fingerprint(x[core.HOP // 2:core.HOP // 2 + 600 * core.RATE]).astype('f4'),
                 chapters=json.dumps(chapters))
    z = np.load(saved)
    return z['m'], z['half'], json.loads(str(z['chapters']))


def spans(mask, shortest=1):
    edge = np.flatnonzero(np.diff(np.r_[False, mask, False])).reshape(-1, 2)
    return [(float(a / 10 + CENTRE), float((b - 1) / 10 + CENTRE)) for a, b in edge if b - a >= shortest]


def calibrate(seasons):
    """Tempering and false segments on pairs of episodes from different series."""
    names = sorted(seasons)
    groups = names[::2], names[1::2]
    scores = [[core.log_ratio(a[600 * k:600 * k + 3000], b[d:d + 3000], ex.P1)
               for u, v in itertools.combinations(group, 2)
               for k, (a, b) in enumerate(zip([e[0] for e in seasons[u]][:8], [e[0] for e in seasons[v]][:8]))
               for d in range(1000, min(12000, len(b) - 3000), 200)] for group in groups]
    eta = core.temper(np.concatenate(scores[0]))
    return dict(eta=eta, alignments=len(scores[1]), false={
        str(alpha): [sum(bool(core.segments(z * f, np.log(3000 / alpha))) for z in scores[1]) for f in (1., eta)]
        for alpha in (.01, .1, 1)})


def season(episodes, eta):
    prints = [m for m, _, _ in episodes]
    n, t = len(prints), time.process_time()
    found, info = ex.match_season(prints, eta)
    more, _ = ex.match_season(prints, eta, [h for _, h, _ in episodes], 2)
    seconds = time.process_time() - t
    out = []
    for q in range(n):
        runs = [(a, b, ref) for _, a, b, ref, _ in found[q] + more[q]]
        mask = {role: np.zeros(len(prints[q]) + 1, bool) for role in ('block', 'recap', 'source', 'neutral')}
        for (a, b, _), role in zip(runs, core.run_roles(runs, q, len(prints[q]) + 1, n)):
            mask[role][a:b] = True
        out.append({role: spans(v) for role, v in mask.items()})
        crowd = lambda s: len({ref for a, b, ref in runs if min(b / 10, s[1]) - max(a / 10, s[0]) > (s[1] - s[0]) / 2})
        out[-1]['wide'] = [s for s in out[-1]['block'] if 2 * crowd(s) >= n - 1]
    return out, dict(episodes=n, hours=sum(map(len, prints)) / 36000, seconds=seconds, candidates=info['candidates'],
                     silent=[float(max((b - a + .1 for a, b in spans(core.silent(m[core.LAG:]))), default=0))
                             for m in prints])


def against_chapters(result, episodes):
    """Distance from each OP or ED chapter to the block that covers most of it."""
    report = {}
    for label in ('OP', 'ED'):
        errors, of = [], 0
        for roles, (_, _, chapters) in zip(result, episodes):
            for title, a, b in chapters:
                if title != label:
                    continue
                of += 1
                best = max(roles['block'], key=lambda s: min(s[1], b) - max(s[0], a), default=(0, 0))
                if min(best[1], b) - max(best[0], a) > .5 * (b - a):
                    errors.append((best[0] - a, best[1] - b))
        if of:
            e = np.array(errors).reshape(-1, 2)
            report[label] = dict(found=len(e), of=of, median=np.median(e, 0).tolist(),
                                 low=e.min(0).tolist(), high=e.max(0).tolist())
    return report


def cues(roles, cards, length, again=None):
    """Opening and credits of one episode from the audio blocks and the credits cards.

    Sound alone is trusted only near the end of the file. It never moves the start read in the picture: a theme may
    begin under the last scene. An earlier start heard in the sound is returned apart, for a button or a person.
    again: start and last picture of credits whose ground is shared by the season (picture.repeated).
    """
    if again and cards:
        cards = min(again[0], cards[0]), cards[1]
    early = [b for b in roles['block'] if 12 <= b[1] - b[0] <= 130 and b[0] < .35 * length]
    late = [b for b in roles['block'] if 20 <= b[1] - b[0] <= 180 and b[0] > .7 * length]
    if 'wide' in roles:
        early = [b for b in early if b in roles['wide']]
    opening = max(early, key=lambda b: b[1] - b[0], default=None)
    if cards is None:
        last = next((b for b in reversed(late) if b[1] > length - 180), None)
        if again and last and last[0] < again[1] and last[1] > again[0]:
            earlier = last[0] if last[0] < again[0] - 10 else None
            return dict(opening=opening, credits=(again[0], max(last[1], again[1])), source='both', earlier=earlier)
        if again and again[1] - again[0] >= 10:
            return dict(opening=opening, credits=again, source='picture', earlier=None)
        return dict(opening=opening, credits=last, source=last and 'audio', earlier=None)
    heard = [b for b in late if b[0] < cards[1] and b[1] > cards[0] - 5]
    earlier = min((b[0] for b in heard if b[0] < cards[0] - 10), default=None)
    return dict(opening=opening, credits=cards, source='both' if heard else 'picture', earlier=earlier)


def keep_openings(openings):
    """Drop audio openings whose length departs from the season's shared opening.

    Isolated early blocks are already excluded by wide. Here a brief quote of the theme
    inside a scene (much shorter than the season's median opening) is also rejected, and
    seasons where fewer than half the episodes share an opening keep none.
    """
    durs = [b - a for o in openings if o is not None for a, b in [o]]
    if len(durs) < max(2, len(openings) // 2):
        return [None] * len(openings)
    med = float(np.median(durs))
    return [o if o is not None and .5 * med <= o[1] - o[0] <= 1.5 * med else None
            for o in openings]


if __name__ == '__main__':
    CACHE.mkdir(parents=True, exist_ok=True)
    files = {d.name: sorted(f for f in d.rglob('*') if f.suffix in VIDEO) for d in sorted(Path(sys.argv[1]).iterdir()) if d.is_dir()}
    files = {name: f for name, f in files.items() if len(f) > 1}
    with ProcessPoolExecutor(4) as pool:
        seasons = {name: list(pool.map(load, f)) for name, f in files.items()}
    null = calibrate(seasons)
    print('calibration', json.dumps(null), flush=True)
    picture.CACHE.mkdir(parents=True, exist_ok=True)
    report = {}
    for name, episodes in seasons.items():
        result, info = season(episodes, null['eta'])
        with ThreadPoolExecutor(3) as pool:
            cards = [c for c, _ in pool.map(picture.credits, files[name])]
        found = [cues(o, c, len(e[0]) / 10) for o, c, e in zip(result, cards, episodes)]
        report[name] = dict(info, chapters=against_chapters(result, episodes), cues=found)
        print('\n##', name[:40], json.dumps({k: v for k, v in report[name].items() if k not in ('cues', 'silent')}), flush=True)
        for f, roles, c in zip(files[name], result, found):
            opening, end = c['opening'], c['credits']
            line = lambda role, least: ' '.join(f'{a:.0f}-{b:.0f}' for a, b in roles[role] if b - a >= least)
            print(f"{f.stem[:26]:26s} OPENING {opening and [round(v, 1) for v in opening]} CREDITS {end and [round(v, 1) for v in end]} {c['source']} {c['earlier'] and round(c['earlier'], 1)} | BLOCK {line('block', 5)} | RECAP {line('recap', 0)[:110]} | NEUTRAL {line('neutral', 8)[:60]}")
    (CACHE / 'report.json').write_text(json.dumps(dict(calibration=null, seasons=report), indent=1))
