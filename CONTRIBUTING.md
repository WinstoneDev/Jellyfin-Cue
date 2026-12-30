# Contributing to Cue

Thank you for your help. Cue is still a research prototype, so the code changes quickly: for anything larger than a fix, open an issue first.

## Report a wrong timing

Use the "Wrong timing" form. Give the series, the season and episode, the times found and the right times. Never attach video, sound or subtitle files.

## Change the code

1. Install Python 3.11 or later, FFmpeg, and `pip install -r requirements.txt`.
2. Make your change in a branch.
3. Run the checks:

   ```bash
   cd research
   python check.py
   ```

4. Open a pull request that says what changes and on which series you tried it.

## Rules of the project

- Videos are only read, never changed.
- Nothing is sent outside the machine.
- When in doubt, propose nothing: skipping a scene is worse than leaving some credits.
- A new rule comes with a check in `research/check.py`. A new threshold says where its value comes from.
- Numbers in the documentation are measured, never guessed.

## License

By contributing, you agree that your work is shared under the [GPL-3.0](LICENSE), like the rest of the project.
