"""Synthetic soundtracks. No recording is used or distributed."""
import subprocess
import numpy as np
from core import RATE


def music(rng, seconds):
    """Random chords with harmonics, decays and percussive noise."""
    n = int(seconds * RATE)
    out = np.zeros(n + 2 * RATE)
    clock = 0.
    root = rng.integers(40, 52)
    while clock < seconds:
        length = rng.choice([.25, .5, .75])
        t = np.arange(int((length + .6) * RATE)) / RATE
        for note in root + rng.choice([0, 3, 5, 7, 10, 12, 15, 19], 3, replace=False):
            f = 440 * 2 ** ((note - 57) / 12)
            tone = sum(np.sin(2 * np.pi * f * k * t + rng.uniform(0, 6.28)) / k ** rng.uniform(.6, 1.6)
                       for k in range(1, 9) if f * k < 3800)
            a = int(clock * RATE)
            out[a:a + len(t)] += tone * np.exp(-3 * t)
        if rng.random() < .5:
            hit = rng.normal(size=1200) * np.exp(-np.arange(1200) / 250)
            out[a:a + 1200] += 2 * hit
        clock += length
    out = out[:n]
    return out / out.std()


def speech(rng, seconds):
    """Harmonic syllables with random formants, fricatives and pauses."""
    n = int(seconds * RATE)
    out = np.zeros(n + RATE)
    a = 0
    while a < n:
        m = int(rng.uniform(.08, .3) * RATE)
        kind = rng.random()
        if kind < .75:
            t = np.arange(m) / RATE
            if kind < .55:
                f = rng.uniform(90, 230)
                source = np.zeros(m)
                source[(np.cumsum(np.full(m, f / RATE)) % 1) < f / RATE] = 1
            else:
                source = rng.normal(size=m) * .3
            spectrum = np.fft.rfft(source)
            freq = np.fft.rfftfreq(m, 1 / RATE)
            shape = sum(np.exp(-((freq - c) / w) ** 2) for c, w in
                        zip(rng.uniform([250, 800, 2000], [900, 2300, 3500]), (120, 180, 260)))
            part = np.fft.irfft(spectrum * shape, m) * np.hanning(m)
            out[a:a + m] += part / (part.std() + 1e-9) * rng.uniform(.5, 1.5)
        a += m
    out = out[:n]
    return out / out.std()


def scene(rng, seconds):
    """Unique episode content: speech, sparse score and room noise."""
    x = speech(rng, seconds) + .35 * music(rng, seconds) + .03 * rng.normal(size=int(seconds * RATE))
    return x / x.std()


def codec(x, name='aac', rate='128k'):
    """Real lossy round trip through FFmpeg at 48 kHz stereo."""
    box = {'aac': 'adts', 'ac3': 'ac3', 'libopus': 'ogg', 'libmp3lame': 'mp3'}[name]
    pcm = (x / np.abs(x).max() * .7).astype('<f4').tobytes()
    raw = ['-f', 'f32le', '-ar', str(RATE), '-ac', '1']
    packed = subprocess.run(['ffmpeg', '-v', 'error', *raw, '-i', 'pipe:0', '-ar', '48000', '-ac', '2',
                             '-c:a', name, '-b:a', rate, '-f', box, 'pipe:1'],
                            input=pcm, stdout=subprocess.PIPE, check=True).stdout
    back = subprocess.run(['ffmpeg', '-v', 'error', '-i', 'pipe:0', *raw, 'pipe:1'],
                          input=packed, stdout=subprocess.PIPE, check=True).stdout
    return np.frombuffer(back, '<f4').astype(float)
