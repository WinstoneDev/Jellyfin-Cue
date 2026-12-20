# Preview 0.15.0.0

- Add Fast intro with full audio search, targeted video checks and automatic full-video fallback.
- Merge windows padded by three seconds and separated by at most two seconds. Fall back above 12 windows, 180 seconds or 60% of any input.
- Cache stream metadata, window descriptors and OCR results. Extract embedded text tracks together on full scans.
- Show coverage, elapsed time and cache hits in the episode view. Keep manual approval mandatory.

# Preview 0.14.0.0

- Extract and compare audio before processing full-episode video.
- Try VA-API video decoding on Linux and retry on CPU for unsupported streams.
- Show the current phase, progress, decoder and a phase-level time estimate.
- Keep audio and video feature caches separate so a retry can reuse completed work.

# Preview 0.13.0.0

Added episode selection, clip previews and browser player buttons for manually
approved markers.

# Preview 0.12.0.0

New observer-only plugin, independent worker, local review history, optional viewer corrections and consent-gated study export. No native segment provider. Incompatible with the old injected Cue player script. Use an isolated instance.
