"""Recap, opening and credits of each episode of a season, reading as little as possible of each file.

Sound: the first fifteen and the last twelve minutes. Picture: key pictures of the last twelve minutes. Subtitles: all
of them, through the index of the file when it has one.
Run: python engine.py <season folder> [files at a time] [hardware decoder]
"""
import json
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import real                                                  # first: it sets the thread count
import core
import lines
import numpy as np
import overlay
import picture

HEAD, TAIL = 900, 720                                        # seconds of sound
ETA = .466                                                   # tempering measured by real.py
CLIP = 1.                                                    # shortest run of sound that counts as a clip
CLOSED = 1.                                                  # shortest dark that closes a recap before its last old line
CARDS = 20                                                   # seconds where the card that announces a recap is searched
STEADY = 3                                                   # seconds between the recaps of a season that end alike
FAR = 30                                                     # seconds from the last old line to the dark, if the season ends its recaps so
SOON = 45                                                    # latest first old line of a recap that opens its episode
SURE = 10                                                    # margin of known lines that needs no other witness: 1 % of story passes it
QUIET = .001                                                 # level of a silent tenth of a second: -60 dB


def decode(path, *where):
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', *where, '-i', str(path), '-map', '0:a:0', '-vn', '-sn', '-ac', '1',
                          '-ar', str(core.RATE), '-f', 's16le', '-'], capture_output=True, check=True).stdout
    return np.frombuffer(raw, '<i2') / 32768


