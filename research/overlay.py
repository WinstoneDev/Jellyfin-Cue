"""The same words drawn on different pictures: a title laid over a scene, or the card that announces a recap.

Only the outlines are compared, without their sign, so that light ink on dark and dark ink on light look the same.
"""
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import picture

EDGE = 8                                                     # weakest step of grey that counts as an outline
REACH = 5                                                    # half side of the zone where outlines must turn, in cells
AGREE, HIT, AREA = .4, .45, 400                              # two cells, two pictures, smallest title in cells
SEEN = .25                                                   # drawing common to all: .34 to .74 on it, .14 at most elsewhere
PAIRS, OFTEN = 6, .02                                        # pairs kept for two episodes, share of pictures of a mere set
THIN = .5                                                    # seconds between two pictures kept
APART = 10                                                   # seconds between two different pictures
FIRST_CARDS, LATE, SMALL = 30, 3, 100                        # seconds read after the start of the credits, move worth it, cells
EVEN, LEARN = 48, 4                                         # pictures skipped to see every title that stays, episodes read so
STEP, AROUND = 6, 15                                         # pictures skipped, longest half title
ROWS = (picture.H - 4) // 2                                  # rows of cells in a picture


def box(x, r):
    """Sum of each picture over a square of half side r."""
    for ax in (1, 2):
        c = np.cumsum(np.pad(x, [(0, 0)] + [(r + 1, r) if a == ax else (0, 0) for a in (1, 2)]), ax)
        n = x.shape[ax]
        x = np.take(c, np.arange(2 * r + 1, 2 * r + 1 + n), ax) - np.take(c, np.arange(n), ax)
    return x


