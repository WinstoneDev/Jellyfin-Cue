"""Recaps read in the subtitles: a recap replays lines that an earlier episode has already said.

The music under a recap is new, which hides many clips from the audio fingerprint. The words do not change. Text is
compared by words, subtitles stored as pictures by the shapes of their
letters, without reading them.
"""
import json
import math
import re
import struct
import subprocess
from collections import defaultdict, namedtuple
from pathlib import Path
import numpy as np
import matroska

Line = namedtuple('Line', 'start end key long marker')       # key: tuple of words, or of shapes in a picture
RECAP, STORY = .6, .02                                       # chance that a line was already said, in a recap and in story
LETTERS = 12                                                 # shapes in a row that stand for four words
ALPHA, HEAD = .01, 300                                       # false recaps allowed by episode; seconds searched
REPLAY = 13                                                  # shortest scene played again, in seconds
LEAD = 15                                                    # seconds between the announcement and a known line
GAIN, LOSS = math.log(RECAP / STORY), math.log((1 - RECAP) / (1 - STORY))
SPOKEN = math.log(.3 / .0003)                                # weight of an announcement: common in a recap, rare in story
EFFECT = re.compile(r'\\(pos|move|k[of]?\d|p\d|an7|clip)|Kara Effector')      # drawn signs and karaoke, not speech
MARKER = re.compile(
    r'\b(previously|last time|last week)\s+(on|in)\b|\bpreviously\b\W*$'
    r'|\b(pr[eé]c[eé]demment|dans l\'[eé]pisode pr[eé]c[eé]dent|r[eé]sum[eé] des [eé]pisodes pr[eé]c[eé]dents)\b'
    r'|\b(anteriormente|en cap[ií]tulos anteriores|en el episodio anterior)\b'
    r'|\b(bisher bei|was bisher geschah|zuvor bei)\b'
    r'|\b(riassunto delle puntate precedenti|negli episodi precedenti)\b'
    r'|\b(anteriormente em|no epis[oó]dio anterior)\b',
    re.I,
)


def is_card_text(text):
    """True for translated on-screen cards or timestamps written entirely in capitals."""
    plain = re.sub(r'<[^>]+>|\{[^}]*\}|\[[^\]]*\]|\([^)]*\)', ' ', text).strip()
    letters = [c for c in plain if c.isalpha()]
    return len(letters) >= 4 and all(c.isupper() for c in letters)


def words(text):
    """Words spoken, without tags, speakers, sounds or lyrics."""
    text = re.sub(r'<[^>]+>|\{[^}]*\}|\[[^\]]*\]|\([^)]*\)|^\W*[A-Z][A-Z .\d]+:', ' ', text, flags=re.M)
    if '♪' in text:
        return ()
    return tuple(re.findall(r"[^\W_]+", text.lower().replace("'", '').replace('’', '')))


def _mark_lines(items):
    """Build Line tuples, dropping ALL-CAPS lines only when they are a minority of the track."""
    raw_long = [len(w) >= 4 for *_, w, _, _ in items]
    caps_flags = [is_card_text(raw) for *_, raw in items]
    n_long = sum(raw_long)
    drop_caps = n_long > 0 and 2 * sum(c for c, lg in zip(caps_flags, raw_long) if lg) < n_long
    out = []
    for a, b, w, is_mark, raw in items:
        is_cap = is_card_text(raw) if drop_caps else False
        out.append(Line(a, b, w, len(w) >= 4 and not is_cap, is_mark))
    return sorted(out, key=lambda x: x.start)


def read_text(path):
    items, seconds = [], lambda h, m, s, ms: int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000
    stamp = r'(\d+):(\d+):(\d+)[,.](\d+)'
    for part in re.split(r'\n\s*\n', path.read_text('utf8', 'ignore').replace('\r', '')):
        m = re.search(stamp + ' --> ' + stamp + r'[^\n]*\n(.*)', part, re.S)
        if m and not EFFECT.search(m[9]):
            raw = m[9]
            items.append((seconds(*m.groups()[:4]), seconds(*m.groups()[4:8]), words(raw), bool(MARKER.search(raw)), raw))
    return _mark_lines(items)


