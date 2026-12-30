# Cue

Finds recaps, intros and end credits in TV episodes for Jellyfin.

**Status:** the engine is being rewritten from zero. The research prototype works on whole seasons. There is no Jellyfin plugin and no release yet.

## How it works

- **Sound** finds what repeats between the episodes of a season: openings, credits, clips of a recap.
- **Subtitles** find the lines that an earlier episode has already said, which mark a recap.
- **Picture** finds the end credits, the title drawn over a scene, and the exact place of each cut.

Videos are only read, never changed. The mathematics, with proofs and measurements, is in [`paper/cue.pdf`](paper/cue.pdf).

## Requirements

| | Smallest machine tested |
|---|---|
| Processor | Intel N100, 4 cores (UGREEN DXP2800) |
| Memory | 8 GB installed, about 630 MB used by the engine |
| Graphics | not needed |
| System | Debian 12; also run on Windows 11 |
| Software | Python 3.11 with NumPy, FFmpeg 7.1 |

Weaker machines have not been tried, so the true minimum is not known, and there is no recommended configuration yet.

Time measured on this machine, four files at a time, nothing stored before:

| Season | Episodes | Hours | Time |
|---|---|---|---|
| Dexter, season 1 | 12 | 10.9 | 6 min 01 s |
| Dexter, season 2 | 12 | 10.6 | 5 min 44 s |
| Mr. Robot, season 1 | 10 | 8.1 | 10 min 56 s |
| Mr. Robot, season 2 | 12 | 9.9 | 16 min 32 s |

Mr. Robot takes longer because it has no opening: the engine then looks for the title in the picture.

## Run it

```
pip install numpy
cd research
python engine.py <season folder> [files at a time] [hardware decoder]
```

The hardware decoder is a name known to FFmpeg, such as `vaapi`, `qsv` or `d3d11va`. For now it only serves for the key frames.

## Files

In `research/`:

- `engine.py`: a whole season, from the files to the segments.
- `core.py`: sound, the reference implementation of the rules in the paper.
- `lines.py`: recaps in the subtitles. `matroska.py` reads the subtitles through the index of the file.
- `picture.py`: end credits in the picture.
- `overlay.py`: titles drawn over a scene.
- `judge.py`, `judge.html`: a local page to judge each start and end by eye and ear.
- `check.py`: checks of the theorems and of each rule on small cases.
- `experiments.py`, `synth.py`: the synthetic tables and curves of the paper. Takes about 20 minutes.
- `real.py`, `speed.py`, `review.py`, `review.csv`: the first run on eight real series.

## Limits

Most thresholds were chosen on the same series that measured them. There is no blind annotation yet and no comparison with Intro Skipper. A title drawn differently in one episode is missed there.
