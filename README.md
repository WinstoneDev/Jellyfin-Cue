<p align="center"><img src=".github/assets/banner.svg" alt="Cue: finds recaps, intros and end credits for Jellyfin" width="100%"></p>

<p align="center">
  <a href="https://github.com/WinstoneDev/Jellyfin-Cue/actions/workflows/checks.yml"><img src="https://github.com/WinstoneDev/Jellyfin-Cue/actions/workflows/checks.yml/badge.svg" alt="Checks"></a>
  <img src="https://img.shields.io/badge/status-research%20prototype-F2A541" alt="Status: research prototype">
  <img src="https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python 3.11 or later">
  <img src="https://img.shields.io/badge/for-Jellyfin-AA5CC3?logo=jellyfin&logoColor=white" alt="For Jellyfin">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-GPL--3.0-3FB950" alt="License: GPL-3.0"></a>
  <a href="paper/cue.pdf"><img src="https://img.shields.io/badge/paper-PDF-00A4DC" alt="Paper"></a>
</p>

<p align="center">
  <a href="#how-it-works">How it works</a> ·
  <a href="#results">Results</a> ·
  <a href="#requirements">Requirements</a> ·
  <a href="#getting-started">Getting started</a> ·
  <a href="#roadmap">Roadmap</a> ·
  <a href="#contributing">Contributing</a>
</p>

Cue looks at a whole season and finds where each episode has its **recap**, its **intro** and its **end credits**, so that a player can offer to skip them. Everything runs on your own machine, and your videos are only read, never changed.

