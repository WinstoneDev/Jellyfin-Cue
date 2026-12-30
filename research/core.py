"""Reference implementation of the rules derived in paper/cue.tex.

Each function is named after the statement it implements. NumPy only.
"""
import math
import numpy as np

RATE = 8000          # Hz, mono
HOP = 800            # 100 ms
WINDOW = 4096        # 512 ms
BITS = 32
LAG = 4              # frames between the two terms of the time difference


# binary fingerprint ------------------------------------------------

def fingerprint(x, window=WINDOW, hop=HOP, lag=LAG):
    """Signed margins, shape (frames, 32). Their signs are the fingerprint."""
    count = 1 + (len(x) - window) // hop
    edges = np.geomspace(300, 3400, BITS + 2)
    bins = np.round(edges * window / RATE).astype(int)
    taper = np.hanning(window)
    energy = np.empty((count, BITS + 1))
    for start in range(0, count, 512):
        index = np.arange(start, min(count, start + 512))
        frames = x[index[:, None] * hop + np.arange(window)] * taper
        power = np.abs(np.fft.rfft(frames, axis=1)) ** 2
        total = np.cumsum(np.pad(power, ((0, 0), (1, 0))), axis=1)
        energy[index] = np.log(total[:, bins[1:]] - total[:, bins[:-1]] + 1e-6)
    slope = energy[:, :-1] - energy[:, 1:]
    margin = np.zeros_like(slope)
    margin[lag:] = slope[lag:] - slope[:-lag]
    return margin


def flip_probability(rho):
    """Flip law."""
    return np.arccos(np.clip(rho, -1, 1)) / math.pi


def copula_correlation(x, y):
    """Latent Gaussian correlation from ranks; unaffected by heavy tails."""
    rank = lambda v: np.argsort(np.argsort(v))
    return 2 * math.sin(math.pi / 6 * np.corrcoef(rank(x), rank(y))[0, 1])


def effective_ratio(correlation):
    """Effective bits: N_eff / N from the correlation matrix of the margins."""
    kappa = 2 / math.pi * np.arcsin(np.clip(correlation, -1, 1))
    return len(kappa) / (kappa ** 2).sum()


# detectability -----------------------------------------------------

def divergence(a, b):
    """Bernoulli relative entropy in nats."""
    return a * math.log(a / b) + (1 - a) * math.log((1 - a) / (1 - b))


def sufficient_bits(p, hypotheses, alpha, beta):
    """Sufficient length at the best threshold, where the two conditions meet."""
    low, high = p, .5
    for _ in range(60):
        t = (low + high) / 2
        false, missed = math.log(hypotheses / alpha) / divergence(t, .5), math.log(1 / beta) / divergence(t, p)
        low, high = (low, t) if false > missed else (t, high)
    return max(false, missed)


def necessary_bits(p, hypotheses, error):
    """Necessary length."""
    return math.log1p(4 * hypotheses * (1 - error) ** 2) / math.log1p((1 - 2 * p) ** 2)


# inverted index ----------------------------------------------------

def silent(margin):
    """Frames without signal: digital silence, and the first frames of a file."""
    return ~margin.any(1)