def unpack_picture(code, width, height):
    """Run lengths of a PGS object to colour indexes."""
    out, i, n = bytearray(), 0, len(code)
    while i < n:
        c = code[i]
        if c:
            out.append(c)
            i += 1
        elif i + 1 < n and code[i + 1]:
            f = code[i + 1]
            long = f >> 6 & 1
            size = (f & 63) << 8 | code[i + 2] if long and i + 2 < n else f & 63
            i += 2 + long
            c = 0
            if f & 128 and i < n:
                c = code[i]
                i += 1
            out += bytes((c,)) * size
        else:                                                # end of a row
            out += bytes(-len(out) % width)
            i += 2
    out = out[:width * height]
    return np.frombuffer(bytes(out) + bytes(width * height - len(out)), np.uint8).reshape(height, width)


def intervals(used):
    edge = np.flatnonzero(np.diff(np.r_[False, used, False]))
    return zip(edge[::2], edge[1::2])


def glyphs(ink):
    """Shapes met from left to right and from top to bottom, one number for each. No shape is given a letter."""
    out = []
    for a, b in intervals(ink.any(1)):
        if b - a < 12:                                       # accents and dots apart from their row
            continue
        for c, d in intervals(ink[a:b].any(0)):
            shape = ink[a:b, c:d]
            shape = shape[shape.any(1)]
            out.append(hash((shape.shape, shape.tobytes())))
    return tuple(out)


def read_pictures(data, last=None):
    """Subtitles of a PGS stream, each one as the row of its shapes: line breaks and position do not count."""
    i, out, light, parts, code, size = 0, [], np.zeros(256, bool), [], b'', None
    while i + 13 <= len(data):
        at, kind, n = struct.unpack('>I', data[i + 2:i + 6])[0] / 90000, data[i + 10], struct.unpack('>H', data[i + 11:i + 13])[0]
        body = data[i + 13:i + 13 + n]
        i += 13 + n
        if last and at > last:
            break
        if kind == 0x14:                                     # palette: the fill of the letters, not their outline
            for k in range(2, n - 4, 5):
                light[body[k]] = body[k + 1] > 128 and body[k + 4] > 128
        elif kind == 0x15:
            if body[3] & 128:
                size, code = struct.unpack('>HH', body[7:11]), b''
                body = body[7:]
            code += body[4:]
            if size and data[i - n + 3] & 64:
                parts.append((code, size))
        elif kind == 0x80:                                   # end of a display set; an empty one clears the screen
            if out and out[-1].end is None:
                out[-1] = out[-1]._replace(end=at)
            if parts:
                key = sum((glyphs(light[unpack_picture(c, *z)]) for c, z in parts), ())
                out.append(Line(at, None, key, len(key) >= LETTERS, False))
            parts = []
    return [x if x.end is not None else x._replace(end=x.start + 3) for x in out]


def read(path):
    return read_pictures(path.read_bytes()) if path.suffix == '.sup' else read_text(path)


def through_index(video):
    """The same lines from the index of a Matroska file. ValueError if the file has none for its subtitles."""
    source = matroska.Subtitles(video)
    if not source.tracks:
        return []
    k = choose([(k, codec, language, title, forced) for k, (codec, language, title, forced, _) in source.tracks.items()])
    if k is None:
        return []
    blocks, codec = source.blocks(k), source.tracks[k][0]
    if not blocks:
        raise ValueError('subtitles missing from the index')
    if 'PGS' in codec:
        return read_pictures(b''.join(framed(int(t * 90000), data) for t, _, data in blocks))
    items = []
    for t, length, data in blocks:
        text = data.decode('utf8', 'ignore')
        if 'ASS' in codec or 'SSA' in codec:
            text = text.split(',', 8)[-1].replace('\\N', '\n').replace('\\n', '\n')
        if not EFFECT.search(text):
            items.append((t, t + (length or 3), words(text), bool(MARKER.search(text)), text))
    return _mark_lines(items)


