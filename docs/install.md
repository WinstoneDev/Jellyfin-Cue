# Test installation

Use a disposable, isolated Jellyfin 12.4.0 server. No production upgrade. The GUID is 159afcb2-4564-4a21-98e9-9de7a299bea2, shared with the earlier private Cue. Never load both versions. If upgrading from 0.13, preserve its Cue Preview player script entry. Keep existing Spotlight and Wrapped transformations.

1. With .NET 10 SDK and Python 3.14, run these commands from the source directory if building locally.

       dotnet build src/Cue.Plugin -c Release
       python scripts/package.py

2. Verify dist/SHA256SUMS. Stop the test server. Unpack CuePreview_0.14.0.0.zip into a new CuePreview_0.14.0.0 directory directly under the test server plugins directory. The DLL must be at its root. Extract CueWorker_0.14.0.zip separately into an operator-owned directory visible to the Jellyfin process. Keep worker code and environment read-only for the service.

3. Create a dedicated environment. Use the exact interpreter in CUE_PYTHON.

       python -m venv .venv
       .venv/bin/python -m pip install -r worker/requirements.txt

   On Windows use .venv\Scripts\python.exe. Supply compatible ffmpeg and ffprobe binaries independently. OCR is off by default. For the optional branch install rapidocr-onnxruntime 1.2.3, a compatible ONNX runtime, Pillow and OpenCV in that environment after reviewing distribution terms. Run tests/signals.py --ocr with CUE_FONT pointing to a local TrueType font. No binaries or models are bundled.

4. Example service environment inside a Linux test container. Replace paths with absolute paths visible **inside the same container**. These are examples only.

       CUE_PYTHON=/opt/cue/.venv/bin/python
       CUE_WORKER=/opt/cue/worker/main.py
       CUE_ROOTS=/media/shows
       CUE_FFMPEG=/usr/lib/jellyfin-ffmpeg/ffmpeg
       CUE_PROBE=/usr/lib/jellyfin-ffmpeg/ffprobe

   CUE_ROOTS accepts multiple local directories separated by semicolons on Windows or colons on Linux. No root means no authorized media. Use trusted standalone files, a read-only media mount, private durable writable Jellyfin data and no worker network access. The child process inherits the host account and environment. It is not a security sandbox. Enforce CPU, memory, IO and network limits externally. No sidecar server or extra port. A stock NAS image may lack Python. Use a separate test image with dependencies built for that architecture. Do not install into a running production container.

5. Start Jellyfin, open Dashboard → Plugins → Cue Preview. Select a TV library and save. Test a small season first. Wait at least 120 seconds after writing a file. The periodic inventory retries ignored files. Trigger a manual scan for faster discovery. The native task inventories only. One worker job runs at a time during local hours. The service checks playback every three seconds during a job and interrupts work. Pause requeues. Select the desired scope and start again to resume. Completed selections can be reanalysed using cached descriptors. Settings use a comma-separated exclusion list of exact series names, series:season or compact Jellyfin episode IDs. Hours cannot span midnight. Filter the review list by episode or series.

6. Open the dashboard viewer link or append /CuePreview/feedback/page to the server base URL. Quick Connect must be enabled. Use HTTPS beyond loopback. Approve only a challenge you initiated, then sign out. No token is stored by Cue on disk in the browser. Users can review analyzed visible episodes only. Use hh:mm:ss.xxx relative to playback. A recap phrase is a cue, not a complete recap. Verify start, end, story and post-credit content before accepting. A rejection hides the item on the private curated list. Undo pops the latest decision for that slot. Raw hypotheses remain visible.

## Data use

Private data lives under the server DataPath in CuePreview/queue.sqlite plus features/. Back up this folder while stopped. Viewer account hashes are pseudonyms. The latest response per viewer, source version and candidate slot replaces its predecessor. One missing slot per role. Changing a vote without opting in excludes its current slot from future exports. Old analyses may still have separate reports. No automatic deletion of review history. Operators must manage access, retention, withdrawal and existing copies before real use. No automatic training or remote transfer.

The admin study JSON retains the original role and bounds, reported role, times, engine and current flag. Group and sample identifiers are randomly re-keyed per export. CSV is a reduced view. Run python scripts/feedback.py study.json privately. Differences are viewer suggestions, not independent truth. A private admin decision is not a safety certification.

## Maintenance

Check plugin loading in Jellyfin logs locally. Do not publish logs. Worker diagnostics show exception classes. Storage failure may appear as an unavailable worker. Stop the service and back up the directory before updates. Replace worker and plugin together. Schema 1 to 2 creates before-v2.sqlite. A newer unknown schema fails closed. For rollback restore the matching backup and binaries. To uninstall, stop the test service, remove only its CuePreview plugin directory and environment entries and restart. Keep the private folder for recovery. No provider data needs removal.

The catalog file is a template. Only after an approved hosting decision set CUE_CATALOG_BASE to an HTTPS directory you control and rerun packaging. Serve the resulting manifest, logo and plugin ZIP together. The Python worker remains a separate install. Do not publish the private audit archive.

## Optional web player buttons

For optional Jellyfin Web 12.4 integration, append only the following script with File Transformation before the closing head tag. Keep existing transformations and back up the original configuration.

    <script type="module" src="../CuePreview/player.js?v=0130"></script>

Reload the web client after restarting. The plugin checks visibility and withholds buttons for ambiguous multiple sources. Recheck all intervals after changing a media file. The client checks the approved marker again at click time. The Next episode button follows the play queue when available. This integration uses internal web player APIs and requires retesting after Jellyfin upgrades.

The admin clip uses FFmpeg and the first audio track, which may differ from the analysis track. For OCR install rapidocr-onnxruntime 1.2.3 with ONNX Runtime, pyclipper, six, Shapely, PyYAML, Pillow and a compatible OpenCV build. Use only one OpenCV variant. Saving settings pauses analysis. Enable OCR before launching the selection.


## Analysis progress and hardware decoding

Cue extracts audio features for the selected episode and its references, then
compares them before decoding video. It still searches the complete episode.
The progress bar shows the current phase and its estimated time remaining
when enough progress has been measured. Reference preparation and optional
OCR have their own phases.

On Linux, if the Jellyfin process can open a VA-API render node in
`/dev/dri`, Cue tries hardware decoding for supported 4:2:0 video formats.
If FFmpeg cannot decode the stream through VA-API, Cue retries the video
phase on CPU. This is separate from Jellyfin's playback transcoding settings.
