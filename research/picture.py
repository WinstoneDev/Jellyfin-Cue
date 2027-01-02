"""Picture evidence at the end of an episode. Run: python picture.py <folder with one sub-folder per season>

First only the key frames of the last twelve minutes, then every frame around the change that matters.
"""
import queue
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np

CACHE = Path(__file__).parent / '.cache' / 'picture'
VIDEO = {'.mkv', '.mp4', '.avi', '.m4v'}
W, H, TAIL = 320, 180, 720
DECODER = None                                              # hardware decoder of ffmpeg: vaapi for all, d3d11va or qsv where few frames are read
ON_CHIP = 'scale_vaapi=w=1280:h=720:format=nv12,hwdownload,format=nv12,'            # smaller before it leaves the chip: the copy is what costs

LONG_GAP, SCENE, FADE = 10.5, 8, .2                          # seconds
CLOSE, LASTING = 60, 20                                      # seconds to the end of the file; longer than a screen of the story
STORY, BLACK, CARD = 0, 1, 2
LATE, PAGES, SAME, NEAR = 300, 35, .6, .35                  # seconds, then likeness of two grounds

BEFORE, AFTER, DARK = 4, 15, .8                             # seconds around the last line of a recap, shortest dark
RATE, LEARN, SLIDE, GAP = 6, 4, 200, 10                     # pictures by second, episodes read in full, longest shift, seconds that differ
ALIKE, FLAT = .8, 3                                         # likeness of two pictures, grey levels of a plain one
FIRST, TWIN = 60, .9                                        # seconds searched for titles seen once, likeness of two cards


def kind(frames, least=10, most_grey=3, thin=.35):
    """Story picture, empty picture, or card: thin ink on a plain ground with almost no grey around it.

    The ground may have any level: white names on black, black names on white, a title on a red screen. An empty
    picture is the ground alone, black in most series."""
    out = np.zeros(len(frames), 'i1')
    for k, frame in enumerate(frames):
        x = frame.astype('i2')
        x -= int(np.median(x))
        light, dark = (x > least).sum(), (x < -least).sum()
        if dark > light:
            x, light, dark = -x, dark, light
        if light + dark < .0005 * x.size:
            out[k] = BLACK
            continue
        peak = np.partition(x, -29, axis=None)[-29]           # strongest .05%: the ink, whatever its level
        ink = x > max(least, .4 * peak)
        grey = ((np.abs(x) > 2) & ~ink).sum()
        steps = (ink[:, 1:] != ink[:, :-1]).sum()
        bold = steps > .2 * ink.sum() and grey <= .5 * ink.sum()        # thick letters need a cleaner ground
        if bold or steps > thin * ink.sum() and grey <= most_grey * ink.sum():
            out[k] = CARD
    return out


def best_run(kinds):
    """First and last card of the run with most cards. Two story pictures since the last card end a run."""
    best, start, cards, story, found = 1, None, 0, 0, None
    for k, v in enumerate(kinds):
        if v == STORY:
            story += 1
        elif v == CARD:
            if start is None or story > 1:
                start, cards = k, 0
            story, cards = 0, cards + 1
            if cards > best:
                best, found = cards, (start, k)
    return found


def proved(first, last, length):
    """A screen of text in the story is shorter than credits. Only what ends the file may be short."""
    return length - last <= CLOSE or last - first >= LASTING


def places(t, kinds):
    """Where cards may follow each other unseen: between two story pictures, with a card in between. Longest first."""
    story = np.r_[np.flatnonzero(kinds == STORY), len(t) - 1]
    out = [(float(t[a]), float(t[b])) for a, b in zip(story, story[1:]) if (kinds[a + 1:b] == CARD).any()]
    return sorted(out, key=lambda v: v[0] - v[1])


def seconds_of_story(t, kinds):
    """Total time during which the picture shown is story."""
    return float(np.diff(t)[kinds[:-1] == STORY].sum())


