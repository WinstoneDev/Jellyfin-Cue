"""Wall time of a whole season, from the files to the cues, with nothing cached.

Run: python speed.py <season folder> [workers] [cpu mask, hexadecimal] [hardware decoder]
"""
import ctypes
import shutil
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import real
import picture

if __name__ == '__main__':
    folder, workers = Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 4
    if len(sys.argv) > 3 and int(sys.argv[3], 16):           # 0 for no mask. Windows only; ffmpeg inherits the mask
        kernel = ctypes.windll.kernel32
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        kernel.SetProcessAffinityMask.argtypes = ctypes.c_void_p, ctypes.c_size_t
        assert kernel.SetProcessAffinityMask(kernel.GetCurrentProcess(), int(sys.argv[3], 16))
    picture.DECODER = sys.argv[4] if len(sys.argv) > 4 else None
    files = sorted(f for f in folder.rglob('*') if f.suffix in real.VIDEO)
    scratch = Path(tempfile.mkdtemp())
    real.CACHE = picture.CACHE = scratch / 'a'
    real.CACHE.mkdir()
    clock = [time.perf_counter()]
    with ThreadPoolExecutor(workers) as pool:
        episodes = list(pool.map(real.load, files))
        clock.append(time.perf_counter())
        picture.CACHE = scratch / 'b'
        picture.CACHE.mkdir()
        cards = [c for c, _ in pool.map(picture.credits, files)]
        clock.append(time.perf_counter())
    real.season(episodes, .466)
    clock.append(time.perf_counter())
    shutil.rmtree(scratch)
    sound, image, match = (b - a for a, b in zip(clock, clock[1:]))
    print(f'{folder.name[:16]:16s} {len(files):2d} episodes {sum(len(e[0]) for e in episodes) / 36000:5.1f} h '
          f'{sum(f.stat().st_size for f in files) / 1e9:5.1f} GB | sound {sound:5.0f} s, picture {image:4.0f} s, '
          f'matching {match:4.0f} s | {(clock[-1] - clock[0]):5.0f} s, {(clock[-1] - clock[0]) / len(files):.1f} s per episode', flush=True)