def outlines(frames):
    """One complex number per cell of 2 x 2 pixels: twice the angle of the outline. Long straight lines are removed.

    Letters turn in every direction within a small zone; the side of a door or of the frame does not."""
    out = []
    for k in range(0, len(frames), 64):
        x = frames[k:k + 64].astype('f4')
        z = x[:, 2:-2, 4:] - x[:, 2:-2, :-4] + 1j * (x[:, 4:, 2:-2] - x[:, :-4, 2:-2])
        size = np.abs(z)
        z = np.where(size > EDGE, (z / np.maximum(size, 1)) ** 2, 0)
        z = z.reshape(len(z), z.shape[1] // 2, 2, z.shape[2] // 2, 2).mean((2, 4))
        turning = 1 - np.abs(box(z, REACH)) / np.maximum(box(np.abs(z), REACH), 1e-3)
        out.append((z * np.clip((turning - .35) / .3, 0, 1)).astype('c8').reshape(len(z), -1))
    return np.concatenate(out) if out else np.zeros((0, 1), 'c8')


def in_place(drawing, z):
    """Agreement on the outlines of the drawing alone, where it was learnt: enough to learn it, and much faster."""
    at = np.flatnonzero(drawing)
    return (z[:, at] @ drawing[at].conj()).real / max(1, len(at))


def likeness(drawing, z):
    """Best agreement on the outlines of the drawing alone, wherever it is: 1 for the same drawing, under .1 for another picture.

    A title may roll up the screen, and black bars move it by a few pixels."""
    if not len(z):
        return np.zeros(0)
    size = 2 * ROWS, z.shape[1] // ROWS                      # room to leave by the top or the bottom, not by the sides
    sought = np.fft.fft2(drawing.reshape(ROWS, -1), size).conj()
    out = [np.fft.ifft2(np.fft.fft2(x.reshape(ROWS, -1), size) * sought).real.max() for x in z]
    return np.array(out) / max(1, np.count_nonzero(drawing))


def drawing(z, least):
    """Outlines that a group of pictures has in common."""
    m = z.mean(0)
    size = np.abs(m)
    return np.where(size > least, m / np.maximum(size, 1e-6), 0).astype('c8')


def common(episodes, least=3):
    """Drawing found in most episodes, at least `least`, and its best time in each of them, or None.

    episodes: for each one, times and outlines of a few pictures."""
    seen = []
    for t, z in episodes:
        keep = []                                            # pictures too close teach nothing
        for k, x in enumerate(t):
            if not keep or x - t[keep[-1]] > THIN:
                keep.append(k)
        seen.append((t[keep], z[keep]))
    who = np.concatenate([np.full(len(t), k) for k, (t, _) in enumerate(seen)])
    if len(set(who)) < least:
        return None
    t, z = np.concatenate([t for t, _ in seen]), np.concatenate([z for _, z in seen])
    flat, ink = np.c_[z.real, z.imag].astype('f4'), (np.abs(z) > .3).astype('f4')
    made = []
    for a in range(len(seen)):
        for b in range(a):
            i, j = np.flatnonzero(who == a), np.flatnonzero(who == b)
            if not len(i) or not len(j):
                continue
            s = flat[i] @ flat[j].T / np.sqrt(ink[i] @ ink[j].T + 300)
            for _ in range(PAIRS):
                p, q = np.unravel_index(np.argmax(s), s.shape)
                both = (z[i[p]] * z[j[q]].conj()).real > AGREE
                if both.sum() >= AREA:
                    made.append(drawing((z[[i[p], j[q]]]) * both, 0))
                s[np.ix_(np.abs(t[i] - t[i[p]]) < APART, np.abs(t[j] - t[j[q]]) < APART)] = -np.inf
    best = None
    for shape in made:
        s = in_place(shape, z)
        top = np.array([s[who == k].max(initial=0) for k in range(len(seen))])
        score = (top >= HIT).sum(), top.sum()
        if score[0] >= least and (s >= HIT).sum() < max(OFTEN * len(s), 4 * len(seen)) and (best is None or score > best[0]):
            best = score, s
    if best is None:
        return None
    hits = [np.flatnonzero((who == k) & (best[1] >= HIT)) for k in range(len(seen))]
    hits = [h[np.argmax(best[1][h])] if len(h) else None for h in hits]
    shape = drawing(z[[h for h in hits if h is not None]], AGREE)
    return shape, [None if h is None else float(t[h]) for h in hits]


def first_seconds(path, seconds, plane='gray'):
    """Times and outlines of the first pictures, and when a picture comes out of the dark: first one, then after each pause."""
    t, frames = picture.grab(path, 0, seconds, plane=plane)
    lit = np.r_[False, picture.kind(frames) != picture.BLACK, False]
    edge = np.flatnonzero(np.diff(lit)).reshape(-1, 2)
    out = [float(t[a]) for k, (a, _) in enumerate(edge) if not k or t[a] - t[edge[k - 1][1]] >= picture.DARK]
    return t[::STEP], outlines(frames[::STEP]), out or [0.]


def few(path, start, stop):
    """Times and outlines of the pictures that are cheap to decode: one every two or three seconds."""
    t, frames = picture.grab(path, start, stop - start, 'bidir')
    return t, outlines(frames)


def regular(path, start, stop):
    """Times and outlines of one picture every EVEN: a title that stays longer than that is always seen.

    Most of the cost is the decoding. The cheap pictures depend on the coder, which may leave none on a still title."""
    t, z = [], []
    for at, frames in picture.follow(path, start, stop - start, ['gray'], EVEN):
        t.append(at)
        z.append(outlines(frames)[0])
    return np.array(t), np.array(z) if z else outlines(np.zeros((0, picture.H, picture.W), 'u1'))


def where(shape, t, z):
    """Time where the drawing is best seen, or None."""
    s = likeness(shape, z)
    return float(t[np.argmax(s)]) if len(s) and s.max() >= SEEN else None


def coloured(files, at, least=3):
    """The drawing in the colour plane that shows it best, learnt where the grey pictures have found it, or None.

    A dark red title on a dark scene has no outline in grey."""
    best = None
    for plane in 'vu':
        z = np.stack([outlines(picture.grab(f, t, .5, plane=plane)[1][::STEP]).mean(0) for f, t in zip(files, at)])
        shape = drawing(z, AGREE)
        if len(z) >= least and np.count_nonzero(shape) >= AREA and (best is None or np.count_nonzero(shape) > np.count_nonzero(best[0])):
            best = shape, plane
    return best


def first_cards(files, starts, workers):
    """Start of the credits of each episode, moved after what it shows before the card that opens them in most of the season.

    That is its own: a dedication. The dark between the two is left to the credits. The start only moves forward, so
    nothing more is skipped. Where the first card changes with the episode, nothing moves."""
    def one(v):
        path, start = v
        if start is None:
            return None
        t, frames = picture.grab(path, start, FIRST_CARDS)
        t, frames = t[::STEP], frames[::STEP]
        kinds = picture.kind(frames)
        card = np.r_[False, kinds == picture.CARD, False]
        a, b = (np.flatnonzero(np.diff(card)).reshape(-1, 2).tolist() or [(0, 0)])[0]
        z = outlines(frames)
        return t, z, drawing(z[a:b], AGREE) if b - a > 1 else None, kinds

    with ThreadPoolExecutor(workers) as pool:
        seen = list(pool.map(one, zip(files, starts)))
    read = [k for k, v in enumerate(seen) if v]
    best = {}
    for k in read:
        shape = seen[k][2]
        if shape is not None and np.count_nonzero(shape) >= SMALL:
            on = {j: in_place(shape, seen[j][1]) >= HIT for j in read}
            at = {j: int(np.argmax(v)) for j, v in on.items() if v.any()}
            best = max(best, at, key=len)
    if len(best) < 3 or 2 * len(best) <= len(read):
        return starts
    out = list(starts)
    for k, a in best.items():
        t, *_, kinds = seen[k]
        while a and kinds[a - 1] != picture.BLACK:           # the card itself, coming out of the dark
            a -= 1
        while a and kinds[a - 1] == picture.BLACK:
            a -= 1
        if a and t[a] - starts[k] > LATE:
            out[k] = float(t[a])
    return out


def scan(path, shapes, start, stop):
    """First time a drawing is seen between two instants and its plane, or None. All planes are read in one decoding.

    shapes: the drawing in each plane, 'gray' and maybe a colour."""
    for t, frames in picture.follow(path, start, stop - start, list(shapes), STEP):
        for x, (plane, shape) in zip(frames, shapes.items()):
            if likeness(shape, outlines(x[None]))[0] >= SEEN:
                return t, plane
    return None


def edges(path, shape, at, plane='gray'):
    """First picture with the drawing and first one without it, or None if it is not localized inside the window."""
    t, frames = picture.grab(path, max(0, at - AROUND), at + AROUND - max(0, at - AROUND), plane=plane)
    if not len(t):
        return None
    s = likeness(shape, outlines(frames))
    k = np.argmax(np.where(np.abs(t - at) < 1, s, -1))
    on = s >= s[k] / 4                                       # it may roll in and out, or fade
    a = b = k
    while a and on[max(0, a - 5):a].any():                   # a cut or a flash may hide it for a few pictures
        a -= 1
    while b < len(t) and on[b:b + 5].any():
        b += 1
    while a < k and not on[a]:
        a += 1
    if on.mean() > .5 or (a == 0 and t[0] > .5) or b >= len(t):
        return None                                          # persistent frame element, not a short title
    return float(t[a]), float(t[min(b, len(t) - 1)])