def split(t, kinds, run, look):
    """Cut a run at each gap between two cards that holds a scene, and keep the part with most cards.

    look(a, b) classifies every frame from a to b. It is called when a key picture between the two cards is not a
    card. When no key picture is known for LONG_GAP seconds, look(a, b, 'bidir') first gives the few frames that are
    not coded in both directions, at a sixth of the cost: they are enough if they are close and none is story.
    """
    cards = [k for k in range(run[0], run[1] + 1) if kinds[k] == CARD]
    parts = [[cards[0]]]
    for i, j in zip(cards, cards[1:]):
        doubt = j > i + 1
        if not doubt and t[j] - t[i] > LONG_GAP:
            at, seen = look(t[i], t[j], 'bidir')
            doubt = (seen == STORY).any() or np.diff(np.r_[t[i], at, t[j]]).max() > LONG_GAP
        if doubt and seconds_of_story(*look(t[i], t[j])) >= SCENE:
            parts.append([])
        parts[-1].append(j)
    best = max(parts, key=len)
    return (best[0], best[-1]) if len(best) > 1 else None


def first_story(t, kinds, least=FADE):
    """Start of the first story that lasts, or reaches the last frame. A shorter one is a fade between two cards."""
    edge = np.flatnonzero(np.diff(np.r_[False, kinds == STORY, False])).reshape(-1, 2)
    for a, b in edge:
        if b == len(t) or t[b] - t[a] >= least:
            return float(t[a])
    return None


def credits(path):
    """Start and end of the credits cards, or None. Returns also the number of pictures decoded in full."""
    t, frames, length = load(path)
    kinds, decoded = kind(frames), 0

    def look(a, b, skip='none'):
        nonlocal decoded
        at, pictures = grab(path, a, b - a + .001, skip)
        decoded += len(at)
        return at, kind(pictures)

    run = best_run(kinds)
    if run is None or t[run[1]] < length - 60:               # key frames too sparse, or a screen in the story: look at
        shown = t[run[1]] - t[run[0]] if run else 0          # the last minute, then between the story pictures around a
        for a, b in [(max(0, length - 60), length + 1)] + places(t, kinds)[:3]:               # card: longest shown wins
            if b - a > shown:
                at, seen = (v[::12] for v in look(a, b))
                late = best_run(seen)
                if late and at[late[1]] - at[late[0]] > shown:
                    shown, best = at[late[1]] - at[late[0]], (at, seen, late)
        if run is None or shown > t[run[1]] - t[run[0]]:
            t, kinds, run = best if shown else (t, kinds, run)
    run = run and split(t, kinds, run, look)
    if run is None:
        return None, decoded
    a, b = run
    while a and kinds[a - 1] == BLACK and t[run[0]] - t[a - 1] <= 3.:
        a -= 1
    first = t[a]
    if a:                                                    # the change is between two known pictures
        at, seen = look(t[a - 1], t[a])
        story = np.flatnonzero(seen == STORY)
        if len(story) and story[-1] + 1 < len(at):
            first = at[story[-1] + 1]
    if a < run[0]:                                           # a scene may hide in the dark before the first card
        at, seen = look(t[a], t[run[0]])
        if seconds_of_story(at, seen) >= SCENE:
            first = at[np.flatnonzero(seen[:-1] == STORY)[-1] + 1]
    c, at, seen = b + 1, np.zeros(0), np.zeros(0, 'i1')
    while True:                                              # so is the end: stop before the first story that lasts
        while c < len(t) and kinds[c] == BLACK:              # a last logo may follow the dark
            c += 1
        after = min(length, t[c] + 1.5) if c < len(t) else length      # a key picture may fall in a fade
        more = look(at[-1] if len(at) else t[b], after + .001)
        new = more[0] > (at[-1] if len(at) else -1)
        at, seen = np.r_[at, more[0][new]], np.r_[seen, more[1][new]]
        scene = first_story(at, seen, 1)
        c += 1
        if scene is not None or after >= length:
            break
    lit = np.flatnonzero(seen != BLACK)
    if scene is None and len(lit) and lit[-1] + 1 < len(at):  # the dark that ends the file is not shown as credits
        after = at[lit[-1] + 1]
    last = after if scene is None else scene
    return (float(first), float(last)) if proved(first, last, length) else None, decoded