> [!IMPORTANT]
> Cue is a research prototype. It works from the command line on whole seasons. **There is no Jellyfin plugin to install yet**: see the [roadmap](#roadmap).

<p align="center"><img src=".github/assets/timeline.svg" alt="Recap, intro and end credits found in Dexter S02E03" width="100%"></p>

## Features

- **Recaps too, not only intros.** The lines of a recap were already said in an earlier episode, and Cue finds them in the subtitles, even when they are stored as pictures.
- **End credits without repeated music.** They are found in the picture when each episode ends on a different song.
- **Titles drawn over a scene.** For series with no real opening, Cue learns the drawing of the title and finds it on any background.
- **Precise cuts.** Sound gives the place, then the picture gives the exact moment.
- **No cloud, no account, no graphics card needed.** It runs on a small NAS.
- **Explained.** Each rule is written, and proved where it can be, in a [paper](paper/cue.pdf).

## How it works

<p align="center"><img src=".github/assets/flow.svg" alt="Sound, subtitles and picture are combined to choose each segment and its exact cut" width="100%"></p>

| | Sound | Subtitles | Picture |
|---|---|---|---|
| **Recap** | clips heard in an earlier episode | lines said in an earlier episode | "Previously on" card, fade to black |
| **Intro** | music shared by the season | | title drawn over a scene |
| **End credits** | music shared by the season | | text on a dark background |

## Results

One viewer checked every start and end below by eye and ear, on a review page that is part of the project.

| Season | Recaps found | Intros found | End credits found |
|---|---|---|---|
| Dexter, season 1 | 11 / 11 | 12 / 12 | 12 / 12 |
| Dexter, season 2 | 12 / 12 | 12 / 12 | 12 / 12 |
| Dexter, season 3, first two episodes | 2 / 2 | 2 / 2 | 2 / 2 |
| Mr. Robot, season 1 | 9 / 9 | 9 / 10 | 10 / 10 |
| Harry Potter, first two episodes | none to find | 0 / 2 | 2 / 2 |

Only four episodes had nothing to find in one of these columns, and nothing was reported there. Most cuts are within one second of the viewer's choice. The worst errors are a recap that ends 22 s too early, one that starts 8 s too early, and credits that start 6 s too early.

> [!NOTE]
> Read these numbers with care. The rules were improved with the help of these same answers, and the viewer saw the proposal of the engine before judging. One cut in five falls on the side of the story, most often by less than half a second. A blind test on new series and a comparison with [Intro Skipper](https://github.com/intro-skipper/intro-skipper) are still to be done.

## Requirements

| | Smallest machine tested |
|---|---|
| **Processor** | Intel N100, 4 cores (UGREEN DXP2800) |
| **Memory** | 8 GB installed, about 630 MB used by the engine |
| **Graphics** | not needed |
| **System** | Debian 12. Also runs on Windows 11 |
| **Software** | Python 3.11 with NumPy, FFmpeg 7.1 |

Weaker machines have not been tried, so the true minimum is not known yet. If you try one, [tell us](https://github.com/WinstoneDev/Jellyfin-Cue/issues).

<details>
<summary><b>Time for a whole season on this machine</b></summary>

Four files at a time, nothing stored before.

| Season | Episodes | Hours of video | Time |
|---|---|---|---|
| Dexter, season 1 | 12 | 10.9 | 6 min 01 s |
| Dexter, season 2 | 12 | 10.6 | 5 min 44 s |
| Dexter, season 3 | 12 | 10.5 | 7 min 25 s |
| Mr. Robot, season 1 | 10 | 8.1 | 10 min 56 s |
| Mr. Robot, season 2 | 12 | 9.9 | 16 min 32 s |

Mr. Robot takes longer because it has no opening: the title has to be searched in the picture.

</details>

## Getting started

You need Python 3.11 or later, and [FFmpeg](https://ffmpeg.org/download.html) on the path.

```bash
git clone https://github.com/WinstoneDev/Jellyfin-Cue.git
cd Jellyfin-Cue
pip install -r requirements.txt
cd research
python engine.py "/path/to/Series/Season 01"
```

Cue compares episodes with each other, so give it a whole season. It prints one line per episode:

```text
 3 recap 00:01.5-01:12.7  opening 01:19.2-02:59.4  credits 51:18.7-52:22.5  both 839 lines
```

`both` means that sound and picture agree on the credits, and the last number counts the subtitle lines read.

<details>
<summary><b>Options</b></summary>

```bash
python engine.py <season folder> [files at a time] [hardware decoder]
```

- **Files at a time**: 4 by default.
- **Hardware decoder**: a name known to FFmpeg, such as `vaapi`, `qsv` or `d3d11va`. For now it only serves for the key frames.

</details>

## Roadmap

- [x] Mathematics of the engine, with proofs
- [x] Intros, recaps and end credits on real seasons
- [x] Titles drawn over a scene
- [x] Page to review each cut by eye and ear
- [ ] Hardware decoding for the whole picture stage
- [ ] Blind test on new series, comparison with Intro Skipper
- [ ] Jellyfin plugin, with skip buttons
- [ ] Version 1.0
- [ ] Optional local assistant that reviews doubtful results

## Project layout

| Path | Content |
|---|---|
| [`paper/`](paper) | The paper, its source and its data |
| [`research/engine.py`](research/engine.py) | A whole season, from the files to the segments |
| [`research/core.py`](research/core.py) | Sound: fingerprints, matching, segmentation |
| [`research/lines.py`](research/lines.py), [`matroska.py`](research/matroska.py) | Subtitles: reading them, finding recaps |
| [`research/picture.py`](research/picture.py) | End credits in the picture |
| [`research/overlay.py`](research/overlay.py) | Titles drawn over a scene |
| [`research/judge.py`](research/judge.py) | The review page |
| [`research/check.py`](research/check.py) | Checks of the theorems and of each rule |
| [`research/experiments.py`](research/experiments.py), [`real.py`](research/real.py) | The experiments of the paper |

## Contributing

Reports of wrong timings are the most useful help today. [Open an issue](https://github.com/WinstoneDev/Jellyfin-Cue/issues/new/choose) with the series, the episode and the right times, but **never send video, sound or subtitle files**. To change the code, read [CONTRIBUTING.md](CONTRIBUTING.md) first.

## License

Cue is free software under the [GNU General Public License v3.0](LICENSE). You may use, change and share it; if you distribute a changed version, it must stay under the same license.

---

<sub>Cue is not affiliated with the Jellyfin project. The series named here belong to their owners, and no part of them is in this repository.</sub>
