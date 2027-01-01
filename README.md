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
| **Intro** | music shared by the season | | last picture shared by the season, title drawn over a scene |
| **End credits** | music shared by the season | | text on a dark background |

## Results

One viewer, who did not write the rules, checked every start and end by eye and ear, on a review page that is part of the project. An end point is right when it is within 3 seconds of the answer.

**On two series the engine had never seen**, with its rules frozen before the test (50 episodes):

| | Proposed | Starts right | Ends right |
|---|---|---|---|
| Recaps | 22 / 22, and 1 invented | 21 / 22 | 21 / 22 |
| Intros | 50 / 50 | 49 / 50 | **17 / 50** |
| End credits | 50 / 50 | 50 / 50 | 50 / 50 |

That is 208 right out of 246 (85 %). The ends of intros were the weak point. They were then corrected, and the engine now agrees with the viewer on 630 of 648 end points (97 %) over 119 episodes of *Mr. Robot*, *Dexter*, *Dark* and *Andor*.

**Then a blind test.** The rules were frozen again, and the viewer marked the 5 episodes of *Chernobyl* before seeing anything from the engine. Only **5 of 20** end points were right: all five titles were missed, and a dedication was taken for the end credits. Both causes were found and corrected, and the same test now gives 16 of 20, which no longer counts as a test on a new series.

**And a second one.** Six episodes of *Money Heist*, drawn at random before the run, were marked the same way: **22 of 30** end points were right.

| *Money Heist*, 6 episodes, blind | Right |
|---|---|
| Intros | **12 / 12** |
| End credits | 9 / 12, the others start 21 to 30 seconds late, never more than a second early |
| Recaps | 1 / 6: one cut short, one missed (a voice sums up the story with new words), one invented (the last scene played again) |

This season has only two recaps, and over its 13 episodes the frozen engine invented **four**: three were the last scene of the episode before, played again, and one would have skipped 114 seconds of story. All four rested on a short run of known sound and nothing else. Such a run no longer proves a recap. The invented ones are gone, and so is the one true recap it had found: when in doubt, Cue now offers nothing. The late credits were corrected too. No other recap of the 13 seasons tested changed.

> [!NOTE]
> The 97 % is not a promise for your library: these episodes helped to correct the engine. Over the four series met with frozen rules, 235 of 296 end points were right (79 %). Except for *Chernobyl* and *Money Heist*, the viewer saw the proposal of the engine before judging.

### Compared with Intro Skipper

Same files, same computer, with [Intro Skipper](https://github.com/intro-skipper/intro-skipper) 12.0.8.0. A segment counts when a viewer could really skip it: at least 80 % of it covered, and at most 5 seconds outside it.

| Two unseen series, 50 episodes | Recaps | Intros | End credits |
|---|---|---|---|
| Cue, frozen rules | **21 / 22**, 1 invented | 26 / 50 | 50 / 50 |
| Intro Skipper, default settings | 11 / 22, 10 invented | **37 / 50** | 49 / 50 |
| Intro Skipper, recap searches on | 12 / 22, 18 invented | **37 / 50** | 49 / 50 |

Cue was ahead on recaps, Intro Skipper on intros: its lead of 11 comes from the named chapters of one season of *Andor*, which Cue does not use yet. Intro Skipper is also faster, and is a finished plugin. The corrected Cue does better than this on the same series, but only a new series can confirm it. The [paper](paper/cue.pdf) gives all the figures, and `python research/score.py` computes them again from the [answers](paper/data/answers.csv).

## Requirements

| | Smallest machine tested |
|---|---|
| **Processor** | Intel N100, 4 cores (UGREEN DXP2800) |
| **Memory** | 8 GB installed, about 630 MB used by the engine |
| **Graphics** | not needed, but 1.4 to 2.4 times faster with one that supports VAAPI (tested on the N100) |
| **System** | Debian 12. Also runs on Windows 11 |
| **Software** | Python 3.11 with NumPy, FFmpeg 7.1 |

Weaker machines have not been tried, so the true minimum is not known yet. If you try one, [tell us](https://github.com/WinstoneDev/Jellyfin-Cue/issues).

<details>
<summary><b>Time for a whole season on this machine</b></summary>

Four files at a time, nothing stored before, videos on hard disks.

| Season | Episodes | Hours of video | Processor | With the graphics chip |
|---|---|---|---|---|
| Mr. Robot, season 2 (1080p) | 12 | 9.9 | 17 min 51 s | **8 min 55 s** |
| Dexter, season 2 (1080p) | 12 | 10.6 | 7 min 44 s | **5 min 22 s** |
| Dark, season 1 (4K) | 10 | 8.3 | 16 min 08 s | **8 min 20 s** |
| Andor, season 1 (4K) | 12 | 9.1 | 14 min 08 s | **6 min 00 s** |

Mr. Robot takes longer because it has no opening: the title has to be searched in the picture. *Chernobyl* (5 episodes in 4K, 5.4 hours) takes 10 min 33 s with the chip, because its title needs a closer search. *Money Heist* (13 episodes in 1080p, 10.4 hours) takes 5 min 55 s.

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
- **Hardware decoder**: `vaapi` on Linux reads every picture on the graphics chip. Other names known to FFmpeg, such as `qsv` or `d3d11va`, only serve for the key frames for now.

</details>

## Roadmap

- [x] Mathematics of the engine, with proofs
- [x] Intros, recaps and end credits on real seasons
- [x] Titles drawn over a scene
- [x] Page to review each cut by eye and ear
- [x] Hardware decoding for the whole picture stage (VAAPI)
- [x] Test on two unseen series, comparison with Intro Skipper
- [x] Blind tests on two more series
- [x] Scenes played again at the start of an episode are no longer taken for recaps without another proof
- [ ] Recaps told by a voice, or with few lines said again
- [ ] Confirm the corrected rules on more unseen series
- [ ] Jellyfin plugin, with skip buttons, which follows the hardware acceleration chosen in Jellyfin and runs when nobody is watching
- [ ] Version 1.0
- [ ] Optional local assistant that reviews doubtful results

## Project layout

| Path | Content |
|---|---|
| [`paper/`](paper) | The paper, its source and its data |
| [`research/engine.py`](research/engine.py) | A whole season, from the files to the segments |
| [`research/core.py`](research/core.py) | Sound: fingerprints, matching, segmentation |
| [`research/lines.py`](research/lines.py), [`matroska.py`](research/matroska.py) | Subtitles: reading them, finding recaps |
| [`research/picture.py`](research/picture.py) | End credits, and ends of intros, in the picture |
| [`research/overlay.py`](research/overlay.py) | Titles drawn over a scene |
| [`research/judge.py`](research/judge.py) | The review page |
| [`research/score.py`](research/score.py) | The results above, from the answers of the viewer |
| [`research/check.py`](research/check.py) | Checks of the theorems and of each rule |
| [`research/experiments.py`](research/experiments.py), [`real.py`](research/real.py) | The experiments of the paper |

## Contributing

Reports of wrong timings are the most useful help today. [Open an issue](https://github.com/WinstoneDev/Jellyfin-Cue/issues/new/choose) with the series, the episode and the right times, but **never send video, sound or subtitle files**. To change the code, read [CONTRIBUTING.md](CONTRIBUTING.md) first.

## License

Copyright (C) 2026 WinstoneDev. Cue is free software under the [GNU General Public License v3.0](LICENSE). You may use, change and share it; if you distribute a changed version, it must stay under the same license.

---

<sub>Cue is not affiliated with the Jellyfin project. The series named here belong to their owners, and no part of them is in this repository.</sub>