def small(path, start, seconds):
    """Six pictures by second, on a regular clock, as rows of 80 x 45 grey levels."""
    t, frames = grab(path, start, seconds)
    if len(t) < 2:
        return start, np.zeros((0, 3600), 'f4')
    at = np.searchsorted(t, np.arange(t[0], t[-1], 1 / RATE)).clip(0, len(t) - 1)
    return float(t[0]), frames[at].reshape(len(at), H // 4, 4, W // 4, 4).mean((2, 4)).reshape(len(at), -1).astype('f4')


def ends_together(clips, begins):
    """Where the pictures shared by the season stop, in each clip: last one, and middle of the dark that follows it.

    clips: time of the first picture and pictures of each episode. begins: time where the opening starts.
    The black bars are cut off: they look alike in every film."""
    full = np.median([np.quantile(x, .95, 0) for _, x in clips], 0).reshape(H // 4, W // 4)
    r, c = np.flatnonzero(full.max(1) > 25), np.flatnonzero(full.max(0) > 25)
    if len(r) < 10 or len(c) < 10:
        return [None] * len(clips)
    inside = np.zeros_like(full, bool)
    inside[r[0] + 1:r[-1], c[0] + 1:c[-1]] = True
    clips, seen = [(t, x[:, inside.ravel()]) for t, x in clips], []
    for _, x in clips:
        z = x - x.mean(1, keepdims=True)
        size = np.sqrt((z * z).mean(1))
        seen.append((z / np.maximum(size, 1)[:, None] / np.sqrt(x.shape[1]), size))
    out = []
    for k, ((t, x), (z, size)) in enumerate(zip(clips, seen)):
        last = []
        for j, (other, bright) in enumerate(seen):
            if j == k:
                continue
            like = z @ other.T
            same = (like > ALIKE) & (size[:, None] > FLAT) & (bright[None] > FLAT)
            shift = max(range(-SLIDE, SLIDE + 1), key=lambda d: np.trace(same, d))
            i = np.arange(max(0, -shift), min(len(z), len(other) - shift))
            if not len(i):
                continue
            near = [np.clip(i + shift + d, 0, len(other) - 1) for d in (-1, 0, 1)]
            ok = np.any([same[i, n] for n in near], 0)       # fast cuts do not fall on the same instants of the clock
            hit = np.flatnonzero(ok & (i >= (begins[k] - t) * RATE))
            if len(hit) < 5 * RATE:
                continue
            steady = np.convolve(ok, np.ones(RATE), 'valid') >= RATE - 1      # a second in common, not one picture
            end = int(np.median(hit))                        # from the middle of what is shared, over the short gaps
            for m in np.flatnonzero(steady):
                if end < m + RATE and m <= end + GAP * RATE:
                    end = max(end, m + int(np.flatnonzero(ok[m:m + RATE])[-1]))
            last.append(i[end])
        if 2 * len(last) < len(clips) - 1:
            out.append(None)
            continue
        a = b = int(np.median(last)) + 1
        if a >= len(x) - 1:                                  # still in common where the reading stops: the end was not seen
            out.append(None)
            continue
        low = 40.
        while b < len(x) and size[b] <= FLAT and x[b].mean() < min(low + 1, 40):       # a scene that rises from the dark is story
            low = min(low, x[b].mean())
            b += 1
        out.append((t + a / RATE, t + (a + b) / 2 / RATE))
    return out


def opening_ends(files, openings, workers):
    """End of each opening, read in the picture: the music may change under the same pictures, or last after them.

    A few episodes are read in full and give the length; in the others only the seconds around the end are read."""
    known = [k for k, o in enumerate(openings) if o]
    ends = [o and o[1] for o in openings]
    if len(known) < LEARN:
        return ends
    first = (known[1:] + known[:1])[:LEARN]                  # the first episode is often apart
    with ThreadPoolExecutor(workers) as pool:
        clips = list(pool.map(lambda k: small(files[k], openings[k][0], 130), first))
        found = ends_together(clips, [openings[k][0] for k in first])
        length = [e[0] - openings[k][0] for k, e in zip(first, found) if e]
        if len(length) < 3 or np.ptp(length) > 6:
            return ends
        around = [openings[k][0] + float(np.median(length)) for k in known]
        clips = list(pool.map(lambda v: small(files[v[0]], max(0, v[1] - 14), 22), zip(known, around)))
    for k, e in zip(known, ends_together(clips, [t for t, _ in clips])):
        if e:
            ends[k] = e[1]
    return ends


def ground(frames, side=9):
    """Fine relief of each picture, its strong edges cut so that the ground counts more than the words on it."""
    x = frames.astype('f4')
    c = np.pad(x, ((0, 0), (side // 2 + 1, side // 2), (side // 2 + 1, side // 2)), 'edge').cumsum(1).cumsum(2)
    mean = (c[:, side:, side:] - c[:, :-side, side:] - c[:, side:, :-side] + c[:, :-side, :-side]) / side ** 2
    x = np.clip(x - mean, -6, 6)[:, ::2, ::2].reshape(len(x), W * H // 4)
    x -= x.mean(1, keepdims=True)
    return x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1)


def lit(grounds, kinds):
    """Grounds that can be shared. All that is left of a black picture is the edge of its bars: a dark scene has the same."""
    return np.where((kinds == BLACK)[:, None], 0, grounds)


def closing(t, likeness, kinds, until):
    """First key picture of the unbroken run of credits that stops at picture `until`, or None.

    A picture belongs to it if it is no story, or looks like a late picture of two other episodes (of the other one
    when there are two). One or two pages found nowhere else are stepped over, for at most PAGES seconds, if two shared pages come before.
    """
    def lands(b):
        """Two shared pages close to each other: a title seen alone before a last scene is not enough."""
        return likeness[b] >= NEAR and ((likeness[:b + 1] >= NEAR) & (t[:b + 1] >= t[b] - PAGES)).sum() > 1

    def names(b):
        """Cards without story between them, two of them shared: the last ones may belong to this episode."""
        c = b + 1
        while c and kinds[c - 1] != STORY:
            c -= 1
        return kinds[b] == CARD and ((likeness[c:b + 1] >= SAME) & (kinds[c:b + 1] == CARD)).sum() > 1

    a = until
    while a:
        if kinds[a - 1] != STORY or likeness[a - 1] >= NEAR:
            a -= 1
            continue
        alone = np.cumsum(((kinds[:a] == STORY) & (likeness[:a] < NEAR))[::-1])[::-1]       # cards in between do not count
        far = [b for b in range(a - 2, -1, -1) if alone[b] <= 2 and t[min(a, len(t) - 1)] - t[b] <= PAGES and (lands(b) or names(b))]
        if not far:
            break
        a = far[0]
    sure = np.flatnonzero(likeness[a:until] * (kinds[a:until] == STORY) >= SAME)
    if not len(sure):
        return None
    shared = np.flatnonzero((likeness[a:a + sure[0]] >= SAME) & (kinds[a:a + sure[0]] == CARD))
    a += shared[0] if len(shared) > 1 else sure[0]             # names on black may come first, then a logo that fades in
    while a and kinds[a - 1] != STORY:
        a -= 1
    return a


def ground_like(x, y, max_shift=12):
    """Best cosine similarity between normalized ground vectors, allowing vertical shifts of +/- max_shift rows."""
    if not len(x) or not len(y):
        return np.zeros((len(x), len(y)), 'f4')
    rows, cols = H // 2, W // 2
    best = x @ y.T
    if max_shift <= 0:
        return best
    a = x.reshape(len(x), rows, cols)
    b = y.reshape(len(y), rows, cols)
    shifts = [dy for dy in range(-max_shift, max_shift + 1, 2) if dy != 0]
    k = 8 if cols % 8 == 0 else 1
    ca = np.ascontiguousarray(a.reshape(len(x), rows, cols // k, k).mean(axis=3) if k > 1 else a)
    cb = np.ascontiguousarray(b.reshape(len(y), rows, cols // k, k).mean(axis=3) if k > 1 else b)
    ra = (ca * ca).sum(axis=2)
    rb = (cb * cb).sum(axis=2)
    coarse = best.copy()
    for dy in shifts:
        pa = (ca[:, dy:, :] if dy > 0 else ca[:, :dy, :]).reshape(len(x), -1)
        pb = (cb[:, :-dy, :] if dy > 0 else cb[:, -dy:, :]).reshape(len(y), -1)
        na = np.sqrt(np.maximum((ra[:, dy:] if dy > 0 else ra[:, :dy]).sum(1, keepdims=True), 1e-12))
        nb = np.sqrt(np.maximum((rb[:, :-dy] if dy > 0 else rb[:, -dy:]).sum(1, keepdims=True), 1e-12))
        np.maximum(coarse, (pa @ pb.T) / (na @ nb.T), out=coarse)
    if k == 1:
        return coarse
    # Verify only pairs that could improve over exact dy=0 and reach NEAR
    ii, jj = np.nonzero((coarse >= NEAR * .5) & (coarse > best))
    if not len(ii):
        return best
    ra_f = (a * a).sum(axis=2)
    rb_f = (b * b).sum(axis=2)
    for start in range(0, len(ii), 256):
        ci, cj = ii[start:start + 256], jj[start:start + 256]
        cand = best[ci, cj]
        for dy in shifts:
            pa = (a[ci, dy:, :] if dy > 0 else a[ci, :dy, :]).reshape(len(ci), -1)
            pb = (b[cj, :-dy, :] if dy > 0 else b[cj, -dy:, :]).reshape(len(cj), -1)
            na = np.sqrt(np.maximum((ra_f[ci, dy:] if dy > 0 else ra_f[ci, :dy]).sum(1), 1e-12))
            nb = np.sqrt(np.maximum((rb_f[cj, :-dy] if dy > 0 else rb_f[cj, -dy:]).sum(1), 1e-12))
            np.maximum(cand, (pa * pb).sum(1) / (na * nb), out=cand)
        best[ci, cj] = cand
    return best


def repeated(files, spans, workers=4):
    """Credits written on a ground that comes back at the end of every episode, which no black card announces.

    For each file: the start of these credits and the last picture of the run, or None. spans: what credits() found.
    """
    seen = []
    for path in files:
        t, frames, length = load(path)
        keep = t > length - LATE
        kinds = kind(frames[keep])
        seen.append((t[keep], lit(ground(frames[keep]), kinds), kinds, length))

    n = len(files)
    pairs = [(i, j) for i in range(n) for j in range(i + 1, n) if len(seen[i][1]) and len(seen[j][1])]
    pair_max = {}

    def compare(pair):
        i, j = pair
        sim = ground_like(seen[i][1], seen[j][1])
        return pair, sim.max(1), sim.max(0)

    with ThreadPoolExecutor(workers) as pool:
        for (i, j), mi, mj in pool.map(compare, pairs):
            pair_max[(i, j)] = mi
            pair_max[(j, i)] = mj

    def one(q):
        t, x, kinds, length = seen[q]
        others = [pair_max[(q, k)] for k in range(n) if k != q and (q, k) in pair_max]
        if not others or not len(t):
            return None
        likeness = np.sort(others, 0)[-min(2, len(others))]
        if spans[q]:
            until = int(np.searchsorted(t, spans[q][0]))
        else:                                                # a last logo may not be shared
            known = np.flatnonzero((likeness >= SAME) & (t > length - 30))
            until = int(known[-1]) + 1 if len(known) else 0
        a = closing(t, likeness, kinds, until)
        if a is None:
            return None
        first = float(t[a])
        if a:                                                # every frame between the last scene and the first card
            at, frames = grab(files[q], t[a - 1], t[a] - t[a - 1] + .001)
            pages = np.concatenate([y[(z > size - 90)] for k, (z, y, _, size) in enumerate(seen) if k != q])
            story = (kind(frames) == STORY) & (ground_like(ground(frames), pages).max(1) < NEAR)
            edge = np.flatnonzero(np.diff(np.r_[False, story, False])).reshape(-1, 2)
            if len(edge) > 1 and edge[-1][1] < len(at) and at[edge[-1][1]] - at[edge[-1][0]] < 1:
                edge = edge[:-1]                             # the ground coming out of the dark
            if len(edge) and edge[-1][1] < len(at):
                first = float(at[edge[-1][1]])
        return first, float(t[until - 1])

    with ThreadPoolExecutor(workers) as pool:
        return list(pool.map(one, range(len(files))))


def longest_dark(t, kinds):
    """Start and end of the longest black passage of at least DARK seconds, or None. The end is the next picture."""
    edge = np.flatnonzero(np.diff(np.r_[False, kinds == BLACK, False])).reshape(-1, 2)
    found = [(float(t[a]), float(t[min(b, len(t) - 1)])) for a, b in edge]
    best = max(found, key=lambda v: v[1] - v[0], default=(0, 0))
    return best if best[1] - best[0] >= DARK else None


def unit(frames):
    x = frames[:, ::2, ::2].reshape(len(frames), W * H // 4).astype('f4')
    x -= x.mean(1, keepdims=True)
    return x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1)


def first_titles(t, kinds, known, spoken):
    """Titles that open a file, or None: from its first picture to the last card, around a card known in the season.

    known: for each picture, whether two other episodes show the same card. Nothing may be said before the end, so that
    a scene is never taken for a logo. A scene that lasts two seconds after the known card ends the titles.
    """
    at = np.flatnonzero(known & (kinds == CARD))
    if not len(at):
        return None
    last, story = at[0], None
    for k in range(at[0], len(t)):
        if kinds[k] == STORY:
            story = k if story is None else story
            if t[k] - t[story] >= 2:
                break
        else:
            story = None
            if kinds[k] == CARD:
                last = k
    end = float(t[min(last + 1, len(t) - 1)])
    lit = np.flatnonzero(kinds != BLACK)[0]
    return None if any(s < end for s in spoken) else (float(t[lit]), end)


def titles(path, shown, spoken):
    """shown: the cards seen before the opening of each other episode."""
    t, frames = grab(path, 0, FIRST)
    kinds, x = kind(frames, thin=.2), unit(frames)             # the title of the series has thicker letters
    like = np.sort([(x @ unit(c[::6]).T).max(1) for c in shown], 0)[-2]
    return first_titles(t, kinds, like >= TWIN, spoken)


def chip():
    """Options of ffmpeg to decode on the chip and keep the pictures there."""
    return ['-hwaccel', 'vaapi', '-hwaccel_output_format', 'vaapi']


def grab(path, start, seconds, skip='none', plane='gray'):
    """Times and small grey frames between two instants. skip: 'nokey' for key frames only, 'none' for every frame.

    plane: 'gray', or 'v' and 'u' for how red or blue the picture is, whatever its light."""
    def read(hardware, first=''):
        return subprocess.run(['ffmpeg', '-hide_banner', '-nostdin', *hardware, '-skip_frame', skip, '-copyts',
                               '-ss', f'{start:.3f}', '-i', str(path), '-to', f'{start + seconds:.3f}', '-map', '0:v:0', '-an', '-sn',
                               '-vf', first + (f'scale={W}:{H}:flags=area,format=gray,showinfo' if plane == 'gray'
                               else f'format=yuv420p,extractplanes={plane},scale={W}:{H}:flags=area,showinfo'), '-fps_mode', 'passthrough',
                               '-f', 'rawvideo', '-'], capture_output=True, check=not first)

    run = read(chip(), ON_CHIP) if DECODER == 'vaapi' else None
    if run is None or run.returncode or not run.stdout:      # a codec the chip does not know
        run = read(['-hwaccel', DECODER] if DECODER and skip != 'none' and run is None else [])
    times = np.array([float(t) for t in re.findall(rb'\bpts_time:\s*(-?[\d.]+)', run.stderr)])
    frames = np.frombuffer(run.stdout, 'u1').reshape(-1, H, W)
    n = min(len(times), len(frames))
    order = np.argsort(times[:n], kind='stable')              # key frames may leave the decoder out of order
    return times[order], frames[order]


def grab_merged(path, windows, overhead=1.5, unit=0.1, skip='none', plane='gray'):
    """Decode disjoint or near windows using core.merge_windows(), returning frames sliced per original window."""
    if not windows:
        return []
    merged = core.merge_windows(windows, overhead, unit)
    chunks = [grab(path, a, b - a, skip=skip, plane=plane) for a, b in merged]
    out = []
    for a, b in windows:
        k = next(i for i, (ma, mb) in enumerate(merged) if ma <= a and b <= mb)
        t, frames = chunks[k]
        mask = (t >= a - 1e-6) & (t <= b + 1e-6)
        out.append((t[mask], frames[mask]))
    return out


def follow(path, start, seconds, planes, step):
    """One picture in `step`, in several planes, as they are decoded: its time and its frames.

    The caller stops when it has seen enough, and the decoding stops with it."""
    seen = False
    if DECODER == 'vaapi':
        for found in stream(path, start, seconds, planes, step, True):
            seen = True
            yield found
    if not seen:                                             # no chip, or a codec it does not know
        yield from stream(path, start, seconds, planes, step)


def stream(path, start, seconds, planes, step, on_chip=False):
    """What follow() gives, decoded on the chip or not."""
    small = f'scale={W}:{H}:flags=area,format=gray'
    names = ''.join(f'[p{k}]' for k in range(len(planes)))
    graph = f"[0:v:0]select='not(mod(n,{step}))',{ON_CHIP if on_chip else ''}showinfo,split={len(planes)}{names}"
    for k, plane in enumerate(planes):
        graph += f';[p{k}]' + ('' if plane == 'gray' else f'format=yuv420p,extractplanes={plane},') + f'{small}[q{k}]'
    graph += ';' + names.replace('p', 'q') + (f'vstack={len(planes)}' if len(planes) > 1 else 'null') + '[out]'
    run = subprocess.Popen(['ffmpeg', '-hide_banner', '-nostdin', *(chip() if on_chip else []), '-copyts', '-ss', f'{start:.3f}', '-i', str(path),
                            '-to', f'{start + seconds:.3f}', '-filter_complex', graph, '-map', '[out]',
                            '-fps_mode', 'passthrough', '-f', 'rawvideo', '-'], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    times = queue.Queue()

    def listen():
        for line in run.stderr:
            found = re.search(rb'\bpts_time:\s*(-?[\d.]+)', line)
            if found:
                times.put(float(found[1]))
    reader = threading.Thread(target=listen, daemon=True)
    reader.start()
    try:
        size = W * H * len(planes)
        while len(data := run.stdout.read(size)) == size:
            yield times.get(timeout=60), np.frombuffer(data, 'u1').reshape(len(planes), H, W)
    finally:
        run.kill()
        run.wait()
        reader.join()
        run.stdout.close()
        run.stderr.close()


def load(path):
    """Key frames of the last twelve minutes."""
    saved = CACHE / f'{path.parent.name[:24]}__{path.stem[:60]}.npz'
    if not saved.exists():
        length = float(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0',
                                       str(path)], capture_output=True, check=True, text=True).stdout)
        t, frames = grab(path, max(0, length - TAIL), TAIL + 5, 'nokey')
        np.savez_compressed(saved, t=t, frames=frames, length=length)
    z = np.load(saved)
    order = np.argsort(z['t'])
    return z['t'][order], z['frames'][order], float(z['length'])


if __name__ == '__main__':
    CACHE.mkdir(parents=True, exist_ok=True)
    files = sorted(f for f in Path(sys.argv[1]).rglob('*') if f.suffix in VIDEO)
    print('key frames', flush=True)
    t = time.time()
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(load, files))
    print(len(files), 'files', round(time.time() - t), 's', flush=True)
    t = time.time()
    with ThreadPoolExecutor(3) as pool:
        for f, (span, decoded) in zip(files, pool.map(credits, files)):
            print(f.parent.name[:12], f.stem[:28], load(f)[2], span and [round(v, 2) for v in span], decoded, flush=True)
    print(round(time.time() - t), 's')
