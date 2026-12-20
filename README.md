<div align="center">

<img src="assets/branding/banner.png" width="100%" alt="Cue. Episode segment review for Jellyfin">

[![Preview](https://img.shields.io/badge/preview-0.15.0.0-694acc)](CHANGELOG.md)
[![Tested](https://img.shields.io/badge/Jellyfin-12.4.0-138378)](docs/testing.md)
[![Mode](https://img.shields.io/badge/mode-manual%20approval-383956)](#review-workflow)

[Installation](#installation) · [Review](#review-workflow) · [Research](#research) · [Testing](docs/testing.md)

</div>

Cue finds possible intros, recaps and credits. Viewers can report a bad detection or supply missing timestamps. Administrators decide what belongs on a private reviewed timeline. **Only an explicit admin approval for the web player can show a button. No automatic seeks or Jellyfin Media Segments.**

## Fast intro

New configurations default to **Fast intro**. Existing profiles are preserved. To switch, select Fast intro in settings, save and pause, then start the selected episode. Changing profiles invalidates prior analysis keys. Reviews are kept in history but approvals for a different analysis do not carry over.

Cue compares full audio tracks first, then checks only merged windows around recurring audio. A targeted result can miss recaps, credits and openings without shared music. Use **Compare** for full video and subtitle coverage. A failed seek, no viable match, a large window budget or no visually supported intro triggers full processing, which can take longer than Compare. OCR is optional and limited to the target windows on the fast path.

## Features

- Scheduled inventory, serial queue, cache and revision history.
- Strict and density-based audio matching with separate visual components.
- Optional title and credit OCR. Embedded recap phrases with nearby repeated shots.
- English and French review controls. Private feedback export with per-report opt-in.

<img src="assets/admin.png" width="670" alt="Cue running on an isolated Jellyfin with synthetic clips and test feedback">

*Local development instance. Test reports are fictional.*

## How it works

The server plugin sends trusted library entries to a Python process over standard input. Each job is attached to one media source. FFmpeg reads episodes locally. Cue stores descriptors privately and returns candidates with evidence. A recurring scene can still be a false detection.

## Installation

Use a **separate test server**. Follow [the installation guide](docs/install.md) for the plugin and worker. No public catalog or hosted release is available. The old player integration must be absent.

## Configuration

Select libraries in Cue Preview, set local hours, language code and reference count, then save. OCR requires separate dependencies. The background service inventories at startup and every 30 minutes. Saving pauses the queue. Pick a poster, season or episode, check the selection count and press Start analysis. Progress refreshes every ten seconds. Comparison episodes may be decoded as references.

## Review workflow

Open the episode in Jellyfin to check the exact cut. Edit the role and times, accept privately, reject or undo. Share the viewer feedback page from the dashboard. Viewers use Jellyfin Quick Connect, choose an episode, rate a prediction or enter a missing interval. Check a 30-second clip on the timeline. Use Here to set a boundary. Approve and show button publishes the reviewed interval to authorized web viewers. Remove or undo to withdraw it. Private approvals stay private. Multiple reports are evidence for review, never automatic votes for publication.

## Compatibility

Tested on Jellyfin Server 12.4.0 for Windows x64. No client modifications. See [test boundaries](docs/testing.md). Independent project, unaffiliated with Jellyfin.

## Privacy

The private database stores library paths, times, revisions and a pseudonymous viewer identifier. A study export excludes user IDs, titles and paths. It includes only opted-in reports. Treat even these exports as sensitive. See [data use](docs/install.md#data-use).

## Troubleshooting

If the worker is unavailable, check service environment variables, permissions and Python dependencies. An ignored source may be outside the allowed media roots or still changing. Review archived decisions after a cut changes. See the [operator guide](docs/install.md).

## Roadmap

Test multiple cuts and languages on isolated Linux installations. Improve narrative classification. Evaluate other clients and playback queue edge cases.

## Contributing

See [contribution guidelines](CONTRIBUTING.md). License pending. No distribution grant is implied.

## Research

[When is it safe to skip? · Cumulative paper, v0.1–0.12](docs/paper-v012.pdf) · [LaTeX](docs/paper-v012.tex)

The 41-page manuscript follows the project from the first mistimed jump through visual matching, audio alignment, negative results and viewer feedback. No safety certification. Private datasets and feedback stay outside this repository.

