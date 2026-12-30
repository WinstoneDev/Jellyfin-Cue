"""Subtitles of a Matroska file read through its index, without reading the rest of the file.

Most writers index every subtitle with its exact place. A few hundred short reads then replace several gigabytes.
"""
import zlib

TOP = {'tracks': 0x1654AE6B, 'cues': 0x1C53BB6B}


def number(f, keep=False):
    first = f.read(1)
    if not first or not first[0]:
        raise ValueError('not a Matroska number')
    n = 8 - first[0].bit_length()
    v = first[0] if keep else first[0] & (1 << 7 - n) - 1
    for c in f.read(n):
        v = v << 8 | c
    return v


def children(f, end):
    while f.tell() < end:
        name, size = number(f, True), number(f)
        at = f.tell()
        yield name, at, size
        f.seek(at + size)


def read(f, element):
    f.seek(element[0])
    return f.read(element[1])


def fields(f, at, size):
    f.seek(at)
    return {name: (p, s) for name, p, s in children(f, at + size)}


def integer(f, found, name, default=0):
    return int.from_bytes(read(f, found[name]), 'big') if name in found else default


class Subtitles:
    """tracks: number -> (codec, language, title, forced, default). blocks(number): (start, duration or None, payload)."""

    def __init__(self, path):
        self.f = f = open(path, 'rb', buffering=8192)
        if number(f, True) != 0x1A45DFA3:
            raise ValueError('not Matroska')
        f.seek(number(f), 1)
        if number(f, True) != 0x18538067:
            raise ValueError('no segment')
        size = number(f)
        self.base, places, self.scale = f.tell(), {}, 1000000
        for name, at, s in children(f, self.base + size):
            if name == 0x114D9B74:                           # table of contents
                for _, p, n in list(children(f, at + s)):
                    seek = fields(f, p, n)
                    if 0x53AB in seek and 0x53AC in seek:
                        places[integer(f, seek, 0x53AB)] = self.base + integer(f, seek, 0x53AC)
            elif name == 0x1549A966:
                self.scale = integer(f, fields(f, at, s), 0x2AD7B1, 1000000)
            elif name == 0x1F43B675:
                break
            places.setdefault(name, None)
            if name in TOP.values():
                places[name] = (at, s)
        for name in TOP.values():
            if isinstance(places.get(name), int):
                f.seek(places[name])
                if number(f, True) != name:
                    raise ValueError('wrong table of contents')
                s = number(f)
                places[name] = f.tell(), s
        if not all(places.get(name) for name in TOP.values()):
            raise ValueError('no index')
        self.tracks, self.packing, self.places = {}, {}, {}
        for _, p, n in self.each(places[TOP['tracks']], 0xAE):
            t = fields(f, p, n)
            if integer(f, t, 0x83) != 17:
                continue
            k = integer(f, t, 0xD7)
            text = lambda name, default: read(f, t[name]).decode('utf8', 'replace') if name in t else default
            self.tracks[k] = (text(0x86, ''), text(0x22B59C, 'eng'), text(0x536E, ''),
                              bool(integer(f, t, 0x55AA)), bool(integer(f, t, 0x88, 1)))
            if 0x6D80 in t:
                self.packing[k] = self.unpacking(*t[0x6D80])
        for _, p, n in self.each(places[TOP['cues']], 0xBB):
            f.seek(p)
            point = list(children(f, p + n))
            time = next(integer(f, {0xB3: (q, s)}, 0xB3) for name, q, s in point if name == 0xB3)
            for name, q, s in point:
                if name == 0xB7:
                    c = fields(f, q, s)
                    k = integer(f, c, 0xF7)
                    if k in self.tracks:
                        self.places.setdefault(k, []).append(
                            (time, integer(f, c, 0xF1), integer(f, c, 0xF0) if 0xF0 in c else None))

    def each(self, element, name):
        self.f.seek(element[0])
        return [c for c in children(self.f, sum(element)) if c[0] == name]

    def unpacking(self, at, size):
        f = self.f
        for _, p, n in self.each((at, size), 0x6240):
            c = fields(f, p, n)
            if 0x5034 in c:
                c = fields(f, *c[0x5034])
                kind = integer(f, c, 0x4254)
                head = read(f, c[0x4255]) if 0x4255 in c else b''
                if kind == 0:
                    return zlib.decompress
                if kind == 3:
                    return lambda data: head + data
            raise ValueError('unknown packing')
        return bytes

    def blocks(self, track):
        f, out, unpack, head = self.f, [], self.packing.get(track, bytes), None
        for time, cluster, inside in sorted(self.places.get(track, ()), key=lambda p: (p[1], p[2] or 0)):
            if inside is None:
                raise ValueError('index without the place of the subtitles')
            name = None
            if head:                                         # same header size as the last cluster: one seek less
                f.seek(self.base + cluster + head + inside)
                try:
                    name, size = number(f, True), number(f)
                    at = f.tell()
                    first = fields(f, at, size)[0xA1][0] if name == 0xA0 and size < 1 << 20 else at
                    f.seek(first)
                    if name not in (0xA0, 0xA3) or number(f) != track:
                        name = None
                except (ValueError, KeyError):
                    name = None
                if name:
                    f.seek(at)
            if not name:
                f.seek(self.base + cluster)
                if number(f, True) != 0x1F43B675:
                    raise ValueError('wrong index')
                number(f)
                head = f.tell() - self.base - cluster
                f.seek(inside, 1)
                name, size = number(f, True), number(f)
            at, length = f.tell(), None
            if name == 0xA0:
                group = fields(f, at, size)
                at, size = group[0xA1]
                if 0x9B in group:
                    length = integer(f, group, 0x9B) * self.scale / 1e9
            elif name != 0xA3:
                raise ValueError('wrong index')
            f.seek(at)
            if number(f) != track:
                raise ValueError('wrong index')
            f.seek(3, 1)
            out.append((time * self.scale / 1e9, length, unpack(f.read(at + size - f.tell()))))
        return out
