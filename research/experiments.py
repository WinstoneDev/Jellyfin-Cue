"""Every number and curve in paper/cue.tex. Run: python experiments.py [name ...]"""
import os
for _n in ('OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'OMP_NUM_THREADS'):
    os.environ[_n] = '1'
import itertools
import json
import math
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import numpy as np
import core
import synth

DATA = Path(__file__).parent.parent / 'paper' / 'data'
CACHE = Path(__file__).parent / '.cache'
P1 = .25             # design flip probability
SETTINGS = {'long': (4096, 4), 'short': (2048, 2)}


def table(name, header, rows):
    (DATA / f'{name}.dat').write_text(
        '\n'.join([' '.join(header)] + [' '.join(f'{v:.6g}' if not isinstance(v, str) else v for v in r)
                                        for r in rows]) + '\n')


def keep(name, **values):
    path = DATA / 'numbers.json'
    old = json.loads(path.read_text()) if path.exists() else {}
    old[name] = values
    path.write_text(json.dumps(old, indent=1, sort_keys=True) + '\n')
    print(name, json.dumps(values)[:3000], flush=True)


def flips(x, y):
    return ((x > 0) != (y > 0)).mean()


def signal():
    """Flip law on additive noise, codecs and misalignment."""
    rng = np.random.default_rng(1)
    theme, noise = synth.music(rng, 240), synth.scene(rng, 240)
    clean = core.fingerprint(theme)[10:]
    rows = []
    for db in range(-9, 31, 3):
        other = core.fingerprint(theme + noise * 10 ** (-db / 20))[10:]
        pearson, copula = [], []
        for b in range(core.BITS):
            u, v = clean[:, b] - np.median(clean[:, b]), other[:, b] - np.median(other[:, b])
            pearson.append(core.flip_probability(np.corrcoef(u, v)[0, 1]))
            copula.append(core.flip_probability(core.copula_correlation(u, v)))
        rows.append((db, flips(clean, other), np.mean(copula), np.mean(pearson)))
    table('flips', ('snr', 'measured', 'copula', 'pearson'), rows)
    coded = {}
    for name, rate in (('aac', '128k'), ('aac', '64k'), ('ac3', '192k'), ('libopus', '64k'), ('libmp3lame', '96k')):
        y = synth.codec(theme, name, rate)
        # Remove the codec delay to isolate coding loss.
        n = 1 << 18
        c = np.fft.irfft(np.fft.rfft(y[:n]) * np.conj(np.fft.rfft(theme[:n])))
        lag = int(c.argmax())
        lag = lag - n if lag > n // 2 else lag
        y = y[lag:] if lag >= 0 else np.r_[np.zeros(-lag), y]
        m = core.fingerprint(y)[10:]
        k = min(len(m), len(clean))
        coded[name + rate] = round(flips(m[:k], clean[:k]), 4)
    offset = {}
    for name, (window, lag) in SETTINGS.items():
        still = core.fingerprint(theme, window, core.HOP, lag)[10:2000]
        offset[name] = [flips(core.fingerprint(theme[ms * 8:], window, core.HOP, lag)[10:2000], still)
                        for ms in range(0, 60, 10)]
    table('offset', ('ms', *offset), zip(range(0, 60, 10), *offset.values()))
    keep('signal', codec=coded, misaligned=offset, gap=max(abs(a - b) for _, a, b, _ in rows),
         pearson_gap=max(abs(a - b) for _, a, _, b in rows))


def words():
    """Lookup recall per frame against the no-probe law (1-p)^16, and null collisions."""
    rng = np.random.default_rng(12)
    theme, noise = synth.music(rng, 240), synth.scene(rng, 240)
    clean = core.fingerprint(theme)[10:]
    target = {t: w for t, _, w in core.words(clean)}
    rows = []
    for db in range(3, 34, 3):
        other = core.fingerprint(theme + noise * 10 ** (-db / 20))[10:]
        p = flips(clean, other)
        hit = []
        for probes in (0, 2, 4):
            got = np.zeros(len(other))
            for t, f, w in core.words(other, probes):
                got += w == target[t]
            hit.append(got.mean() / 2)
        rows.append((p, (1 - p) ** 16, *hit))
    table('words', ('p', 'law', 'probe0', 'probe2', 'probe4'), rows[::-1])
    body = [core.fingerprint(synth.scene(np.random.default_rng(300 + i), 600))[10:] for i in (0, 1)]
    a, b = ({t: np.bincount(w, minlength=65536) / len(m) for t, _, w in core.words(m)} for m in body)
    keep('words', collision=[float((a[t] * b[t]).sum() * 65536) for t in a],
         recall={f'{r[0]:.3f}': [round(v, 3) for v in r[1:]] for r in rows})


def white():
    """Effective number of bits when the 33 band energies are independent noise."""
    rng, means = np.random.default_rng(2), []
    for _ in range(12):
        e = rng.normal(size=(200002, core.BITS + 1))
        s = e[:, :-1] - e[:, 1:]
        m = s[1:] - s[:-1]
        means.append(((m[:100000] > 0) == (m[100001:200001] > 0)).reshape(-1, 200 * core.BITS).mean(1))
    # Correlations of white-noise margins: -1/2 to each band and time neighbour, 1/4 diagonally.
    diagonal = (2 / math.pi * math.asin(.25)) ** 2
    keep('white', law=1 / (1 + 4 / 9 + 4 * diagonal), measured=.25 / np.concatenate(means).var() / 6400)


def null():
    """Dependence between bits, tempering and false segments on unrelated soundtracks."""
    sound = [synth.scene(np.random.default_rng(100 + i), 900) for i in range(8)]
    result = {}
    for name, (window, lag) in SETTINGS.items():
        x = [core.fingerprint(s, window, core.HOP, lag)[10:] for s in sound]
        # Calibrate on the first four soundtracks, count false segments on the last four.
        groups = [[core.log_ratio(x[i][:3000], x[j][d:d + 3000], P1)
                   for i, j in itertools.combinations(g, 2) for d in range(0, 5900, 40)]
                  for g in (range(4), range(4, 8))]
        pooled = np.concatenate([q[:len(q) // 50 * 50] for q in groups[0]])
        eta = core.temper(pooled)
        agree = (pooled / 32 - math.log(2 * P1)) / math.log((1 - P1) / P1)
        out = {}
        for alpha in (.01, .1, 1):
            lam = math.log(3000 / alpha)
            out[str(alpha)] = [sum(bool(core.segments(q * f, lam)) for q in groups[1]) for f in (1., eta)]
        result[name] = dict(eta=eta, bits_per_frame=.25 / agree.reshape(-1, 50).mean(1).var() / 50,
                            diagonals=len(groups[1]), hours=sum(map(len, groups[1])) / 36000, false=out)
    keep('null', **result)


def detect():
    """Exact risk of the scan for an ideal agreement stream, and the two bounds."""
    M, rows, out = 1e9, [], {}
    lg = [0.]
    for i in range(1, 6001):
        lg.append(lg[-1] + math.log(i))
    lg = np.array(lg)
    for p in (.15, .25, .35):
        need = None
        for n in range(10, 1300):
            k = np.arange(n + 1)
            choose = lg[n] - lg[k] - lg[n - k]
            f0 = np.cumsum(np.exp(choose + n * math.log(.5)))
            f1 = np.cumsum(np.exp(choose + k * math.log(p) + (n - k) * math.log(1 - p)))
            false = -np.expm1(M * np.log1p(-np.minimum(f0, 1 - 1e-16)))
            risk = float(np.min(np.minimum(1, false + 1 - np.minimum(f1, 1))))
            if n % 20 == 0:
                rows.append((p, n, risk))
            if need is None and risk <= .01:
                need = n
        out[str(p)] = dict(exact=need, upper=math.ceil(core.sufficient_bits(p, M, .005, .005)),
                           lower=math.ceil(core.necessary_bits(p, M, .01)))
        table(f'detect{int(p * 100)}', ('n', 'risk'), [(n, r) for q, n, r in rows if q == p])
    keep('detect', **out)


def boundary():
    """Tail of the maximum-likelihood end point."""
    rng = np.random.default_rng(3)
    p, out = .25, {}
    for bits in (4, 8, 12):
        q = core.bhattacharyya(p) ** bits
        trials, half = 40000, 60
        s = np.empty((trials, 2 * half))
        for side, prob in ((0, 1 - p), (1, .5)):
            k = rng.binomial(bits, prob, (trials, half))
            s[:, side * half:(side + 1) * half] = k * math.log(2 * (1 - p)) + (bits - k) * math.log(2 * p)
        path = np.concatenate([np.zeros((trials, 1)), np.cumsum(s, 1)], 1)
        err = np.abs(path.argmax(1) - half)
        table(f'boundary{bits}', ('k', 'tail', 'bound'),
              [(k, max((err >= k).mean(), 1e-5), min(1, 2 * q ** k / (1 - q))) for k in range(1, 16)])
        out[str(bits)] = dict(mean=err.mean(), bound=2 * q / (1 - q) ** 2)
    keep('boundary', **out)


def geometry():
    n, rng, out = 10, np.random.default_rng(4), {}
    designs = {'path': [(i, i + 1) for i in range(n - 1)]}
    for name, jumps in (('ring', (1,)), ('neighbours', (1, 2)), ('spread', (1, 3)), ('spread3', (1, 3, 4)),
                        ('complete', (1, 2, 3, 4, 5))):
        designs[name] = sorted({tuple(sorted((i, (i + j) % n))) for i in range(n) for j in jumps})
    for name, edges in designs.items():
        err = []
        for _ in range(3000):
            fit = core.synchronize(n, edges, rng.normal(size=len(edges)))
            d = fit[:, None] - fit[None]
            err.append((d ** 2).sum() / (n * (n - 1)))
        out[name] = dict(edges=len(edges), exact=core.resistance(n, edges), measured=float(np.mean(err)),
                         floor=(n - 1) / len(edges))
    keep('geometry', **out)


def policy():
    """Conformal trims at series level, and the value of asymmetric endpoints."""
    rng = np.random.default_rng(5)
    def overruns(series, episodes):
        # Heavy-tailed series effect shared by its episodes.
        return rng.standard_t(3, (series, 1)) * .8 + rng.normal(0, .5, (series, episodes))
    cover = {}
    for k in (5, 9, 19, 39):
        for alpha in (.2, .1, .05):
            good = naive = 0
            for _ in range(4000):
                cal, new = overruns(k, 6), overruns(1, 6).max()
                good += new <= core.conformal_trim(cal.max(1), alpha)
                naive += new <= core.conformal_trim(cal.ravel(), alpha)
            cover[f'{k}/{alpha}'] = [good / 4000, naive / 4000, alpha * (k + 1) >= 1 - 1e-9]
    cost = {}
    for a in (1, 4, 19):
        total = np.zeros(4)
        offers = 0
        rng = np.random.default_rng(55)      # the same cases for every cost ratio
        for _ in range(4000):
            real = rng.beta(6, .5)
            sd = rng.uniform(.3, 3, 2)
            S, E = rng.normal(30, sd[0], 200), rng.normal(90, sd[1], 200)
            truth = rng.random() < real
            s, e = rng.normal(30, sd[0]), rng.normal(90, sd[1])
            def pay(j):
                if j is None:
                    return (e - s) * truth
                l, r = j
                if not truth:
                    return a * (r - l)
                return a * (max(s - l, 0) + max(r - e, 0)) + max(l - s, 0) + max(e - r, 0)
            clock = np.arange(0, 130, .1)
            inside = np.searchsorted(np.sort(S), clock, 'right') - np.searchsorted(np.sort(E), clock, 'right')
            best = core.action(real * inside / 200, a, 1)
            best = best and (best[0] / 10, best[1] / 10)
            offers += best is not None
            middle = (float(np.median(S)), float(np.median(E)))
            total += [pay(None), pay(middle), pay(middle if real > a / (a + 1) else None), pay(best)]
        cost[str(a)] = dict(zip(('never', 'median', 'gated', 'optimal'), (total / 4000).round(2).tolist()),
                            offered=offers / 4000)
    keep('policy', coverage=cover, cost=cost)


# End to end ------------------------------------------------------------------

EPISODES, LENGTH = 8, 1200


def episode_body(i):
    path = CACHE / f'body{i}.npy'
    if not path.exists():
        np.save(path, synth.scene(np.random.default_rng(1000 + i), LENGTH).astype('f4'))
    return path


def season():
    CACHE.mkdir(exist_ok=True)
    saved = CACHE / 'season.npz'
    if saved.exists():
        box = np.load(saved)
        return [box[f'a{i}'].astype(float) for i in range(EPISODES)], json.loads(str(box['truth']))
    with ProcessPoolExecutor(6) as pool:
        bodies = [np.load(p).astype(float) for p in pool.map(episode_body, range(EPISODES))]
    rng = np.random.default_rng(6)
    opening, closing = synth.music(rng, 45), synth.music(rng, 40)
    formats = [('aac', '128k'), ('ac3', '192k'), ('aac', '96k'), ('libopus', '64k')]
    audio, truth, bodystart, reused = [], [], [], []
    for i in range(EPISODES):
        parts, marks, clock = [], [], 0
        def put(x, label=None, **extra):
            nonlocal clock
            parts.append(x)
            if label:
                marks.append(dict(label=label, start=clock / synth.RATE, end=(clock + len(x)) / synth.RATE, **extra))
            clock += len(x)
        body = bodies[i]
        if i >= 2:
            for _ in range(6):
                src = int(rng.integers(0, i))
                size = int(rng.uniform(1.5, 6) * synth.RATE)
                at = int(rng.integers(200 * synth.RATE, 1000 * synth.RATE))
                bed = .25 * synth.music(rng, size / synth.RATE)[:size]
                put(bodies[src][at:at + size] + bed, 'recap', source=src)
                begin = (at + bodystart[src]) / synth.RATE
                reused.append((src, dict(label='source', start=begin, end=begin + size / synth.RATE)))
        cold = int(rng.uniform(20, 120) * synth.RATE)
        put(body[:cold])
        put(opening + (.35 * synth.speech(rng, 45) if i % 3 == 2 else 0), 'intro')
        bodystart.append(clock - cold)
        put(body[cold:])
        put(closing, 'credits')
        x = np.concatenate(parts) * rng.uniform(.3, 1)
        audio.append(synth.codec(x + .005 * rng.normal(size=len(x)), *formats[i % 4]))
        truth.append(marks)
    for src, mark in reused:
        truth[src].append(mark)
    np.savez(saved, truth=json.dumps(truth), **{f'a{i}': a.astype('f4') for i, a in enumerate(audio)})
    return audio, truth


def pair_segments(q, r, lag, eta, penalty):
    lo, hi = max(0, -lag), min(len(q), len(r) - lag)
    if hi - lo < 10:
        return []
    return [(a + lo, b + lo, v - penalty) for a, b, v in
            core.segments(eta * core.log_ratio(q[lo:hi], r[lo + lag:hi + lag], P1), penalty)]


def match_season(prints, eta, queries=None, phases=1, tile=30, floor=6):
    """Candidates by votes, then exact segmentation of each candidate diagonal.

    At phase zero (q, r) and (r, q) are the same test, but probes apply to the query only,
    so both directions vote and each alignment is segmented once. A shifted query is
    compared with earlier episodes only: its two directions are different tests, and
    recaps need the first.
    """
    index = core.Index(prints)
    total = sum(map(len, prints))
    penalty = core.segment_penalty(total, .01, phases)
    found, selected, collisions = [[] for _ in prints], set(), 0
    for q, m in enumerate(queries or prints):
        i, g = index.pairs(m)
        source = np.searchsorted(index.offset, g, 'right') - 1
        other = source < q if queries else source != q
        i, g, source = i[other], g[other], source[other]
        collisions += len(i)
        for shift in (0, tile // 2):
            value, at, count = np.unique((i + shift) // tile * (2 * total) + g - i + total,
                                         return_index=True, return_counts=True)
            for k in at[count >= floor]:
                ref, lag = int(source[k]), int(g[k] - i[k] - index.offset[source[k]])
                selected.add((q, ref, lag) if ref < q else (ref, q, -lag))
    for q, ref, lag in sorted(selected):
        for a, b, v in pair_segments((queries or prints)[q], prints[ref], lag, eta, penalty):
            found[q].append((v, a, b, ref, lag))
            if not queries:
                found[ref].append((v, a + lag, b + lag, q, -lag))
    return found, dict(candidates=len(selected), collisions=collisions, penalty=penalty)


def synchronized(found, truth, label):
    """Best run of each pair on one planted label, then robust alignment. Errors in frames."""
    best = {}
    for q, marks in enumerate(truth):
        m = next(m for m in marks if m['label'] == label)
        for v, a, b, ref, lag in found[q]:
            if q < ref and min(b, m['end'] * 10) - max(a, m['start'] * 10) > .5 * (b - a):
                best[q, ref] = max(best.get((q, ref), (0, 0)), (v, lag))
    edges = sorted(best)
    onset, kept, component = core.align(len(truth), edges, [best[e][1] for e in edges])
    true = np.array([next(m['start'] for m in marks if m['label'] == label) for marks in truth]) * 10
    error = onset - onset.mean() - true + true.mean()
    return dict(pairs=len(edges), kept=len(kept), components=len(set(component)), worst=float(np.abs(error).max()))


def endtoend():
    audio, truth = season()
    calibration = json.loads((DATA / 'numbers.json').read_text())['null']
    report = dict(hours=sum(map(len, audio)) / synth.RATE / 3600)
    for name, (window, lag) in SETTINGS.items():
        t0 = time.process_time()
        prints = [core.fingerprint(x, window, core.HOP, lag) for x in audio]
        t1 = time.process_time()
        found, info = match_season(prints, calibration[name]['eta'])
        t2 = time.process_time()
        centre = window / 2 / core.RATE - lag * core.HOP / 2 / core.RATE
        errors, clips, spurious, segments = {'intro': [], 'credits': []}, [], 0, sum(map(len, found)) // 2
        shifted, strongest = 0, 0.
        for q, marks in enumerate(truth):
            known = np.zeros(len(prints[q]) + 50, bool)
            for m in marks:
                a, b = m['start'] * 10, m['end'] * 10
                known[max(0, int(a) - 10):int(b) + 11] = True
                hits = [s for s in found[q] if min(s[2], b) - max(s[1], a) > .5 * (b - a)]
                if m['label'] == 'recap':
                    clips.append((m['end'] - m['start'], any(s[3] == m['source'] for s in hits)))
                elif m['label'] in errors and hits:
                    s = np.median([h[1] for h in hits]) / 10 + centre
                    e = np.median([h[2] - 1 for h in hits]) / 10 + centre
                    errors[m['label']].append((s - m['start'], e - m['end'], len({h[3] for h in hits})))
            spurious += sum(known[a:b].mean() < .5 for _, a, b, _, _ in found[q])
            # Runs inside common material but on a wrong offset: the theme resembles itself.
            for v, a, b, ref, lag in found[q]:
                m = max(marks, key=lambda m: min(b, m['end'] * 10) - max(a, m['start'] * 10))
                if q < ref and m['label'] in errors:
                    twin = next(o for o in truth[ref] if o['label'] == m['label'])
                    if abs(lag - 10 * (twin['start'] - m['start'])) > 5:
                        shifted, strongest = shifted + 1, max(strongest, v)
        edges = {}
        for label, v in errors.items():
            v = np.array(v)
            edges[label] = dict(found=len(v), of=EPISODES, support=v[:, 2].mean(),
                                bias=v[:, :2].mean(0).tolist(), worst=np.abs(v[:, :2]).max(0).tolist(),
                                spread=v[:, :2].std(0, ddof=1).tolist())
        part = lambda lo, hi: [ok for d, ok in clips if lo <= d < hi]
        report[name] = dict(info, edges=edges, segments=segments, spurious=int(spurious),
                            shifted=shifted, shifted_excess=strongest,
                            aligned={label: synchronized(found, truth, label) for label in errors},
                            recap={f'{lo}-{hi}': [sum(part(lo, hi)), len(part(lo, hi))]
                                   for lo, hi in ((1.5, 2.5), (2.5, 3.5), (3.5, 6))},
                            seconds=dict(fingerprint=t1 - t0, match=t2 - t1))
        if name == 'long':
            # Exhaustive comparison of one pair with the same bits, for the cost ratio:
            # one byte per bit, and 32 bits per word with a population count.
            signs = [np.where(m > 0, 1, -1).astype('i1') for m in prints[:2]]
            packed = [core.pack(m)[0] for m in prints[:2]]
            for key, (x, y), agree in (('bytes', signs, lambda u, v: (u == v).sum(1)),
                                       ('packed', packed, lambda u, v: 32 - np.bitwise_count(u ^ v))):
                t = time.process_time()
                for d in range(-len(x) + 200, len(y) - 200):
                    lo, hi = max(0, -d), min(len(x), len(y) - d)
                    c = np.cumsum(agree(x[lo:hi], y[lo + d:hi + d]), dtype=np.int32)
                    (c[199:] - np.r_[0, c[:-199]][:len(c) - 199]).max()
                report[f'exhaustive_pair_seconds_{key}'] = time.process_time() - t
    keep('endtoend', **report)


def phases():
    """Recap recall with one, two and four query phases, each with its own penalty."""
    audio, truth = season()
    calibration = json.loads((DATA / 'numbers.json').read_text())['null']
    report = {}
    for name, (window, lag) in SETTINGS.items():
        eta = calibration[name]['eta']
        prints = [core.fingerprint(x, window, core.HOP, lag) for x in audio]
        for count, shifts in ((1, (0,)), (2, (0, 2)), (4, (0, 1, 2, 3))):
            t, got, wrong, roles, runs = time.process_time(), {}, 0, {}, [[] for _ in truth]
            for phase in shifts:
                queries = [core.fingerprint(x[phase * core.HOP // 4:], window, core.HOP, lag)
                           for x in audio] if phase else None
                found, info = match_season(prints, eta, queries, count)
                for q, marks in enumerate(truth):
                    known = np.zeros(len(prints[q]) + 50, bool)
                    for k, m in enumerate(marks):
                        a, b = m['start'] * 10 - phase / 4, m['end'] * 10 - phase / 4
                        known[max(0, int(a) - 10):int(b) + 11] = True
                        if m['label'] == 'recap':
                            ok = any(s[3] == m['source'] and min(s[2], b) - max(s[1], a) > .5 * (b - a) for s in found[q])
                            got[q, k] = m['end'] - m['start'], got.get((q, k), (0, False))[1] or ok
                    wrong += sum(known[a:b].mean() < .5 for _, a, b, _, _ in found[q])
                    runs[q] += [(a, b, ref) for _, a, b, ref, _ in found[q]]
            # Role of each run, all phases together, against the planted label with the largest overlap.
            for q, marks in enumerate(truth):
                for (a, b, _), role in zip(runs[q], core.run_roles(runs[q], q, len(prints[q]), EPISODES)):
                    label = max(marks, key=lambda m: min(b, m['end'] * 10) - max(a, m['start'] * 10))['label']
                    roles[f'{label}->{role}'] = roles.get(f'{label}->{role}', 0) + 1
            part = lambda lo, hi: [ok for d, ok in got.values() if lo <= d < hi]
            report[f'{name}/{count}'] = dict(
                seconds=time.process_time() - t, spurious=int(wrong), penalty=info['penalty'], roles=roles,
                recap={f'{lo}-{hi}': [sum(part(lo, hi)), len(part(lo, hi))] for lo, hi in ((1.5, 2.5), (2.5, 3.5), (3.5, 6))})
    keep('phases', **report)


ALL = dict(signal=signal, words=words, white=white, null=null, detect=detect, boundary=boundary, geometry=geometry, policy=policy,
           endtoend=endtoend, phases=phases)
if __name__ == '__main__':
    for name in sys.argv[1:] or ALL:
        ALL[name]()