def pack(margin):
    """What is stored per frame: 32 signs, and the two weakest bits of each word (6 bytes).

    The two positions of a word always differ, so weak == 0 is free to mark a silent frame.
    """
    signs = ((margin > 0) * (1 << np.arange(BITS))).sum(1).astype(np.uint32)
    weak = np.zeros(len(margin), np.uint16)
    for table in range(BITS // 16):
        order = np.argpartition(np.abs(margin[:, table * 16:table * 16 + 16]), 2, axis=1)[:, :2]
        weak |= ((order[:, 0] | order[:, 1] << 4) << 8 * table).astype(np.uint16)
    weak[silent(margin)] = 0
    return signs, weak


def stored_words(signs, weak):
    """Same output as words(margin, 2), from the stored form."""
    frames = np.flatnonzero(weak)
    signs, weak = signs[frames], weak[frames]
    for table in range(BITS // 16):
        word = (signs >> 16 * table & 0xffff).astype(int)
        yield table, frames, word
        for j in range(2):
            yield table, frames, word ^ 1 << (weak >> 8 * table + 4 * j & 15).astype(int)


def words(margin, probes=0):
    """Yield (table, frame, 16-bit word). Probes flip the weakest bits (best probes).

    Silent frames have no word: they would all collide with each other.
    """
    weights = 1 << np.arange(16)
    frames = np.flatnonzero(~silent(margin))
    margin = margin[frames]
    for table in range(BITS // 16):
        part = margin[:, table * 16:table * 16 + 16]
        word = ((part > 0) * weights).sum(1)
        yield table, frames, word
        if probes:
            weak = np.argpartition(np.abs(part), probes, axis=1)[:, :probes]
            for j in range(probes):
                yield table, frames, word ^ weights[weak[:, j]]


class Index:
    """One posting table for a whole season."""

    def __init__(self, episodes, cap=64):
        self.length = [len(m) for m in episodes]
        self.offset = np.r_[0, np.cumsum(self.length)]
        self.cap = cap
        self.tables = []
        exact = [list(words(m)) for m in episodes]
        for table in range(BITS // 16):
            word = np.concatenate([e[table][2] for e in exact])
            frame = np.concatenate([e[table][1] + o for e, o in zip(exact, self.offset)])
            order = np.argsort(word, kind='stable')
            self.tables.append((frame[order], np.searchsorted(word[order], np.arange(65537))))

    def pairs(self, margin, probes=2):
        """Colliding (query frame, global reference frame). Work is capped per word."""
        left, right = [], []
        for table, frame, word in words(margin, probes):
            order, start = self.tables[table]
            count = start[word + 1] - start[word]
            count = np.where(count > self.cap * len(self.length), 0, count)
            total = int(count.sum())
            inside = np.arange(total) - np.repeat(np.cumsum(count) - count, count)
            left.append(np.repeat(frame, count))
            right.append(order[inside + np.repeat(start[word], count)])
        return np.concatenate(left), np.concatenate(right)


# segmentation of one diagonal --------------------------------------

def log_ratio(x, y, p):
    """Per-frame Bernoulli log likelihood ratio, same length inputs of margins.

    A silent frame agrees with anything on half of its bits: it is no evidence of a copy.
    """
    same = ((x > 0) == (y > 0)).sum(1)
    same[silent(x) | silent(y)] = x.shape[1] // 2
    return same * math.log(2 * (1 - p)) + (x.shape[1] - same) * math.log(2 * p)


def temper(null, block=50):
    """Tempering: scale making the null exponential moment at most one."""
    n = len(null) // block * block
    sums = null[:n].reshape(-1, block).sum(1)
    return min(1., -2 * sums.mean() / sums.var())


def segment_penalty(frames, alpha=.01, phases=1):
    """False segments: at most alpha per season, each pair compared once per phase."""
    return math.log(phases * frames ** 2 / (2 * alpha))


def segments(score, penalty):
    """Exact maximizer of sum(score[u]) - penalty * number of runs (segments)."""
    total = np.r_[0, np.cumsum(score)]
    if (total - np.minimum.accumulate(total)).max() < penalty - 1e-6:      # no run can pay the penalty
        return []
    off, on = 0., -math.inf
    came = np.zeros((len(score), 2), bool)
    for t, s in enumerate(score.tolist()):
        stay_off = off >= on
        stay_on = on >= off - penalty
        came[t] = stay_off, stay_on
        off, on = max(off, on), max(on, off - penalty) + s
    state = on > off
    mask = np.zeros(len(score), bool)
    for t in range(len(score) - 1, -1, -1):
        mask[t] = state
        state = came[t, 1] if state else not came[t, 0]
    edge = np.flatnonzero(np.diff(np.r_[False, mask, False])).reshape(-1, 2)
    return [(int(a), int(b), float(score[a:b].sum())) for a, b in edge]


def bhattacharyya(p):
    """Overlap of one agreement bit under Bernoulli(p) and Bernoulli(1/2)."""
    return math.sqrt(p / 2) + math.sqrt((1 - p) / 2)


# season geometry ---------------------------------------------------

def synchronize(n, edges, lags):
    """Least-squares onsets, centred, for lags[k] = onset[j] - onset[i]."""
    incidence = np.zeros((len(edges), n))
    for k, (i, j) in enumerate(edges):
        incidence[k, i], incidence[k, j] = -1, 1
    return np.linalg.lstsq(incidence, np.asarray(lags, float), rcond=None)[0]


def resistance(n, edges):
    """Mean effective resistance over all pairs."""
    laplacian = np.zeros((n, n))
    for i, j in edges:
        laplacian[i, i] += 1
        laplacian[j, j] += 1
        laplacian[i, j] -= 1
        laplacian[j, i] -= 1
    return 2 * np.trace(np.linalg.pinv(laplacian)) / (n - 1)


def consistent(edges, lags, tolerance=2):
    """Keep the pairs that lie on at least one closing cycle of length three or four.

    lags[k] = onset[j] - onset[i] for edges[k] = (i, j). Returns a boolean list.
    """
    step = {}
    for (i, j), d in zip(edges, lags):
        step[i, j], step[j, i] = d, -d
    near = {}
    for i, j in step:
        near.setdefault(i, set()).add(j)
    def closes(i, j):
        if any(abs(step[i, j] + step[j, k] + step[k, i]) <= tolerance for k in near[i] & near[j]):
            return True
        return any(abs(step[i, j] + step[j, k] + step[k, m] + step[m, i]) <= tolerance
                   for k in near[j] - {i} for m in near[k] & near[i] - {j})
    return [closes(i, j) for i, j in edges]


def align(n, edges, lags, tolerance=2):
    """Onsets from the pairs that agree with each other.

    Pairs without a closing cycle are dropped. Then the pair with the largest residual is
    dropped until all residuals are within the tolerance. Returns the onsets, the kept
    pairs, and one component number per episode; onsets compare within a component only.
    """
    kept = [k for k, ok in enumerate(consistent(edges, lags, tolerance)) if ok]
    onset = np.zeros(n)
    while kept:
        onset = synchronize(n, [edges[k] for k in kept], [lags[k] for k in kept])
        residual = [abs(onset[edges[k][1]] - onset[edges[k][0]] - lags[k]) for k in kept]
        worst = int(np.argmax(residual))
        if residual[worst] <= tolerance:
            break
        del kept[worst]
    component = list(range(n))
    for k in kept:
        i, j = (component[v] for v in edges[k])
        component = [i if c == j else c for c in component]
    return onset, kept, component


def run_roles(runs, episode, length, count, long=100):
    """What each run of one episode says: 'block', 'recap', 'source' or 'neutral'.

    runs: (start, end, reference episode), all query phases together. A block is covered by
    long runs with at least two other episodes: openings, credits, reused score. A long run
    with one other episode can be a new opening or a long clip, and a short run found in
    half of the other episodes can be a jingle or a famous clip: both are neutral. Other
    short runs are recap evidence if the reference is earlier, and weak evidence for story
    if all references are later.
    """
    seen, wide = np.zeros((count, length), bool), np.zeros((count, length), bool)
    for a, b, ref in runs:
        seen[ref, a:b] = True
        if b - a >= long:
            wide[ref, a:b] = True
    block = wide.sum(0) >= 2
    common = seen.sum(0) >= max(2, (count - 1) / 2)
    past = seen[:episode].any(0)
    return ['block' if block[a:b].mean() > .5 else
            'neutral' if b - a >= long or common[a:b].mean() > .5 else
            'recap' if ref < episode else
            'neutral' if past[a:b].mean() > .5 else 'source' for a, b, ref in runs]


# joint labelling ---------------------------------------------------

def check_grammar(grammar):
    pairs = grammar.items() if isinstance(grammar, dict) else enumerate(grammar)
    if any(y in before for y, before in pairs):
        raise ValueError('a role may not follow itself')


def decode(evidence, cuts, grammar, duration, first, last):
    """Exact semi-Markov maximum over the candidate cuts (labelling).

    evidence: (seconds, labels). cuts: increasing seconds including both ends.
    grammar[y]: labels allowed just before y, never y itself, or one labelling
    would be counted several times. duration(y, d): log prior.
    """
    check_grammar(grammar)
    labels = evidence.shape[1]
    total = np.vstack([np.zeros(labels), np.cumsum(evidence, 0)])
    best = np.full((len(cuts), labels), -np.inf)
    back = {}
    enter = [[(0., -1) if y in first else (-np.inf, -1) for y in range(labels)]]   # best entry into y at each cut
    for j in range(1, len(cuts)):
        for y in range(labels):
            for i in range(j):
                prior, source = enter[i][y]
                value = (prior + total[cuts[j], y] - total[cuts[i], y]
                         + duration(y, cuts[j] - cuts[i]))
                if value > best[j, y]:
                    best[j, y] = value
                    back[j, y] = i, source
        enter.append([max(((best[j, z], z) for z in grammar[y]), default=(-np.inf, -1)) for y in range(labels)])
    y = max(last, key=lambda z: best[-1, z])
    score, j, out = best[-1, y], len(cuts) - 1, []
    if not np.isfinite(score):
        raise ValueError('no admissible labelling')
    while j:
        i, source = back[j, y]
        out.append((y, cuts[i], cuts[j]))
        j, y = i, source
    return float(score), out[::-1]


def marginals(evidence, cuts, grammar, duration, first, last):
    """Posterior probability of every label at every second, same model as decode."""
    check_grammar(grammar)
    labels, n = evidence.shape[1], len(cuts)
    total = np.vstack([np.zeros(labels), np.cumsum(evidence, 0)])
    weight = lambda i, j, y: total[cuts[j], y] - total[cuts[i], y] + duration(y, cuts[j] - cuts[i])
    after = [[z for z in range(labels) if y in grammar[z]] for y in range(labels)]
    add = lambda values: np.logaddexp.reduce(values) if len(values) else -np.inf
    ahead, behind = np.full((n, labels), -np.inf), np.full((n, labels), -np.inf)
    enter, leave = np.full((n, labels), -np.inf), np.full((n, labels), -np.inf)
    enter[0, list(first)] = leave[-1, list(last)] = 0
    for j in range(1, n):                    # ahead[j, y]: a segment y ends at cut j
        ahead[j] = [add([enter[i, y] + weight(i, j, y) for i in range(j)]) for y in range(labels)]
        enter[j] = [add([ahead[j, z] for z in grammar[y]]) for y in range(labels)]
    for i in range(n - 2, -1, -1):           # behind[i, y]: a segment y starts at cut i
        behind[i] = [add([weight(i, j, y) + leave[j, y] for j in range(i + 1, n)]) for y in range(labels)]
        if i:
            leave[i] = [add([behind[i, z] for z in after[y]]) for y in range(labels)]
    whole = add(ahead[-1][list(last)])
    step = np.zeros((cuts[-1] + 1, labels))  # differences: +p where a segment starts, -p where it ends
    for i in range(n - 1):
        for j in range(i + 1, n):
            for y in range(labels):
                share = math.exp(enter[i, y] + weight(i, j, y) + leave[j, y] - whole)
                step[cuts[i], y] += share
                step[cuts[j], y] -= share
    return np.cumsum(step, 0)[:-1]


# action ------------------------------------------------------------

def action(presence, story, residue):
    """Best interval to skip, as (start, end) indices, or None.

    presence[t] is the posterior probability that second t is skippable.
    """
    gain = (story + residue) * np.asarray(presence) - story
    total = np.r_[0., np.cumsum(gain)]
    low = np.minimum.accumulate(total)
    end = int(np.argmax(total - low))
    if total[end] - low[end] <= 1e-12:
        return None
    return int(np.argmin(total[:end + 1])), end


def conformal_trim(overruns, alpha):
    """Series-level trim. One worst overrun per calibration series."""
    rank = math.ceil((len(overruns) + 1) * (1 - alpha) - 1e-9)
    return math.inf if rank > len(overruns) else float(np.sort(overruns)[rank - 1])


# decoding windows -------------------------------------------------

def merge_windows(windows, overhead, unit):
    """Window merging, optimal. overhead seconds per window, unit per content second."""
    out = []
    for a, b in sorted(windows):
        if out and a - out[-1][1] <= overhead / unit:
            out[-1][1] = max(b, out[-1][1])
        else:
            out.append([a, b])
    return [tuple(w) for w in out]