def sound(path):
    """Prints of both ends, one after the other, seconds left out between them, length of the file, silence of the start."""
    length = float(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(path)],
                                  capture_output=True, check=True).stdout)
    whole = length <= HEAD + TAIL + 60
    x = decode(path) if whole else decode(path, '-t', str(HEAD))
    tenths = x[:HEAD * core.RATE // core.HOP * core.HOP]
    tenths = tenths[:len(tenths) // core.HOP * core.HOP].reshape(-1, core.HOP)
    hush = np.sqrt((tenths ** 2).mean(1)) < QUIET
    m, half = core.fingerprint(x), core.fingerprint(x[core.HOP // 2:core.HOP // 2 + 600 * core.RATE])
    if whole:
        return m, half, len(m), 0., length, hush
    skip = length - TAIL
    return np.r_[m, core.fingerprint(decode(path, '-ss', f'{skip:.3f}'))], half, len(m), skip - len(m) / 10, length, hush


def text(path):
    """Subtitle lines, or None if the file has no usable track."""
    try:
        return lines.through_index(path) or None
    except (ValueError, KeyError, IndexError):
        with tempfile.TemporaryDirectory() as folder:
            out = lines.extract(path, folder)
            return lines.read(out) if out else None


def find_recap(row, spoken, clips, opening, length):
    """Recap before or after the opening, never across it."""
    free = [(0., lines.HEAD)]
    if opening and opening[0] < lines.HEAD:
        free = [(0., opening[0]), (opening[1], lines.HEAD)]
    found = [lines.recap(row, a, b, clips, spoken) for a, b in free if b - a > 5]
    best = max((f for f in found if f), key=lambda f: f[2], default=None)
    return best and (best[0], min(best[1], opening[0]) if opening and best[0] < opening[0] else best[1], *best[2:])


def after_silence(opening, hush):
    """Two silences always look alike: an opening starts with its first sound."""
    if opening is None:
        return None
    k = first = round(opening[0] * 10)
    while k < len(hush) and hush[k]:
        k += 1
    return (k / 10, opening[1]) if first < k < opening[1] * 10 - 100 else opening


def pauses(said, start, stop):
    """Intervals of at least a second in which nobody speaks, with half a second more on each side."""
    ends = np.maximum.accumulate([start] + [b for a, b in said if start <= a < stop])
    starts = [a for a, _ in said if start <= a < stop] + [stop]
    return [(max(start, a - .5), min(stop, b + .5)) for a, b in zip(ends, starts) if b - a >= 1]


def landing(dark, said=()):
    """Middle of the dark, before anybody speaks: a player that lands a little early or late still lands in the dark."""
    stop = min([a for a, _ in said if dark[0] < a < dark[1]], default=dark[1])
    return (dark[0] + stop) / 2


def finish(path, found, opening, said=(), enough=lambda t: False, scenes=(), reach=picture.AFTER):
    """Recap closed in the dark that follows its last line, and the cards shown between there and the opening.

    Clips follow each other without a long dark, so the first one closes the recap, even if old lines come back later:
    the story may replay a scene. enough(t): whether the lines before t are a recap by themselves.
    scenes: those played again. The first one closes the recap only if no dark does: before a dark, it is a long clip.
    Without dark there, and when the last lines are weak evidence, it is searched back to the last strong one."""
    if not found:
        return found, None
    again = next((v for v in scenes if found[0] < v[0] < found[1] and enough(v[0])), None)
    for a, b in pauses(said, found[0], found[1] - picture.BEFORE):
        if enough(a):
            t, frames = picture.grab(path, a, b - a)
            dark = picture.longest_dark(t, picture.kind(frames))
            if dark and dark[1] - dark[0] >= CLOSED:
                return (found[0], landing(dark, said), found[2]), None
    stop = found[1] + reach
    if opening and found[0] < opening[0]:
        stop = min(stop, opening[0] + 1)
    start = max(found[0], found[1] - picture.BEFORE)
    t, frames = picture.grab(path, start, stop - start)
    kinds = picture.kind(frames)
    dark = picture.longest_dark(t, kinds)
    back = max(found[0], found[3] - picture.BEFORE)
    if not dark and back < start:
        t, more = picture.grab(path, back, start - back)
        dark = picture.longest_dark(t, picture.kind(more))
    end = landing(dark, said) if dark else again[0] if again else found[1]
    return (found[0], end, found[2]), frames[kinds == picture.CARD]


def witnesses(found, margin, spoken, clips):
    """What proves a recap: enough known lines, or an announcement read or seen.

    Sound of an earlier episode inside it confirms, but proves nothing alone: a scene played again has it too, and so has music."""
    if not found:
        return []
    a, b = found[:2]
    proof = [name for name, here in (('lines', margin >= SURE), ('announced', any(a - lines.LEAD <= t < b for t in spoken)),
                                    ('sound', any(x < b and y > a for x, y in clips))) if here]
    return [] if proof == ['sound'] else proof


def open_ended(found, closed, scenes):
    """Recaps that no dark closed, in a season where a dark closes three others out of four: it may come later.

    A recap that runs into a scene played again has no dark, and is left alone."""
    recaps = [k for k, e in enumerate(found) if e]
    left = [k for k in recaps if closed[k][1] == found[k][1]]
    left = [k for k in left if not any(found[k][0] < a < found[k][1] for a, _ in scenes[k])]
    return left if len(recaps) >= 4 and 4 * len(left) <= len(recaps) else []


def expected(found, closed, scenes, openings, said):
    """When the recaps of a season end at a steady distance from the opening, where to look for the dark of the others.

    Gives (episode, time). said: new lines, long enough to compare. None may come between the last old line and
    there: a scene of the story has some."""
    dark = lambda k: closed[k][1] != found[k][1] and all(closed[k][1] != a for a, _ in scenes[k])
    both = [k for k, e in enumerate(found) if e and openings[k] and e[1] < openings[k][0]]
    gaps = [openings[k][0] - closed[k][1] for k in both if dark(k)]
    if len(gaps) < 3 or 2 * len(gaps) <= len(both):
        return []
    gap = float(np.median(gaps))
    if 2 * sum(abs(g - gap) <= STEADY for g in gaps) <= len(both):
        return []
    at = [(k, openings[k][0] - gap) for k in both if not dark(k)]
    return [(k, t) for k, t in at if t > found[k][1] and not any(found[k][1] + .5 < a < t - STEADY for a, _ in said[k])]


def announced(files, out, again, workers):
    """Recaps opened by the same card in most episodes that have one: "Previously on", drawn on black or on a scene.

    again(k, t): recap of episode k when it is known that one is announced at t."""
    with ThreadPoolExecutor(workers) as pool:
        starts = list(pool.map(lambda f: overlay.first_seconds(f, CARDS), files))
    found = overlay.common([(t, z) for t, z, _ in starts])
    if not found:
        return
    at = [found[1][k] or overlay.where(found[0], *starts[k][:2]) for k in range(len(files))]
    known = [k for k, t in enumerate(at) if t is not None]
    colour = overlay.coloured([files[k] for k in known], [at[k] for k in known]) if 3 <= len(known) < len(at) else None
    if colour:
        with ThreadPoolExecutor(workers) as pool:
            at = list(pool.map(lambda k: at[k] if at[k] is not None else overlay.where(
                colour[0], *overlay.first_seconds(files[k], CARDS, colour[1])[:2]), range(len(files))))
    with_recap = [e['recap'] is not None for e, t in zip(out, at) if t is not None]
    if sum(with_recap) < 2 * len(with_recap) / 3:              # the logo of a studio
        return
    for k, e in enumerate(out):
        if at[k] is not None:                                 # the card may come before the first known line
            e['recap'] = again(k, at[k]) or e['recap']
        if e['recap'] and at[k] is not None and e['recap'][0] < CARDS:
            card = min(e['recap'][0], at[k])
            e['recap'] = (min(e['recap'][0], max([a for a in starts[k][2] if a <= card], default=starts[k][2][0])), *e['recap'][1:])


def overlaid(files, out, workers):
    """Title laid over a different scene in each episode: learnt from a few pictures, then searched in all of them."""
    after = [e['recap'][1] if e['recap'] else 0. for e in out]  # a recap shows again the scenes of other episodes
    with ThreadPoolExecutor(workers) as pool:
        few = list(pool.map(lambda v: overlay.few(v[0], v[1], HEAD), zip(files, after)))
        found = overlay.common(few)
        if not found:                                        # the cheap pictures may all have missed it
            some = sorted({round(k) for k in np.linspace(0, len(files) - 1, min(len(files), overlay.LEARN))})
            found = overlay.common(list(pool.map(lambda k: overlay.regular(files[k], after[k], HEAD), some)))
            if not found:
                return
            found = found[0], [dict(zip(some, found[1])).get(k) for k in range(len(files))]
        shape, at = found

        known = [k for k, t in enumerate(at) if t is not None]
        lost = [k for k, e in enumerate(out) if at[k] is None and not e['opening']]
        colour = overlay.coloured([files[k] for k in known], [at[k] for k in known]) if lost else None
        shapes = dict([('gray', shape)] + ([colour[::-1]] if colour else []))

        def one(k):
            if out[k]['opening']:
                return None
            seen = (at[k], 'gray') if at[k] is not None else overlay.scan(files[k], shapes, after[k], HEAD)
            return seen and overlay.edges(files[k], shapes[seen[1]], *seen)

        for e, span in zip(out, pool.map(one, range(len(files)))):
            if span:
                e['opening'], e['title'] = span, True


def season_before(folder):
    """Folder of the season before, beside this one or inside the same series, or None."""
    mark = re.compile(r'(?:\bS|\bseason[ ._]*|\bsaison[ ._]*)0*(\d+)(?!\d)', re.I)
    title = lambda name: re.sub(r'\W+|\b(19|20)\d\d\b', ' ', name[:mark.search(name).start()]).strip().lower()
    here = mark.search(folder.name)
    if not here:
        return None
    same = [d for d in sorted(folder.parent.iterdir()) if d.is_dir() and (m := mark.search(d.name)) and int(m[1]) == int(here[1]) - 1
            and title(d.name) == title(folder.name)]
    return same[0] if same else None


def analyse(files, workers=4, clock=None, past=()):
    """past: files of the season before; only their subtitles are read.

    clock, if given, receives the seconds spent by each kind of work, waiting included, added over the files."""
    spent = dict.fromkeys(('sound', 'subtitles', 'picture'), 0.)

    def one(path):
        t = [time.perf_counter()]
        heard = sound(path)
        t.append(time.perf_counter())
        cards = picture.credits(path)[0]                     # right after the sound of the same minutes
        t.append(time.perf_counter())
        said = text(path)
        t.append(time.perf_counter())
        for name, a, b in zip(('sound', 'picture', 'subtitles'), t, t[1:]):
            spent[name] += b - a
        try:
            chaps = real.named_chapters(real.chapters(path))
        except Exception:
            chaps = {}
        return heard, cards, said, chaps

    with ThreadPoolExecutor(workers) as pool:
        episodes = list(pool.map(one, files))
        t = time.perf_counter()
        old = [said or [] for said in pool.map(text, past)]
        spent['subtitles'] += time.perf_counter() - t
    start = time.perf_counter()
    again = picture.repeated(files, [cards for _, cards, _, _ in episodes], workers)
    spent['picture'] += time.perf_counter() - start
    start = time.perf_counter()
    roles, _ = real.season([(m, half, []) for (m, half, *_), _, _, _ in episodes], ETA)
    rows = lines.said_before([said or [] for _, _, said, _ in episodes], old)
    shifted = []
    raw_cues = []
    for (_, _, joint, shift, length, _), cards, role, ground in zip(
            [e[0] for e in episodes], [e[1] for e in episodes], roles, again):
        move = lambda t: t + shift * (t > joint / 10)
        role = {k: [(move(a), move(b)) for a, b in v] for k, v in role.items()}
        shifted.append(role)
        raw_cues.append(real.cues(role, cards, length, ground))
    kept_openings = real.keep_openings([c['opening'] for c in raw_cues])
    out, spoken, asked, played = [], [], [], []
    for path, ((_, _, joint, shift, length, hush), cards, said, chaps), role, cue, opening, row in zip(
            files, episodes, shifted, raw_cues, kept_openings, rows):
        cue['opening'] = after_silence(opening, hush)
        marks = [x.start for x in said or [] if x.marker]
        if 'recap' in chaps:
            marks.append(chaps['recap'][0])
        asked.append((row, marks, [c for c in role['recap'] if c[1] - c[0] >= CLIP],
                      cue['opening'], length))
        found = find_recap(*asked[-1])
        k, away = len(out), lambda t: not any(a <= t < b for a, b in played_late)
        played.append(lines.scenes(said or [], row, old + [x or [] for _, _, x, _ in episodes[:k]]))
        played_late = [v for v in played[-1] if v[0] >= CARDS]
        if found and played_late:                            # a scene played again is no proof of a recap, unless it opens the episode
            r, s, c, *rest = asked[-1]
            if not find_recap([v for v in r if away(v[0].start)], s, [v for v in c if away(v[0])], *rest):
                found = None
        out.append(dict(file=path.name, length=length, subtitles=None if said is None else len(said), recap=found, **cue))
        spoken.append([x.start for x in said or []])
    if clock is not None:
        clock.update(spent, matching=time.perf_counter() - start)
    start = time.perf_counter()
    few = 2 * sum(e['opening'] is not None for e in out) < len(out)
    for e, end in zip(out, picture.opening_ends(files, [e['opening'] for e in out], workers)):
        e['opening'] = e['opening'] and (e['opening'][0], end)
    if few:
        def again(k, t):
            asked[k][1].append(t)                            # it counts too when the end is searched
            return find_recap(*asked[k])
        announced(files, out, again, workers)

    def close(k, reach=picture.AFTER):
        return finish(files[k], out[k]['recap'], out[k]['opening'], [(x.start, x.end) for x in episodes[k][2] or []],
                      lambda t: lines.recap(asked[k][0], 0., t, asked[k][2], asked[k][1]) is not None, played[k], reach)

    with ThreadPoolExecutor(workers) as pool:
        ends = list(pool.map(lambda k: close(k), range(len(files))))
        left = open_ended([e['recap'] for e in out], [found for found, _ in ends], played)
        for k, end in zip(left, pool.map(lambda k: close(k, FAR), left)):
            ends[k] = end
        new = [[(x.start, x.end) for x, known in row if not known] for row, *_ in asked]
        closed = [found for found, _ in ends]
        for k, at in expected([e['recap'] for e in out], closed, played, [e['opening'] for e in out], new):
            t, frames = picture.grab(files[k], at - 2 * STEADY, 4 * STEADY)
            dark = picture.longest_dark(t, picture.kind(frames))
            if dark:
                first, _, count = out[k]['recap'][:3]
                ends[k] = (first, landing(dark, [(x.start, x.end) for x in episodes[k][2] or []]), count), ends[k][1]
        for k, (e, (found, _)) in enumerate(zip(out, ends)):
            e['recap'], e['margin'] = found, round(lines.margin(lines.one_by_scene(asked[k][0], played[k])), 1)
            e['witness'] = witnesses(found, e['margin'], asked[k][1], asked[k][2])
            if not e['witness']:                             # a doubt is not shown to the viewer
                e['recap'] = None
        shown = [c for _, c in ends if c is not None and len(c)]
        alone = [k for k, e in enumerate(out) if not e['opening'] and not e['recap']] if len(shown) > 1 else []
        for k, found in zip(alone, pool.map(lambda k: picture.titles(files[k], shown, spoken[k]), alone)):
            out[k]['opening'] = found
    begin = overlay.first_cards(files, [e['credits'] and e['credits'][0] for e in out], workers)
    for e, t in zip(out, begin):
        if e['credits']:
            e['credits'] = (t, *e['credits'][1:])
    if few:
        overlaid(files, out, workers)
    for e, (*_, chaps) in zip(out, episodes):
        if not e['opening'] and 'opening' in chaps:
            e['opening'], e['chapter'] = chaps['opening'], True
    if clock is not None:
        clock['edges'] = time.perf_counter() - start
    return out


if __name__ == '__main__':
    folder = Path(sys.argv[1])
    picture.DECODER = sys.argv[3] if len(sys.argv) > 3 else None
    files = sorted(f for f in folder.rglob('*') if f.suffix in real.VIDEO)
    before = season_before(folder.resolve())
    past = sorted(f for f in before.rglob('*') if f.suffix in real.VIDEO) if before else []
    clock, begin = {}, time.perf_counter()
    with tempfile.TemporaryDirectory() as scratch:           # nothing kept: this is also the measure of the speed
        picture.CACHE = Path(scratch)
        found = analyse(files, int(sys.argv[2]) if len(sys.argv) > 2 else 4, clock, past)
    total = time.perf_counter() - begin
    show = lambda v: '-' if v is None else f'{int(v[0] // 60):02d}:{v[0] % 60:04.1f}-{int(v[1] // 60):02d}:{v[1] % 60:04.1f}'
    for k, e in enumerate(found, 1):
        print(f"{k:2d} recap {show(e['recap']):16s} opening {show(e['opening']):16s} credits {show(e['credits']):16s} {e['source']} "
              f"{e['subtitles']} lines")
    print(f'{folder.name[:20]} {len(files)} episodes {sum(e["length"] for e in found) / 3600:.1f} h '
          f'{sum(f.stat().st_size for f in files) / 1e9:.1f} GB | {total:.0f} s, {total / len(files):.1f} s per episode | '
          + ', '.join(f'{k} {v:.0f}' for k, v in clock.items()), flush=True)
    print(json.dumps(found), file=sys.stderr)
