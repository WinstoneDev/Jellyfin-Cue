"""Brute-force checks of the statements in paper/cue.tex. Run: python check.py"""
import itertools
import math
import tempfile
from pathlib import Path
import numpy as np
import core
import engine
import lines
import overlay
import picture
import real

rng = np.random.default_rng(7)


def runs(mask):
    return int((np.diff(np.r_[False, mask, False].astype(int)) == 1).sum())


def segmentation():
    for _ in range(300):
        n = int(rng.integers(1, 12))
        s = rng.normal(size=n)
        lam = float(rng.uniform(.1, 3))
        best = max(sum(s[np.array(u, bool)]) - lam * runs(np.array(u, bool))
                   for u in itertools.product([0, 1], repeat=n))
        out = core.segments(s, lam)
        assert abs(sum(v for *_, v in out) - lam * len(out) - best) < 1e-9
        for a, b, v in out:                                   # segments
            assert v >= lam - 1e-9
            for i in range(a, b):
                for j in range(i + 1, b + 1):
                    inner = s[i:j].sum()
                    proper_side = (i == a) != (j == b)
                    assert inner >= (0 if proper_side else -lam) - 1e-9
        for (_, b, _), (a, _, _) in zip(out, out[1:]):
            assert s[b:a].sum() <= -lam + 1e-9


def markov():
    """The segmentation is the best path of a two-state chain, with the per-frame constant."""
    for _ in range(200):
        n, z, (e, l) = 9, None, rng.uniform(.02, .45, 2)
        z = rng.normal(size=n) * 1.5
        move = {(0, 0): 1 - e, (0, 1): e, (1, 1): 1 - l, (1, 0): l}
        def value(u):                                         # the path starts and ends outside a run
            return sum(math.log(move[p]) for p in zip((0, *u), (*u, 0))) + float(np.dot(u, z))
        best = max(itertools.product([0, 1], repeat=n), key=value)
        mask = np.zeros(n, int)
        for a, b, _ in core.segments(z + math.log((1 - l) / (1 - e)), -math.log(e / (1 - e) * l / (1 - l))):
            mask[a:b] = 1
        assert abs(value(tuple(mask)) - value(best)) < 1e-9


def storage():
    margin = rng.normal(size=(500, 32))
    # Three words per table, exact word first; the two probes may come in either order.
    both = [np.stack([w for *_, w in gen]).reshape(2, 3, 500)
            for gen in (core.words(margin, 2), core.stored_words(*core.pack(margin)))]
    assert (both[0][:, 0] == both[1][:, 0]).all()
    assert (np.sort(both[0], 1) == np.sort(both[1], 1)).all()
    assert sum(v.nbytes for v in core.pack(margin)) == 500 * 6
    margin[100:130] = 0                                       # silence survives storage, and has no word
    exact, stored = (next(gen) for gen in (core.words(margin), core.stored_words(*core.pack(margin))))
    assert len(exact[1]) == 470 and (exact[1] == stored[1]).all() and (exact[2] == stored[2]).all()


def silence():
    """Unrelated sounds with the same digital silence share no segment."""
    sound = [rng.normal(size=60 * core.RATE) for _ in range(2)]
    for x in sound:
        x[20 * core.RATE:25 * core.RATE] = 0
    a, b = map(core.fingerprint, sound)
    assert core.silent(a[205:240]).all()
    assert not core.segments(core.log_ratio(a, b, .25), 27)
    assert core.segments(core.log_ratio(a, a, .25), 27)


def cycles():
    """One wrong pair is rejected and no correct pair is lost, in both designs."""
    for n in range(7, 13):
        spread = sorted({tuple(sorted((i, (i + j) % n))) for i in range(n) for j in (1, 3)})
        for edges in (spread, list(itertools.combinations(range(n), 2))):
            onset = rng.integers(0, 1000, n)
            for bad in range(len(edges)):
                lags = [int(onset[j] - onset[i]) for i, j in edges]
                lags[bad] += 50
                assert core.consistent(edges, lags) == [k != bad for k in range(len(edges))], (n, edges[bad])


def alignment():
    """Any two wrong pairs, with equal, opposite or unrelated errors, are found and removed."""
    n, edges = 8, list(itertools.combinations(range(8), 2))
    onset = rng.integers(0, 1000, n)
    for pair in itertools.combinations(range(len(edges)), 2):
        for errors in ((50, 50), (50, -50), (50, 190)):
            lags = [int(onset[j] - onset[i]) for i, j in edges]
            for k, e in zip(pair, errors):
                lags[k] += e
            fit, kept, component = core.align(n, edges, lags)
            assert kept == [k for k in range(len(edges)) if k not in pair]
            assert np.allclose(fit - fit.mean(), onset - onset.mean()) and len(set(component)) == 1
    # Two openings in one season give two components.
    split = [(i, j) for i, j in edges if (i < 4) == (j < 4)]
    assert len(set(core.align(n, split, [0] * len(split))[2])) == 2


