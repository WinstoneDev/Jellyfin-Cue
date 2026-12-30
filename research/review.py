"""Material for judging the credits by eye. Run after real.py: python review.py <same folder> <output folder>

Writes one sheet per season, with one row per episode: three pictures around the start, three around the end.
Prints the number of false cards in minutes 7 to 22, at least 60 seconds before the credits.
The verdicts given on these sheets are in review.csv.
"""
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
import picture
import real


def false_cards(job):
    path, cue = job
    t, kinds = (np.concatenate(v) for v in zip(*((t, picture.kind(x)) for t, x in
                                                 (picture.grab(path, a, 300, 'nokey') for a in (420, 720, 1020)))))
    t, first = np.unique(t, return_index=True)
    keep = t < (cue['credits'][0] if cue['credits'] else np.inf) - 60
    kinds = kinds[first][keep]
    run = picture.best_run(kinds)
    return len(kinds), int((kinds == picture.CARD).sum()), float(t[run[1]] - t[run[0]]) if run else 0.


def row(job):
    path, cue = job
    out = []
    for x in cue['credits'] or ():
        t, frames = picture.grab(path, max(0, x - 1.2), 2.4)
        k = int(np.searchsorted(t, x - .005))
        out += [frames[min(max(i, 0), len(t) - 1)][::2, ::2] for i in (k - 24, k - 1, k)] if len(t) else []
    out += [np.zeros((picture.H // 2, picture.W // 2), 'u1')] * (6 - len(out))
    sheet = np.minimum(np.concatenate(out, 1).astype('i4') * 2, 255).astype('u1')
    sheet[-1] = sheet[:, picture.W // 2 * 3] = 160
    return sheet


if __name__ == '__main__':
    report = json.loads((real.CACHE / 'report.json').read_text())['seasons']
    total = np.zeros(2, int)
    longest = 0
    for name, season in report.items():
        files = sorted(f for f in (Path(sys.argv[1]) / name).rglob('*') if f.suffix in real.VIDEO)
        jobs = list(zip(files, season['cues']))
        with ThreadPoolExecutor(4) as pool:
            for n, cards, run in pool.map(false_cards, jobs):
                total += n, cards
                longest = max(longest, run)
            sheet = np.concatenate(list(pool.map(row, jobs)))
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'gray', '-s',
                        f'{sheet.shape[1]}x{sheet.shape[0]}', '-i', '-', str(Path(sys.argv[2]) / f'{name[:12]}.png')],
                       input=sheet.tobytes(), check=True)
    print(f'{total[1]} cards in {total[0]} key pictures, longest run {longest:.1f} s')