def framed(at, data):
    """Segments of one Matroska block with the headers they have in a .sup file."""
    out, i = b'', 0
    while i + 3 <= len(data):
        n = 3 + struct.unpack('>H', data[i + 1:i + 3])[0]
        out += b'PG' + struct.pack('>II', at, 0) + data[i:i + n]
        i += n
    return out


def choose(tracks, preferred=None):
    """Best full subtitle track: text before pictures, preferred language, then English, then any.

    tracks: (key, codec, language, title, forced).
    """
    good = [t for t in tracks if not t[4] and 'orced' not in (t[3] or '')]
    if not good:
        return None
    def rank(t):
        lang = (t[2] or '').lower()
        is_pic = 'PGS' in (t[1] or '').upper() or 'VOBSUB' in (t[1] or '').upper()
        lang_rank = 0 if preferred and lang == preferred.lower() else 1 if lang == 'eng' else 2
        return (is_pic, lang_rank)
    return min(good, key=rank)[0]


def grams(key):
    n = 4 if isinstance(key[0], str) else LETTERS
    return {key[i:i + n] for i in range(len(key) - n + 1)}


def said_before(season, past=()):
    """For each episode, the lines long enough to compare and whether an earlier episode has said them.

    A line counts if half of its groups of four words are known. Groups said in more than half of the season
    are a catch phrase, a song or an opening narration, and say nothing.
    past: lines of the season before, which the first episodes may recall. The same rule removes its catch phrases.
    """
    known, spread, out, few = set(), defaultdict(set), [], max(4, len(season) // 2)
    for q, lines in enumerate(season):
        for x in lines:
            if x.long:
                for u in grams(x.key):
                    spread[u].add(q)
    old = defaultdict(set)
    for q, lines in enumerate(past):
        for x in lines:
            if x.long:
                for u in grams(x.key):
                    old[u].add(q)
    known.update(u for u, q in old.items() if len(q) <= max(4, len(past) // 2))
    for q, lines in enumerate(season):
        row = []
        for x in lines:
            if not x.long:
                continue
            g = grams(x.key)
            rare = [u for u in g if len(spread[u]) <= few]
            if rare and 2 * len(rare) >= len(g):
                row.append((x, 2 * sum(u in known for u in rare) >= len(rare)))
        known.update(u for x in lines if x.long for u in grams(x.key))
        out.append(row)
    return out


def scenes(said, row, earlier, share=.25, jump=90, pause=25):
    """Scenes of earlier episodes played again: runs whose known lines all come from one place, in the same order.

    The clips of a recap come from many places; a story that starts where another stopped comes from one.
    said, row: lines of the episode and what said_before() tells of them. earlier: lines of each earlier episode.
    share: groups of words in common for a line to come from there. jump: longest cut inside the scene."""
    source = defaultdict(list)
    for q, lines in enumerate(earlier):
        for k, x in enumerate(lines):
            if x.long and x.start is not None:
                for u in set(grams(x.key)):
                    source[u].append((q, k, x.start))
    old, seen = {id(x) for x, known in row if known}, []
    for x in said:
        if x.start >= HEAD:
            break
        if x.long:
            g, count = set(grams(x.key)), defaultdict(int)
            for u in g:
                for place in source.get(u, ()):
                    count[place] += 1
            near = [(q, t) for (q, _, t), n in count.items() if n >= share * len(g)]
            if near and (id(x) in old or len(near) <= 2):
                seen.append((x.start, x.end, near, id(x) in old))
    out, k = [], 0
    while k < len(seen):
        last = k
        for q, t in seen[k][2]:
            m = k
            for j in range(k + 1, len(seen)):
                if seen[j][0] - seen[m][1] > pause:
                    break
                after = [b for p, b in seen[j][2] if p == q and 0 <= b - t <= jump]
                if after:
                    t, m = min(after), j
                elif seen[j][3]:                             # a known line from elsewhere: these are clips
                    break
            last = max(last, m)
        if seen[last][1] - seen[k][0] >= REPLAY:
            out.append((seen[k][0], seen[last][1]))
        k = last + 1
    return out


def one_by_scene(row, played):
    """The same lines with one known line left in each scene played again: its lines are one proof, not one each."""
    out, met = [], set()
    for x, known in row:
        k = next((k for k, (a, b) in enumerate(played) if a <= x.start <= b), None) if known else None
        if k is None or k not in met:
            out.append((x, known))
        met.add(k)
    return out


def margin(row, last=HEAD):
    """How far the known lines alone go over the penalty of recap(): under 0, they are not enough without another witness."""
    top = total = 0.
    marks = [GAIN if old else LOSS for x, old in row if x.start < last]
    for w in marks:
        total = max(0., total) + w
        top = max(top, total)
    return top - math.log(max(1, len(marks)) ** 2 / (2 * ALPHA))


def recap(row, first=0., last=HEAD, clips=(), spoken=()):
    """Interval of lines whose log likelihood ratio passes the penalty, or None. Also the number of lines said before
    and the end that would remain without the last evidence, up to two lines of it.

    clips: starts and ends of short runs of sound with an earlier episode, a second witness with the same weight.
    spoken: starts of the lines that announce a recap ("Previously on"). One inside the interval or just before opens it.
    """
    marks = [(x.start, x.end, GAIN if old else LOSS) for x, old in row if first <= x.start < last]
    marks += [(a, b, GAIN) for a, b in clips if first <= a < last and not any(x < b and y > a and w > 0 for x, y, w in marks)]
    marks = sorted(marks + [(t, t, SPOKEN) for t in spoken if first <= t < last])
    penalty = math.log(max(1, len(marks)) ** 2 / (2 * ALPHA))
    best, total, begin = (0., None), 0., 0
    for k, (_, _, w) in enumerate(marks):
        if total <= 0:
            total, begin = 0., k
        total += w
        if total > best[0]:
            best = total, (begin, k)
    if best[1] is None or best[0] < penalty:
        return None
    a, b = best[1]
    start = max((t for t in spoken if marks[a][0] - LEAD <= t <= marks[b][0]), default=marks[a][0])
    k, rest = b, marks[b][2]
    while k > a and rest + max(0, marks[k - 1][2]) <= 2 * GAIN:   # common words said again by chance, twice at most
        k -= 1
        rest = max(0, rest + marks[k][2])
    sure = max(e for _, e, _ in marks[a:k]) if k > a else marks[b][1]
    return start, max(e for _, e, _ in marks[a:b + 1]), sum(w == GAIN for _, _, w in marks[a:b + 1]), sure


def extract(video, folder):
    """Write the chosen track of any file, as text or as pictures. Reads the whole file."""
    info = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'stream=index,codec_name,codec_type:'
                                      'stream_tags=language,title:stream_disposition=forced', '-of', 'json', str(video)],
                                     capture_output=True, check=True).stdout)
    codec = {s['index']: s['codec_name'].replace('dvd_subtitle', 'vobsub') for s in info['streams']}
    k = choose([(s['index'], codec[s['index']], s.get('tags', {}).get('language'), s.get('tags', {}).get('title', ''),
                 s['disposition']['forced']) for s in info['streams'] if s['codec_type'] == 'subtitle'])
    if k is None or codec[k] == 'vobsub':
        return None
    out = Path(folder) / (video.stem[:60] + ('.sup' if 'pgs' in codec[k] else '.srt'))
    if not out.exists():
        subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-i', str(video), '-map', f'0:{k}',
                        *(['-c', 'copy'] if out.suffix == '.sup' else []), str(out)], check=True)
    return out