def roles():
    def all_roles(n, spans, clips=()):
        """spans[e]: groups (name, start, end); episodes sharing a name match. clips: (episode, start, source, start)."""
        runs = [[] for _ in range(n)]
        for i, j in itertools.permutations(range(n), 2):
            runs[i] += [(a, b, j) for g, a, b in spans(i) if g in [h for h, *_ in spans(j)]]
        for e, a, src, at in clips:
            runs[e].append((a, a + 30, src))
            runs[src].append((at, at + 30, e))
        return [core.run_roles(r, e, 1000, n) for e, r in enumerate(runs)]
    everywhere = lambda e: [('opening', 100, 500)]
    # A clip of episode 1 reused at the start of episode 4.
    got = all_roles(6, everywhere, [(3, 0, 0, 900)])
    assert got[0] == ['block'] * 5 + ['source'] and got[3] == ['block'] * 5 + ['recap']
    # The opening changes in the middle of the season, or late.
    for change in (5, 7):
        got = all_roles(10, lambda e: [('new' if e >= change else 'old', 100, 500)])
        assert {r for v in got for r in v} == {'block'}
    # Two episodes are not enough to tell an opening from a long clip.
    assert all_roles(2, everywhere) == [['neutral'], ['neutral']]
    # A clip reused in half of the season is not evidence of a common block.
    got = all_roles(8, everywhere, [(e, 0, 0, 900) for e in (2, 3, 4, 5)])
    assert 'block' not in got[0][7:] and all(v[7:] == ['recap'] for v in got[2:6])


def labelling():
    for _ in range(60):
        n, L = 7, 3
        e = rng.normal(size=(n, L))
        cuts = [0, 1, 3, 4, 6, 7]
        grammar = {0: [2], 1: [0, 2], 2: [0, 1]}
        dur = lambda y, d: -.3 * abs(d - 1 - y)
        best, whole, share = -math.inf, 0., np.zeros((n, L))
        inner = cuts[1:-1]
        for k in range(len(inner) + 1):
            for chosen in itertools.combinations(inner, k):
                c = [0, *chosen, n]
                for lab in itertools.product(range(L), repeat=k + 1):
                    if lab[0] not in (0, 2) or lab[-1] not in (1, 2):
                        continue
                    if any(lab[i] not in grammar[lab[i + 1]] for i in range(k)):
                        continue
                    parts = list(zip(c, c[1:], lab))
                    value = sum(e[a:b, y].sum() + dur(y, b - a) for a, b, y in parts)
                    best = max(best, value)
                    whole += math.exp(value)
                    for a, b, y in parts:
                        share[a:b, y] += math.exp(value)
        value, path = core.decode(e, cuts, grammar, dur, (0, 2), (1, 2))
        assert abs(value - best) < 1e-9
        assert path[0][1] == 0 and path[-1][2] == n
        assert np.allclose(core.marginals(e, cuts, grammar, dur, (0, 2), (1, 2)), share / whole)


def merging():
    for _ in range(300):
        edge = np.sort(rng.uniform(0, 100, 10)).reshape(-1, 2)
        k, c = rng.uniform(.1, 20), rng.uniform(.1, 2)
        cost = lambda w: sum(k + c * (b - a) for a, b in w)
        best = math.inf
        for join in itertools.product([0, 1], repeat=4):
            w = [list(edge[0])]
            for j, (a, b) in zip(join, edge[1:]):
                if j:
                    w[-1][1] = b
                else:
                    w.append([a, b])
            best = min(best, cost(w))
        assert abs(cost(core.merge_windows(edge.tolist(), k, c)) - best) < 1e-9


def decision():
    for _ in range(200):
        n, a, b = 14, rng.uniform(.5, 20), 1.
        # Arbitrary posterior over skippable intervals, including "nothing".
        worlds = [None] + [(i, j) for i in range(n) for j in range(i + 1, n + 1)]
        prob = rng.dirichlet(np.full(len(worlds), .03))
        presence = np.zeros(n)
        for w, q in zip(worlds, prob):
            if w:
                presence[w[0]:w[1]] += q
        def risk(cut):
            loss = 0.
            for w, q in zip(worlds, prob):
                skip, true = (set(range(*z)) if z else set() for z in (cut, w))
                loss += q * (a * len(skip - true) + b * len(true - skip))
            return loss
        assert abs(risk(core.action(presence, a, b)) - min(map(risk, worlds))) < 1e-9


def geometry():
    for n, jumps in ((6, (1,)), (9, (1, 3)), (7, (1, 2, 3))):
        edges = sorted({tuple(sorted((i, (i + j) % n))) for i in range(n) for j in jumps})
        value = core.resistance(n, edges)
        assert value >= (n - 1) / len(edges) - 1e-9          # reference design
        true = rng.uniform(0, 100, n)
        fit = core.synchronize(n, edges, [true[j] - true[i] for i, j in edges])
        assert np.allclose(fit - fit.mean(), true - true.mean())
    full = list(itertools.combinations(range(8), 2))
    assert abs(core.resistance(8, full) - 2 / 8) < 1e-9


