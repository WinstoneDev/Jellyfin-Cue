"""A page to judge each start and end by eye and ear, on short clips. The videos are only read.

Run: python judge.py <folder of the videos> <results.json> <work folder> [port]
results.json: one list by season, as written by engine.py. Answers go to <work folder>/answers.json.
"""
import json
import re
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

NEAR, PART = 10, 300                                         # seconds on each side, seconds of a part of the episode
KINDS = 'recap', 'opening', 'credits'


def questions(root, results):
    paths, out = {p.name: p for p in root.rglob('*') if p.is_file()}, []
    for season in results:
        for number, e in enumerate(season, 1):
            path, length = paths[e['file']], e['length']
            for kind in KINDS:
                for side in (0, 1) if e[kind] else (0,):
                    at = e[kind][side] if e[kind] else None
                    if at is None:
                        wide = (max(0, length - 240), length) if kind == 'credits' else (0, min(360, length))
                        near = wide
                    else:
                        near, wide = [(max(0, at - r), min(length, at + r)) for r in (NEAR, 75)]
                    m = re.search(r'S(\d+)E(\d+)', path.name, re.I)
                    out.append(dict(id=len(out), path=path, season=re.split(r'[. ]S\d\d', path.name)[0].replace('.', ' ') + (f' S{m[1]}' if m else ''),
                                    episode=m[0] if m else path.stem, number=int(m[2]) if m else number, file=e['file'], kind=kind,
                                    side=('start', 'end')[side], at=at, near=near, wide=wide, length=length))
    return out


class Clips:
    def __init__(self, folder):
        self.folder, self.locks, self.guard = folder, {}, threading.Lock()
        self.slots = threading.Semaphore(2)

    def get(self, q, size):
        a, b = q[size] if size in ('near', 'wide') else (int(size) * PART, min(q['length'], (int(size) + 1) * PART))
        out = self.folder / f"{re.sub('[^A-Za-z0-9]+', '-', q['file'])[:80]}_{a:.1f}_{b:.1f}.mp4"
        with self.guard:
            lock = self.locks.setdefault(out, threading.Lock())
        with lock:
            if not out.exists():
                part = out.with_suffix('.part')
                with self.slots:
                    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-nostdin', '-ss', f'{a:.3f}', '-i', str(q['path']), '-t', f'{b - a:.3f}',
                                    '-map', '0:v:0', '-map', '0:a:0', '-vf', 'scale=640:-2,format=yuv420p', '-c:v', 'libx264', '-preset',
                                    'veryfast', '-crf', '25', '-g', '12', '-c:a', 'aac', '-ac', '2', '-b:a', '128k', '-sn', '-map_chapters', '-1',
                                    '-movflags', '+faststart', '-f', 'mp4', str(part)], check=True)
                part.replace(out)
        return out


def serve(root, source, work, port):
    """source: the results file. Seasons added at its end while the page runs appear at the next visit."""
    asked, clips, seen = [], Clips(work / 'clips'), [None]

    def refresh():
        nonlocal asked
        with guard:
            stamp = source.stat().st_mtime_ns
            if stamp != seen[0]:
                try:
                    new = questions(root, json.loads(source.read_text()))
                except (ValueError, KeyError, OSError) as error:
                    return print('results not read:', repr(error), flush=True)
                asked, seen[0] = new, stamp
                threading.Thread(target=prepare, args=(new,), daemon=True).start()
                print(len(asked), 'questions', flush=True)

    clips.folder.mkdir(parents=True, exist_ok=True)
    book, guard = work / 'answers.json', threading.Lock()
    answers = json.loads(book.read_text()) if book.exists() else {}
    key = lambda q: f"{q['file']}|{q['kind']}|{q['side']}|{q['at']}"

    class Page(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def log_message(self, *_):
            pass

        def send(self, body, kind='application/json', status=200, **headers):
            self.send_response(status)
            for name, value in {'Content-Type': kind, 'Content-Length': len(body), **headers}.items():
                self.send_header(name.replace('_', '-'), str(value))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            clip = re.fullmatch(r'/clip/(\d+)/(near|wide|\d{1,3})', self.path)
            if self.path == '/':
                self.send((Path(__file__).parent / 'judge.html').read_bytes(), 'text/html; charset=utf-8', Cache_Control='no-store')
            elif self.path == '/cues':
                refresh()
                self.send(json.dumps([{**{k: v for k, v in q.items() if k not in ('path', 'file')}, 'answer': answers.get(key(q))}
                                      for q in asked]).encode(), Cache_Control='no-store')
            elif clip and int(clip[1]) < len(asked) and (clip[2] in ('near', 'wide') or int(clip[2]) * PART < asked[int(clip[1])]['length']):
                try:
                    data = clips.get(asked[int(clip[1])], clip[2]).read_bytes()
                except (subprocess.CalledProcessError, OSError):
                    return self.send(b'clip failed', 'text/plain', 500)
                part = re.fullmatch(r'bytes=(\d+)-(\d*)', self.headers.get('Range', ''))
                if not part:
                    return self.send(data, 'video/mp4', Accept_Ranges='bytes')
                a, b = int(part[1]), min(int(part[2] or len(data)), len(data) - 1)
                if a > b:
                    return self.send(b'', 'text/plain', 416, Content_Range=f'bytes */{len(data)}')
                self.send(data[a:b + 1], 'video/mp4', 206, Accept_Ranges='bytes', Content_Range=f'bytes {a}-{b}/{len(data)}')
            else:
                self.send(b'not found', 'text/plain', 404)

        def do_POST(self):
            try:
                size = int(self.headers.get('Content-Length', 0))
                if self.path != '/answer' or size > 4096 or self.headers.get('Content-Type') != 'application/json':
                    raise ValueError
                got = json.loads(self.rfile.read(size))
                q, verdict = asked[int(got['id'])], got['verdict']
                if verdict not in ('good', 'moved', 'none', 'unsure'):
                    raise ValueError
                begin, end = [round(float(got[k]), 2) if verdict == 'moved' and got.get(k) is not None else None for k in ('time', 'end')]
                if verdict == 'moved' and begin is None and end is None:
                    raise ValueError
                a = dict(verdict=verdict, time=begin, end=end, said=int(time.time()), file=q['file'], kind=q['kind'], side=q['side'], proposed=q['at'])
            except (ValueError, KeyError, IndexError, TypeError):
                self.close_connection = True
                return self.send(b'bad answer', 'text/plain', 400)
            with guard:
                answers[key(q)] = a
                part = book.with_suffix('.part')
                part.write_text(json.dumps(answers, indent=1))
                part.replace(book)
            self.send(json.dumps(a).encode())

    def prepare(some):
        for q in sorted(some, key=lambda q: q['at'] is None):  # the long ones last
            try:
                clips.get(q, 'near')
            except (subprocess.CalledProcessError, OSError) as error:
                print(q['file'], q['kind'], error, flush=True)
        print('clips ready', flush=True)

    server = ThreadingHTTPServer(('', port), Page)
    refresh()
    print('port', port, flush=True)
    server.serve_forever()


if __name__ == '__main__':
    serve(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), int(sys.argv[4]) if len(sys.argv) > 4 else 8765)