def bounds():
    for p in (.1, .25, .35):
        for m in (1e3, 1e9):
            assert core.necessary_bits(p, m, .01) < core.sufficient_bits(p, m, .005, .005)
    r = np.zeros((32, 32))
    np.fill_diagonal(r, 1)
    assert abs(core.effective_ratio(r) - 1) < 1e-12


def cards():
    for _ in range(2000):
        kinds = rng.integers(0, 3, int(rng.integers(0, 12)))
        best = 1
        for a, b in itertools.combinations(range(len(kinds)), 2):
            part = kinds[a:b + 1]
            if part[0] == part[-1] == picture.CARD:           # story pictures between consecutive cards
                at = np.flatnonzero(part == picture.CARD)
                if all((part[i:j] == picture.STORY).sum() < 2 for i, j in zip(at, at[1:])):
                    best = max(best, len(at))
        found = picture.best_run(kinds)
        assert (found is None) == (best == 1)
        if found:
            assert (kinds[found[0]:found[1] + 1] == picture.CARD).sum() == best
    text = np.zeros((1, picture.H, picture.W), 'u1')
    assert picture.kind(text)[0] == picture.BLACK
    text[0, 60:120:6, 80:240:4] = 200
    assert picture.kind(text)[0] == picture.CARD
    for page in (230 - text, 60 + text // 2):                # dark ink on white, light ink on a coloured ground
        assert picture.kind(page)[0] == picture.CARD
    assert picture.kind(np.full_like(text, 58))[0] == picture.BLACK
    night = text + (rng.integers(0, 12, text.shape)).astype('u1')
    assert picture.kind(night)[0] == picture.STORY


def scenes():
    """No scene with 10.5 seconds of story in a row stays inside the credits, wherever the key pictures fall."""
    for _ in range(3000):
        t = np.arange(0, 120, .25)
        true = np.where((t >= 20) & (t < 100), picture.CARD, picture.STORY)
        a = rng.uniform(25, 80)
        dark = rng.uniform(0, 2)                             # the scene starts in the dark
        inside = (t >= a) & (t < a + 12.6)
        true[inside] = np.where(t[inside] < a + dark, picture.BLACK, picture.STORY)
        keys = np.unique(np.r_[0, np.cumsum(rng.integers(4, 60, 40))])
        keys = keys[keys < len(t)]

        def look(x, y, skip='none'):
            part = (t >= x) & (t <= y) & ((skip == 'none') | (np.arange(len(t)) % 40 == 0))
            return t[part], true[part]
        run = picture.best_run(true[keys])
        run = run and picture.split(t[keys], true[keys], run, look)
        if run:
            x, y = t[keys][list(run)]
            assert y < a or x >= a + 12.6
            k = keys[run[1] + 1] if run[1] + 1 < len(keys) else len(t) - 1
            end = picture.first_story(*look(y, t[k]))
            assert not (true[(t >= y) & (t < (t[k] if end is None else end))] == picture.STORY).any()


def whole():
    """The same promise for credits() from end to end: a scene between a black picture and the first card is kept."""
    story, card, black = picture.STORY, picture.CARD, picture.BLACK
    saved = picture.load, picture.grab, picture.kind

    def run(plan, keys):
        true = np.repeat([k for k, _ in plan], [round(10 * d) for _, d in plan])
        t = np.arange(len(true)) / 10
        keys = np.unique(np.round(np.array(keys) * 10).astype(int))
        keys = keys[keys < len(t)]

        def grab(path, a, seconds, skip='none'):
            part = (t >= a - 1e-6) & (t <= a + seconds) & ((skip == 'none') | (np.arange(len(t)) % 100 == 0))
            return t[part], true[part]
        picture.load, picture.grab, picture.kind = lambda path: (t[keys], true[keys], len(t) / 10), grab, lambda x: x
        try:
            cue, _ = picture.credits(None)
        finally:
            picture.load, picture.grab, picture.kind = saved
        if cue:
            inside = np.r_[False, (true == story) & (t >= cue[0] - 1e-6) & (t < cue[1] - 1e-6), False]
            edge = np.flatnonzero(np.diff(inside)).reshape(-1, 2)
            assert (np.diff(edge) / 10 <= picture.LONG_GAP).all(), (cue, plan)
        return cue

    end = [(black, .6), (story, 20), (card, 30)]             # no key picture falls in the scene
    cue = run([(story, 20)] + end, [0, 10, 20.3, 41, 50, 60, 70])
    assert abs(cue[0] - 40.6) < .2, cue
    cue = run([(story, 20), (card, 10)] + end, [0, 10, 22, 30.3, 51, 60, 70, 80])
    assert abs(cue[0] - 50.6) < .2, cue
    screen = [(story, 200), (card, 5), (story, 300), (card, 25)]   # a computer in the story, and no key picture at the end
    cue = run(screen, np.r_[0:200:10, 200.5, 202, 204, 210:500:10])
    assert abs(cue[0] - 505) < .2, cue
    found = 0
    for _ in range(4000):
        plan = [(story, rng.uniform(15, 40)), (card, rng.choice([0, rng.uniform(2, 20)])), (black, rng.uniform(0, 3)),
                (story, rng.uniform(12, 25)), (black, rng.uniform(0, 3)), (card, rng.uniform(20, 40)), (story, rng.choice([0, 20]))]
        found += run(plan, np.r_[0, np.cumsum(rng.uniform(.5, 25, 80))]) is not None
    assert found > 2000, found


def fusion():
    """A theme that begins under the last scene, a long block, and a repeated tune far from the end."""
    roles = lambda a, b: dict(block=[(a, b)])
    for block in ((2400, 2490), (2350, 2500)):
        c = real.cues(roles(*block), (2460, 2520), 2520)
        assert c['credits'] == (2460, 2520) and c['earlier'] == block[0]
    assert real.cues(roles(1820, 1845), None, 2520)['credits'] is None
    assert real.cues(roles(2400, 2490), None, 2520)['source'] == 'audio'


def grounds():
    """Words that change on a ground shared by three episodes, after scenes that are not."""
    rng = np.random.default_rng(3)
    smooth = lambda x: sum(np.roll(x, (a, b), (0, 1)) for a in (0, 1) for b in (0, 1)) / 4
    tile = 60 + 8 * smooth(rng.normal(size=(picture.H, picture.W)))
    seen = []
    for _ in range(3):
        frames = [60 + 8 * smooth(rng.normal(size=tile.shape)) for _ in range(6)]
        for _ in range(4):
            x = tile + rng.normal(size=tile.shape)
            x[60:120, 80:240][rng.random((60, 160)) < .3] = 230
            frames.append(x)
        seen.append(picture.ground(np.uint8(np.clip(frames, 0, 255))))
    like = np.minimum((seen[0] @ seen[1].T).max(1), (seen[0] @ seen[2].T).max(1))
    assert like[:6].max() < picture.NEAR and like[6:].min() > picture.SAME, like
    bars = np.full((3, picture.H, picture.W), 2, 'u1')       # a dark scene, a black picture with the same bars, a card
    bars[:, :20], bars[:, -20:] = 0, 0
    bars[0, 60:120, 100:140], bars[2, 60:120, 80:240:3] = 4, 200
    kinds, dark = np.array([picture.STORY, picture.BLACK, picture.CARD], 'i1'), picture.ground(bars)
    assert dark[0] @ dark[1] > picture.NEAR and not picture.lit(dark, kinds)[1].any() and picture.lit(dark, kinds)[2].any()
    assert picture.closing(np.arange(10.) * 10, like, np.zeros(10, 'i1'), 10) == 6
    like[8] = 0                                              # a page of this episode only
    assert picture.closing(np.arange(10.) * 10, like, np.zeros(10, 'i1'), 10) == 6
    like[2] = 1                                              # a title alone before the last scene
    assert picture.closing(np.arange(10.) * 10, like, np.zeros(10, 'i1'), 10) == 6
    like[2] = 0
    assert picture.closing(np.arange(6.) * 10, like[:6], np.zeros(6, 'i1'), 6) is None
    kinds = np.array([0, 0, 1, 2, 2, 2, 0, 0, 0, 1], 'i1')  # names on black, then a logo that fades in
    like = np.array([0, 0, 0, 1, 1, 1, .4, 1, 1, 0.])
    assert picture.closing(np.arange(10.) * 2, like, kinds, 10) == 2
    like[5], like[6] = 0, .1                                 # the last card is of this episode only
    assert picture.closing(np.arange(10.) * 2, like, kinds, 10) == 2
    kinds[7:9], like[7:9] = (2, 0), .1                       # two blurred pictures with a card in between
    assert picture.closing(np.arange(10.) * 2, like, kinds, 9) is None
    assert picture.closing(np.arange(11.) * 2, np.r_[like, 1], np.r_[kinds, 0], 11) == 2
    kinds[7:9], like[7:9] = 0, 1
    like[3:6] = 0                                            # cards of this episode only are not proved by the season
    assert picture.closing(np.arange(10.) * 2, like, kinds, 10) == 7
    c = real.cues(dict(block=[]), (2510, 2518), 2520, (2460., 2508.))
    assert c['credits'] == (2460, 2518)


def replayed():
    """Recap lines cut in another way, an opening narration, a line of story said twice, pictures of letters."""
    rng, season = np.random.default_rng(5), []
    talk = lambda n: tuple(f'w{i}' for i in rng.integers(0, 3000, n))
    line = lambda t, key, marker=False: lines.Line(t, t + 2, key, len(key) >= 4, marker)
    voice = [talk(9) for _ in range(6)]
    story = [[talk(rng.integers(3, 12)) for _ in range(400)] for _ in range(9)]
    for q in range(9):
        e = [line(5 + 4 * i, v) for i, v in enumerate(voice)] + [line(31, ('previously', 'on', 'cue'), True)] * (q > 0)
        if q:                                                # clips joined two by two, one line in four not known
            clips = [story[q - 1][i] + story[q - 1][i + 1] for i in range(50, 65, 2)]
            e += [line(34 + 4 * i, talk(8) if i % 4 == 3 else c) for i, c in enumerate(clips)]
        e += [line(90 + 5 * i, w) for i, w in enumerate(story[q])]
        if q:
            e[60] = line(e[60].start, story[0][7])
        season.append(e)
    for q, (e, row) in enumerate(zip(season, lines.said_before(season))):
        found = lines.recap(row, spoken=[x.start for x in e if x.marker])
        assert found is None if not q else found[0] == 31 and 52 <= found[1] <= 64, (q, found)
        assert lines.recap(row, 300, 600) is None
    e = [line(4 * i - 380, story[2][i]) for i in range(100, 130) if len(story[2][i]) > 3] + [line(200 + 5 * i, talk(9)) for i in range(60)]
    assert lines.recap(lines.said_before([e])[0]) is None      # the first of a season recalls the season before
    assert lines.recap(lines.said_before([e], season)[0])[:2] == (e[0].start, [x for x in e if x.start < 200][-1].end)
    ink = np.zeros((60, 200), bool)
    for k in range(8):
        ink[10:30, 5 + 20 * k:15 + 20 * k] = rng.random((20, 10)) < .8
        ink[10, 5 + 20 * k:15 + 20 * k] = ink[29, 5 + 20 * k:15 + 20 * k] = True
    halves = np.zeros((120, 200), bool)                      # the same letters on two rows, moved
    halves[5:25, 40:120], halves[60:80, 60:140] = ink[10:30, 5:85], ink[10:30, 85:165]
    assert len(lines.glyphs(ink)) == 8 and lines.glyphs(ink) == lines.glyphs(halves)
    code = b''.join(bytes([7, 7, 0, 5, 0, 0x83, 9]) + b'\0\0' for _ in range(3))
    assert (lines.unpack_picture(code, 10, 3) == [7, 7, 0, 0, 0, 0, 0, 9, 9, 9]).all()


def edges():
    """Silence before an opening, dark after a recap, titles seen once."""
    hush = np.zeros(2000, bool)
    hush[950:1000] = True
    assert engine.after_silence((96.8, 180.), hush) == (100., 180.) and engine.after_silence((90., 180.), hush) == (90., 180.)
    assert engine.after_silence(None, hush) is None
    assert engine.pauses([(1, 3), (3.5, 6), (9, 10)], 1, 12) == [(5.5, 9.5), (9.5, 12)] and engine.landing((10, 14)) == 12 and engine.landing((10, 30), [(14, 15)]) == 12
    with tempfile.TemporaryDirectory() as folder:
        for name in ('Cue.2006.S01.1080p', 'Cue.SEASON.02.S02.x265', 'Cue.S03', 'Cut.S02'):
            (Path(folder) / name).mkdir()
        before = lambda name: (d := engine.season_before(Path(folder) / name)) and d.name
        assert before('Cue.S03') == 'Cue.SEASON.02.S02.x265' and before('Cue.SEASON.02.S02.x265') == 'Cue.2006.S01.1080p'
        assert before('Cue.2006.S01.1080p') is None and before('Cut.S02') is None
    t, S, B, C = np.arange(0, 40, .1), picture.STORY, picture.BLACK, picture.CARD
    k = np.full(400, S)
    k[20:24], k[100:120] = B, B
    assert np.allclose(picture.longest_dark(t, k), (10, 12)) and picture.longest_dark(t[:90], k[:90]) is None
    k = np.r_[[B] * 10, [S] * 90, [B] * 10, [C] * 40, [B] * 10, [C] * 40, [S] * 5, [C] * 5, [S] * 100, [C] * 90]
    known = np.zeros(400, bool)
    known[110:150] = True
    assert np.allclose(picture.first_titles(t, k, known, [25.]), (1, 21))
    assert picture.first_titles(t, k, known, [5.]) is None and picture.first_titles(t, k, known & False, []) is None



def overlaid():
    """The same letters over other scenes, light or dark, found without the scenes and without straight lines."""
    rng = np.random.default_rng(3)
    word = np.kron(rng.random((7, 24)) < .5, np.ones((8, 8))) > 0
    def scene():
        x = np.full((180, 320), 90.)
        for y, z, h, w in zip(*(rng.integers(0, n, 60) for n in (170, 310, 60, 60))):
            x[y:y + h, z:z + w] = rng.integers(20, 200)
        return x + rng.normal(0, 2, x.shape)
    season = []
    for q in range(6):
        x = np.stack([scene() for _ in range(20)])
        x[:, :, 100:104] = 255                               # a post that stands in every scene
        if q != 4:
            x[7 + q, 60:116, 60:252][word] = 250 if q % 2 else 5
        season.append((np.arange(20.) * 3, overlay.outlines(x.clip(0, 255).astype('u1'))))
    shape, at = overlay.common(season)
    assert at == [21., 24., 27., 30., None, 36.]
    assert all(overlay.where(shape, *e) == a for e, a in zip(season, at))
    empty = [(t[:7], z[:7]) for t, z in season]
    assert overlay.common(empty) is None and overlay.common(season[:2]) is None
    row = [(lines.Line(4 * i, 4 * i + 2, 'abcd', True, False), i < 9 or i == 14) for i in range(60)]
    assert lines.recap(row)[1] >= lines.recap(row)[3]


def scene_again():
    """A scene played again comes from one place; the clips of a recap come from many."""
    rng = np.random.default_rng(5)
    word = lambda: ''.join(rng.choice(list('abcdefghijklmnopqrstuvwxyz'), 20))
    line = lambda t, key: lines.Line(t, t + 2, key, True, False)
    before = [[line(4. * k, word()) for k in range(200)] for _ in range(3)]
    clips = [line(3. * k, before[k % 3][11 + 37 * k % 180].key) for k in range(10)]
    scene = [line(40. + 4 * k, before[1][100 + k].key) for k in range(8)]
    new = [line(80. + 4 * k, word()) for k in range(20)]
    row = [(x, True) for x in clips + scene] + [(x, False) for x in new]
    assert lines.scenes(clips + scene + new, row, before) == [(40., 70.)]
    assert lines.scenes(clips + new, row, before) == []


def rolling():
    """A title is recognised when it is moved or rolls up the screen, and another drawing is not."""
    rng = np.random.default_rng(6)
    rows, columns = overlay.ROWS, (picture.W - 4) // 2
    shape = np.zeros((rows, columns), 'c8')
    shape[30:45, 20:120] = np.exp(2j * np.pi * rng.random((15, 100)))
    moved = np.stack([np.roll(shape, k, 0) for k in (0, -2, -20, 25)]).reshape(4, -1)
    other = np.exp(2j * np.pi * rng.random((2, rows * columns))).astype('c8')
    assert (overlay.likeness(shape.ravel(), moved) > .99).all()
    assert (overlay.likeness(shape.ravel(), other) < overlay.SEEN).all()


def dedication():
    """A card of one episode alone, before the card that opens the credits of the season, is left out of the credits."""
    rng = np.random.default_rng(7)
    def card(y):
        x = np.zeros((180, 320), 'u1')
        x[y:y + 40, 60:260][np.kron(rng.random((10, 50)) < .5, np.ones((4, 4), bool))] = 200
        return x
    first, own, black = card(70), card(20), np.zeros((180, 320), 'u1')
    show = lambda *parts: np.concatenate([np.repeat(x[None], 24 * n, 0) for x, n in parts])
    films = [show((first, 5), (black, 25))] * 3 + [show((black, 6), (first, 5), (black, 19)), show((own, 8), (black, 2), (first, 5), (black, 15))]
    grab, picture.grab = picture.grab, lambda k, start, seconds: (start + np.arange(24 * 30) / 24, films[k])
    try:
        assert overlay.first_cards(range(5), [100.] * 5, 2) == [100.] * 4 + [108.]
        assert overlay.first_cards([0, 4], [100.] * 2, 2) == [100.] * 2
    finally:
        picture.grab = grab


def still_title():
    """One picture in EVEN meets every title that stays longer."""
    follow = picture.follow
    picture.follow = lambda path, start, seconds, planes, step: ((start + k / 24, np.full((1, 180, 320), k % 200, 'u1'))
                                                                for k in range(0, int(24 * seconds), step))
    try:
        t, z = overlay.regular('', 10, 30)
        assert np.diff(np.r_[10, t, 30]).max() <= overlay.EVEN / 24 and len(z) == len(t)
    finally:
        picture.follow = follow


def season_dark():
    """The recap left open is searched further only if a dark closes the others, and no scene is played again in it."""
    found = [(1., 50.)] * 5
    closed = [(1., 52.)] * 4 + [(1., 50.)]
    assert engine.open_ended(found, closed, [[]] * 5) == [4]
    assert engine.open_ended(found, closed, [[]] * 4 + [[(30., 50.)]]) == []
    assert engine.open_ended(found, [(1., 50.)] * 5, [[]] * 5) == []


def lone_cards():
    """Cards that follow each other between two story pictures are found even if one key picture shows them."""
    kinds = np.array([0, 2, 0, 2, 0, 0, 2, 0, 0], 'i1')
    assert picture.places(np.array([0, 2, 4, 6, 8, 40, 50, 64, 70.]), kinds)[0] == (40, 64)


def doubtful():
    """A few known lines alone do not prove a recap; a card or a sound inside it does, not one far from it."""
    assert engine.witnesses((1., 50.), engine.SURE, [], []) == ['lines']
    assert engine.witnesses((1., 50.), 2, [], []) == [] == engine.witnesses((1., 50.), 2, [200.], [(200., 204.)])
    assert engine.witnesses((1., 50.), 2, [1.], [(20., 24.)]) == ['announced', 'sound']
    assert engine.witnesses((1., 50.), 2, [], [(20., 24.)]) == []          # a scene played again, or music
    assert engine.witnesses(None, 99, [1.], []) == []


def one_scene():
    """A scene of the story played again, whatever its length, does not prove a recap; as many lines from many places do."""
    row = [(lines.Line(3. * k, 3. * k + 2, ('a',) * 4, True, False), k < 8) for k in range(60)]
    assert lines.margin(row) > engine.SURE > lines.margin(lines.one_by_scene(row, [(0., 23.)]))
    assert lines.one_by_scene(row, []) == row


def proof_of_credits():
    """Short cards far from the end are a screen of the story."""
    assert picture.proved(2990, 2999, 3000) and picture.proved(2700, 2723, 3000) and not picture.proved(2700, 2710, 3000)


def shared_end():
    """The opening ends with the last picture the episodes share, whatever the scene after it; a scene rising from the dark is story."""
    rng = np.random.default_rng(3)
    same, clips = rng.uniform(0, 200, (60, 3600)).astype('f4'), []
    for k in range(4):
        before, after = (rng.uniform(0, 200, (n, 3600)).astype('f4') for n in (12 + 6 * k, 40))
        cut = same.copy()
        cut[36:48] = rng.uniform(0, 200, (12, 3600))         # two seconds that differ do not end it
        rise = np.repeat(np.arange(2., 14, 2)[:, None], 3600, 1).astype('f4')
        clips.append((100., np.concatenate([before, cut, np.zeros((12, 3600), 'f4'), rise, after])))
    for k, (last, middle) in enumerate(picture.ends_together(clips, [100.] * 4)):
        assert abs(last - (100 + (72 + 6 * k) / 6)) < .01 and abs(middle - last - 1) < .2


def expected_dark():
    """A recap that ends without a dark is searched where the others end, unless somebody speaks before."""
    found, openings = [(1., 100.)] * 4 + [(1., 60.)], [(112., 150.)] * 5
    closed = [(1., 102.)] * 4 + [(1., 60.)]
    assert engine.expected(found, closed, [[]] * 5, openings, [[]] * 5) == [(4, 102.)]
    assert engine.expected(found, closed, [[]] * 5, openings, [[]] * 4 + [[(80., 82.)]]) == []
    assert engine.expected(found, [(1., 95.), (1., 80.), (1., 102.), (1., 70.), (1., 60.)], [[]] * 5, openings, [[]] * 5) == []


def languages_and_cards():
    """Subtitles choose non-English tracks, ignore forced ones, detect multilingual markers, and skip ALL-CAPS cards."""
    tracks = [(1, 'S_TEXT/UTF8', 'fra', 'French', True), (2, 'S_TEXT/UTF8', 'spa', 'Spanish', False),
              (3, 'S_HDMV/PGS', 'eng', 'English', False)]
    assert lines.choose(tracks) == 2
    assert lines.choose(tracks + [(4, 'S_TEXT/UTF8', 'eng', 'English', False)]) == 4
    assert lines.choose(tracks + [(4, 'S_TEXT/UTF8', 'eng', 'English', False)], preferred='spa') == 2
    assert lines.choose([(1, 'S_TEXT/UTF8', 'fra', 'Forced', True)]) is None
    assert lines.is_card_text('HOUR 53 OF THE HEIST') and not lines.is_card_text('We need to leave now.')
    mixed = [(0., 1., ('hour', '53', 'of', 'heist'), False, 'HOUR 53 OF HEIST')] + [(float(k), k + 1., ('we', 'must', 'leave', 'now'), False, 'We must leave now.') for k in range(2, 6)]
    assert not lines._mark_lines(mixed)[0].long and all(x.long for x in lines._mark_lines(mixed)[1:])
    all_caps = [(float(k), k + 1., ('we', 'must', 'leave', 'now'), False, 'WE MUST LEAVE NOW') for k in range(5)]
    assert all(x.long for x in lines._mark_lines(all_caps))
    for phrase in ('Previously on Cue', 'Précédemment dans Cue', 'Anteriormente en Cue', 'Bisher bei Cue'):
        assert lines.MARKER.search(phrase), phrase


def ground_shift():
    """A shared ground shifted vertically still correlates above SAME, while noise does not."""
    rng = np.random.default_rng(11)
    smooth = lambda x: sum(np.roll(x, (a, b), (0, 1)) for a in (0, 1) for b in (0, 1)) / 4
    base = 60 + 10 * smooth(rng.normal(size=(picture.H, picture.W)))
    shifted = np.roll(base, 12, 0)                           # 6 half-resolution rows down
    other = 60 + 10 * smooth(rng.normal(size=(picture.H, picture.W)))
    g = picture.ground(np.uint8(np.clip([base, shifted, other], 0, 255)))
    assert g[0] @ g[1] < picture.SAME
    assert picture.ground_like(g[:1], g[1:2])[0, 0] > picture.SAME
    assert picture.ground_like(g[:1], g[2:3])[0, 0] < picture.NEAR


def chapters_and_sync():
    """Periodic auto-chapters are ignored, multilingual named chapters are read, and sync_blocks uses core.align()."""
    periodic = [(f'Chapter {k}', 300. * k, 300. * (k + 1)) for k in range(6)]
    assert real.is_periodic(periodic) and real.named_chapters(periodic) == {}
    mixed = [('Recap', 0., 60.), ('Cold Open', 60., 180.), ('Intro', 180., 240.), ('Act I', 240., 2400.), ('Credits', 2400., 2500.)]
    assert not real.is_periodic(mixed)
    assert real.named_chapters(mixed) == {'recap': (0., 60.), 'opening': (180., 240.), 'credits': (2400., 2500.)}
    # Synchronize 4 episodes with true onsets [100, 150, 120, 180] frames and one bad edge
    onsets = [100, 150, 120, 180]
    found = [[] for _ in range(4)]
    for i in range(4):
        for j in range(4):
            if i != j:
                lag = onsets[j] - onsets[i] + (50 if (i, j) == (0, 3) else 0)
                found[i].append((0, 100, 400, j, lag))
    fit, kept, comp = real.sync_blocks(found, 4)
    assert len(set(comp)) == 1 and np.allclose(fit - fit.mean(), np.array(onsets) - np.mean(onsets))


def black_lead():
    """Long black pauses (>3 s) before the first credits card are not swallowed into credits."""
    story, card, black = picture.STORY, picture.CARD, picture.BLACK
    saved = picture.load, picture.grab, picture.kind
    plan = [(story, 20), (black, 12), (card, 30)]
    true = np.repeat([k for k, _ in plan], [round(10 * d) for _, d in plan])
    t = np.arange(len(true)) / 10
    keys = np.array([0, 100, 200, 320, 420, 520, 610])
    picture.load = lambda path: (t[keys], true[keys], len(t) / 10)
    picture.grab = lambda path, a, s, skip='none': (t[(t >= a - 1e-6) & (t <= a + s)], true[(t >= a - 1e-6) & (t <= a + s)])
    picture.kind = lambda x: x
    try:
        cue, _ = picture.credits(None)
    finally:
        picture.load, picture.grab, picture.kind = saved
    assert cue is not None and cue[0] >= 31.5, cue


def localized_title():
    """A drawing that persists across the search window is rejected; a localized short title is kept."""
    saved = picture.grab, overlay.outlines, overlay.likeness
    t = np.linspace(100., 130., 301)
    shape = np.ones(1, 'c8')
    picture.grab = lambda path, a, s, plane='gray': (t, np.zeros((len(t), 1, 1), 'u1'))
    overlay.outlines = lambda frames: np.zeros((len(frames), 1), 'c8')
    try:
        # 1. Persistent shape covering >50% of the window -> rejected
        overlay.likeness = lambda sh, z: np.where((t >= 106) & (t <= 124), .6, .05)
        assert overlay.edges(None, shape, 115.) is None
        # 2. Shape hitting an inner edge of the window -> rejected
        overlay.likeness = lambda sh, z: np.where(t <= 116, .6, .05)
        assert overlay.edges(None, shape, 115.) is None
        # 3. Localized 6 s title strictly inside the window -> kept
        overlay.likeness = lambda sh, z: np.where((t >= 112) & (t <= 118), .6, .05)
        cue = overlay.edges(None, shape, 115.)
        assert cue is not None and 111.5 <= cue[0] <= 112.5 and 117.5 <= cue[1] <= 118.5, cue
    finally:
        picture.grab, overlay.outlines, overlay.likeness = saved


def seasonal_openings():
    """Isolated non-wide blocks and brief quotes of a shared theme are rejected as audio openings."""
    # Non-wide early block is ignored when 'wide' is provided
    isolated = dict(block=[(50., 75.)], wide=[])
    assert real.cues(isolated, None, 2500)['opening'] is None
    # A wide early block is kept
    shared = dict(block=[(100., 190.)], wide=[(100., 190.)])
    assert real.cues(shared, None, 2500)['opening'] == (100., 190.)
    # Brief theme quote (18.7 s) inside a season whose opening is ~90 s is dropped
    season_ops = [(100., 190.)] * 5 + [(288., 306.7)]
    assert real.keep_openings(season_ops) == [(100., 190.)] * 5 + [None]
    # Season where fewer than half the episodes share an opening keeps none
    sparse = [(100., 130.), None, None, None, None]
    assert real.keep_openings(sparse) == [None] * 5


for test in (segmentation, markov, storage, silence, cycles, alignment, roles, labelling, merging, decision, geometry, bounds, cards, scenes, whole, fusion, grounds, replayed, edges, overlaid, scene_again, rolling, dedication, still_title, season_dark, lone_cards, doubtful, proof_of_credits, one_scene, shared_end,
             expected_dark, languages_and_cards, ground_shift, chapters_and_sync, black_lead, localized_title, seasonal_openings):
    test()
    print('ok', test.__name__)
