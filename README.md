# Dev Workspace

A local workspace for reviewing Project Aria recordings, annotating dressing phases and preparing timestamped frames for VLM experiments.

> [!IMPORTANT]
> **All MP4 recordings sent to third-party APIs (AIHubMix, OpenRouter or any other provider) come from the pilot study.** To protect participants' privacy and comply with data privacy requirements, inference on the formal recordings will run on GPUs in the KTH compute cluster, and the data will stay entirely local.

**Available now:** Data Library, MP4 playback, timeline annotation, full-video frame extraction, CSV/JSON annotation export and import, **VRS → MP4** conversion (choice of resolution, optional audio, and eye-gaze and hand-tracking overlays drawn onto the video), and a single-recording **VLM Run** (two-stage, Stage 1 + P1 search, tile re-segmentation or sliding-window phase labels through AIHubMix, Vercel AI Gateway, OpenRouter or a self-hosted vLLM server) with versioned prompts in **Prompt Library**; **VLM Tasks** lists every run across recordings and opens each one in its recording. Batch VLM tasks run multiple recordings with shared settings; Evaluation is planned. No local GPU is required: VLM inference uses a provider API key or a self-hosted vLLM server.

Each teammate runs their own local instance. Research recordings, frames, annotations, databases and credentials are not included in the repository.

## 1. Install and start

The verified setup is **macOS with Python 3.12, Node.js 24 and FFmpeg/ffprobe**. The commands and launcher below use a POSIX environment; native Windows startup is not currently supported. Other platforms have not been verified.

Clone the shared repository, or extract a copy of its source code, and run all commands from its root directory:

```sh
git clone git@github.com:CallMeSaltyF1sh/aria-dev-workspace.git
cd aria-dev-workspace
```

On macOS, install the prerequisites through Homebrew. Skip this step if the required tools are already installed:

```sh
brew install python@3.12 ffmpeg fnm
fnm install 24
```

Create a dedicated Python environment and install the locked dependencies:

```sh
python3.12 -m venv app/backend/.venv
app/backend/.venv/bin/python -m pip install -r app/backend/requirements.lock
```

Install the frontend dependencies and start both services:

```sh
fnm exec --using 24 npm ci --prefix app/frontend
python3 scripts/dev_workspace.py
```

Open **<http://127.0.0.1:5173>**. Stop both services with **Ctrl+C** in the terminal that started them. The launcher also runs the backend on `127.0.0.1:8000` and applies SQLite migrations automatically. Use `scripts/dev_workspace.py` as the supported startup entry point.

If Node 24 is installed without fnm, use `npm ci --prefix app/frontend` instead. The launcher uses fnm when it is available, otherwise it uses npm from PATH. If fnm is installed, install Node 24 through it before starting the launcher.

An empty Data Library on first launch is expected: add recordings as described below. `data/` and `workspace/` are created automatically by the backend.

### Optional: VLM API key

VLM Run supports AIHubMix, Vercel AI Gateway, OpenRouter and a self-hosted vLLM server. It reads `AIHUBMIX_API_KEY`, `AI_GATEWAY_API_KEY`, `OPENROUTER_API_KEY`, `SELF_HOSTED_API_URL` and the model lists `VLM_MODELS` (AIHubMix; the first listed model is the default), `OPENROUTER_MODELS` and `SELF_HOSTED_MODELS` from `.env.local` in the repository root (ignored by Git) when the backend starts:

```sh
test -e .env.local || cp .env.example .env.local
```

Edit `.env.local` without replacing any other keys already in it:

```dotenv
AIHUBMIX_API_KEY=your_aihubmix_key_here
AI_GATEWAY_API_KEY=your_vercel_gateway_key_here
VLM_MODELS=qwen3-vl-plus
VLM_API_URL=https://aihubmix.com/v1/chat/completions
# Optional: OpenRouter, alongside AIHubMix. These models are added to the dropdown.
OPENROUTER_API_KEY=your_openrouter_key_here
OPENROUTER_MODELS=qwen/qwen3.5-9b
# Optional: your own vLLM server (no key), e.g. through an SSH tunnel.
SELF_HOSTED_API_URL=http://127.0.0.1:18000/v1/chat/completions
SELF_HOSTED_MODELS=Qwen/Qwen3.5-9B
```

The model picker groups options by API channel and shows its icon. Vercel offers `alibaba/qwen3.8-27b`; AIHubMix options come from `VLM_MODELS`. A model listed only in `OPENROUTER_MODELS` is sent to OpenRouter with `OPENROUTER_API_KEY`. A model listed in `SELF_HOSTED_MODELS` is sent to `SELF_HOSTED_API_URL` without a key. Only the selected channel needs a key (or, for the self-hosted server, its URL). Each request uses that channel’s endpoint and key, without falling back to another channel. Saved results include the channel, actual model ID and API endpoint. For OpenRouter and self-hosted models, **Reasoning** turns thinking on with a token budget; on the self-hosted server it switches Qwen thinking through `chat_template_kwargs`. To set up your own GPU server and reach it through an SSH tunnel, see [SELF_HOSTED_VLM.md](SELF_HOSTED_VLM.md).

Use model IDs allowed by your key. Never put a real key in `.env.example`; `.env.local` is ignored by Git. Restart the backend after editing. The “API key configured” indicator checks only that a key is present, not that it is valid or has permission to use the selected model.

Restart the launcher after changing it. In a recording's **VLM Run** tab, choose the garment, step and context, then click **Run VLM**. Each target point is labelled by one request carrying the target frame plus context frames from the 0.1 s frame cache (generated automatically if missing). Results are saved to `workspace/vlm/<asset_id>/<run_id>.json` and shown next to the saved human annotation. Running sends frames to the API and is billed to the key's account.

### Batch VLM tasks

In **VLM Tasks → New batch task**, choose recordings from Data Library, select a model/channel, an explicit prompt version and inference mode, and assign each recording a shirt or jacket. Sliding-window mode also exposes prediction step and context; image width and request concurrency are saved with the task. Only available MP4s can be submitted. Create & run sends frames to the selected API and uses its credits.

The batch detail page shows a black overall progress bar, per-recording processing stage, status, errors, answer counts and result links. Up to two recordings share the existing processing queue; request concurrency applies within each recording. One failure does not stop the other recordings. Each finished child remains a normal VLM Run, available in its recording's history and comparison picker, with a link back to its batch. The recording also lists associated queued/running batches.

Batch manifests are stored in `workspace/vlm_batches/<batch_id>.json`; child jobs live in `workspace/app.db`, and inference results retain the existing `workspace/vlm/<asset_id>/<run_id>.json` location. These files remain local and ignored by Git. Refreshing or closing a browser does not stop the backend queue. Restarting the backend interrupts unfinished jobs; it does not automatically retry paid requests. Create a new batch for the recordings you want to retry.

### Prompt versions

The VLM prompt lives in the repository as `prompts/v1.json`, `prompts/v2.json`, …; `v1` is the prompt ported from the DM2350 pilot. In **Prompt Library**, open a version and choose **New version from …** to edit its context, phase definitions and guidance, with a live preview of the full prompt. The description of the frames and the JSON answer format are fixed, so every version uses the same labels and output. Saving writes a new file and never changes an existing one; **commit the new file** so teammates get it. VLM Run uses the newest version unless you pick one, and each run records the version, its hash and its wording, so results stay comparable. **Current main line (2026-12-18): prompt `v4` with mode `coarse_p1`** (Stage 1 overview of the whole recording, then a P1 search before the garment is placed; a Stage 1 P0 between two dressing phases takes the phase before it). Pick both explicitly: **Newest** is currently `v5`, which did not pass the Dev68 evaluation, and the default mode is two-stage. Check `prompt_hash = 8981b546f67c` in the run. **VLM Tasks** lists every run with its recording, prompt version, setup and how many targets were answered; click a run to open it in that recording's VLM Run tab. To compare runs with annotations, export them as CSV or JSON from **VLM Tasks** (ticked runs, or all shown) or from a run's **Export** in VLM Run. Each run becomes one file named `<video name>_<run id>`; several runs download as one zip. A file has one row per final phase segment (`phase`, `start_ms`, `end_ms`, `[start_ms,end_ms)`) with the run's model, endpoint, reasoning, prompt version and `source_hash`, using the same `video_id`, `source_hash` and phase columns as the annotation export so the two join directly. The VLM Run timeline supports comparing saved results for the same recording; aggregate Evaluation is planned.

## 2. Project directories

```text
aria-dev-workspace/
├── README.md                         Installation and first-use guide
├── .node-version                     Node.js version: 24
├── .gitignore                        Excludes research data, exports and secrets
├── app/
│   ├── README.md                     Detailed workflow and API/data contracts
│   ├── frontend/                     React + TypeScript + Vite interface
│   │   ├── src/                      Pages, annotation editor and API types
│   │   ├── package-lock.json          Locked frontend dependencies
│   │   ├── node_modules/             Generated by npm ci; local only
│   │   └── dist/                     Generated production build; local only
│   └── backend/                      FastAPI media and annotation service
│       ├── devworkspace/             Application code
│       ├── migrations/               SQLite schema migrations
│       ├── tests/                    Isolated backend tests
│       ├── requirements.lock         Locked Python dependencies
│       └── .venv/                    Local Python environment
├── prompts/                          Versioned VLM prompts (v1.json, v2.json, …)
├── scripts/
│   └── dev_workspace.py              Starts/stops the local services
├── outputs/                          Project plans and technical documentation
├── .superdesign/                     Design references; not needed to run the app
├── data/                             LOCAL ONLY: MP4 recordings for annotation
├── vrs/                              LOCAL ONLY: Aria VRS recordings to convert
├── workspace/                        LOCAL ONLY: database and generated data
└── exports/                          Optional local folder for downloaded exports
```

Directories marked local/generated are absent from a fresh clone. Keep the source repository separate from files shared through your laboratory's research-data storage.

## 3. Where to put recordings

Use either method:

- Copy **`.mp4`** files into the repository's `data/` directory, then open Data Library or click **Scan data/**.
- In Data Library, click **Add recordings**, select a destination folder and choose files. The app copies them into `data/`; it does not move the originals from their previous location.

Subdirectories are supported. For example:

```text
data/
├── development/
│   ├── recording_a.mp4
│   └── recording_b.mp4
└── test/
    └── recording_c.mp4
```

Folder names are for organization; participant-level train/development/test separation is a study decision and is not enforced automatically. Use **Metadata** to record the intended dataset split and trial information.

Only MP4 recordings belong in `data/`; Data Library ignores other files. Annotation always works on MP4s. Aria **VRS** recordings go in `vrs/` and are converted on the **VRS → MP4** page (below). Frames, annotation exports and playback proxies are saved elsewhere. The app rejects symbolic links and paths outside `data/` for managed file operations.

**File operations affect your local files:** confirmed deletion removes the actual source files from `data/`. The app preserves their historical index entries, saved annotations and frame caches, marking the recordings as missing. Scanning files does not generate frames or invoke a model.

### Filename metadata defaults

Adding/rescanning a folder and opening a recording's detail page fill empty study fields from exact names `Pxx_0N_YYYYMMDD_NNNNNN.mp4` or `Pxx_0N_NV_YYYYMMDD_NNNNNN.mp4`: two-digit participant ID, garment number 01–05 → G1–G5, and a six-digit trial ID (leading zeros preserved). The date must be valid; extra suffixes or five-digit trial IDs do not match. NV means `without vision`; otherwise the condition is `with vision`. Existing nonempty metadata is preserved. Changes are saved to the local database, without renaming or modifying recordings.

VLM runs use garment IDs `G1`–`G5` (pre-filled from Metadata when available, with manual override in VLM Run and VLM Batch) and expand them to short garment descriptions in the rendered prompt (`G1` → `button-up shirt`, `G2` → `zip-up jacket`, `G3` → `short-sleeve T-shirt`, `G4` → `tie-front cardigan`, `G5` → `belted coat`). Legacy `shirt`/`jacket` and `sighted`/`touch-only` metadata remain readable; the editor displays legacy conditions using the new wording.

## 4. Where generated data is saved

```text
workspace/
├── app.db                                   SQLite index, metadata and job status
├── app.db-wal / app.db-shm                   SQLite runtime files, when present
├── annotations/
│   └── <asset_id>/
│       └── draft.json                       Latest saved human annotation
├── frames/
│   └── <asset_id>/
│       └── <set_id>/
│           ├── frame_000000.jpg
│           ├── frame_000001.jpg
│           └── manifest.json                Source identity and timestamp mappings
├── vlm/
│   └── <asset_id>/
│       └── <run_id>.json                    VLM Run settings, per-target responses, merged phases
└── previews/
    └── <asset_id>/
        └── <source_hash>/
            └── preview.mp4                  On-demand browser playback proxy
└── exports/
    └── <name>/                              One folder per converted VRS
        └── manifest.json                    Options, VRS hash, time zero, size
```

`asset_id` is a local recording ID stored in `app.db`. `set_id` identifies an extraction configuration and source hash; frame caches are not named after the source video's filename.

| Action | Saved result |
| --- | --- |
| Scan or import recordings | Index and metadata in `workspace/app.db`; no frame extraction |
| Edit an annotation | Unsaved changes remain in the browser only |
| Click **Save** in Annotation | `workspace/annotations/<asset_id>/draft.json` |
| Click **Generate frames** | JPEGs and manifest in `workspace/frames/<asset_id>/<set_id>/` |
| Prepare a playback preview | Proxy in `workspace/previews/…` |
| Click **Convert** on VRS → MP4 | `data/<name>.mp4`, plus `workspace/exports/<name>/manifest.json` |
| Export CSV/JSON | Browser download; choose where to save it |

**Back up `data/` and the entire `workspace/` together.** Stop the app before making a simple file-copy backup. Do not delete `app.db` to reset a view: rescanning identical videos into a new database generates new asset IDs, so existing annotation/cache folders will not automatically reconnect. A single `draft.json` copied to another computer is not sufficient to associate it with a freshly scanned recording.

## 5. First-use workflow

1. Add a recording to `data/` and click **Scan data/**. Click its row to open the detail page.
2. In **Video & Annotation**, play or seek to an interior time, then choose **Add split point**. Editable boundaries snap to 0.1 seconds. Duplicate times do not create duplicate boundaries; video start/end cannot create additional segments.
3. Select `P0`–`P4` or `unclear` for each interval, then click **Save**. Drafts may contain unclassified intervals. Changes are restored from the latest saved draft when reopening a recording; unsaved changes are not written to disk. **Restore** is enabled only when the current annotation differs from its saved baseline (or the initial blank timeline). It discards current edits and reloads the latest saved annotation; without a saved annotation, it resets to one unlabeled interval with no split points. Restore does not change the saved file. If loading fails, current edits are retained.
4. Open **Frames & QC** and click **Generate frames**. The whole recording is sampled at `0.0, 0.1, 0.2, …` seconds, strictly before its end. Each sample selects the nearest original frame; duplicate selections share one JPEG. The manifest retains requested times, actual times and source indices. Progress is shown, and results are paginated at 24 frames per page.
5. Generate again with the same source/configuration to reuse an intact cache. Source changes are flagged so old results can be reviewed. Generating frames does not submit them to a VLM.

MP4 playback and extraction are verified. Start with an MP4 when checking a new installation.

### Convert VRS recordings to MP4

Copy Aria `.vrs` files into the repository's `vrs/` folder (created on first start, ignored by Git) and open **VRS → MP4** in the sidebar; `vrs/` in Data Library's Folders panel also jumps straight to it. Click **Convert** on a recording and confirm its export options in the dialog: they belong to that recording, and the next dialog starts from the previous choices. The MP4 is written to `data/<name>.mp4`, appears in Data Library and is annotated like any other MP4. The page never overwrites an existing MP4: to convert again, delete or rename the MP4 in Data Library first. Each converted row shows the options that produced it, read from its manifest.

- **Video:** always included. Every RGB frame keeps its real DEVICE_TIME spacing (10 fps for profile8, 30 fps for profile10).
- **Resolution:** original (2560 × 1920 for profile8, 2016 × 1512 for profile10) or 1920, 1280, 960 or 640 pixels wide, keeping 4:3. A recording is never upscaled.
- **Audio track:** all microphone channels mixed to mono, each sample placed at its capture time, with a fixed 30 dB gain followed by a limiter. Aria microphones record very quietly.
- **Eye gaze overlay:** a red circle drawn where the wearer is looking. The on-device gaze point is projected into the RGB image with the recording's camera calibration.
- **Hand tracking overlay:** each tracked hand's 21-point skeleton, left hand green and right hand blue, projected the same way. An untracked hand is not drawn.

Overlays are burned into the MP4's pixels; there is no separate data file. Each frame uses the gaze and hand samples (30 Hz) nearest to it, and draws nothing when none is within 50 ms or the gaze is marked invalid. Record **RGB overlay → annotated** in the recording's Metadata if the video should not be treated as clean footage. A recording without a requested stream (for example hand tracking under `profile8_ml_et`) fails with a message and writes nothing. A 21-second profile8 recording converts in about 30 seconds at 1280 px and about a minute at full size. The audio track contains participants' voices; share it only as your study's consent allows.

Earlier versions also indexed `.vrs` files in `data/`. Move them to `vrs/`; their old Data Library rows then show as missing.

## 6. Export annotations for teammates

- **One recording:** save changes, then choose **Annotation → Export → CSV / JSON**.
- **Several recordings:** choose **Data Library → Export annotations**. The dialog lists every annotated recording in all folders (independent of the library's filters), all ticked; untick any you do not want, then choose **CSV / JSON**. The selected recordings go into one file, one record per recording.
- Only saved drafts with at least one valid phase label are included. Partially labeled recordings retain their unclassified intervals: JSON uses `null`; CSV leaves the phase blank. The preview shows recording, interval and unclassified counts.
- Exports include relative video identifiers, source hashes, timing and annotation versions, allowing teammates to identify the matching source recordings. Changed/missing sources are flagged. They do not include video, frames, study metadata or absolute machine paths; exported filenames/content are not automatically anonymized.

Downloads go to the browser's configured download location or a location chosen in its save dialog. The app does **not** automatically write exports into the project. If saving inside the project, use `exports/`; that directory and generated `annotations_*.csv`/`annotations_*.json` filenames are ignored by Git.

Source recordings and exported labels are shared separately from Git. Copying an export into `data/` does not import it; use **Data Library → Import annotations** instead (below). The older pilot CSV migration utility is documented in [app/README.md](app/README.md).

### Import annotations from teammates

Choose **Data Library → Import annotations** and select a CSV or JSON file produced by Export annotations. Each record is matched to a recording in your `data/` by its source hash, so the video must be the same file but may have another name or folder. A preview lists every record before anything is written:

| Result | Meaning |
| --- | --- |
| Will import | The recording has no saved annotation yet; it is imported. |
| Differs from local | You already saved a different annotation. It is kept unless you tick **Overwrite**. |
| Already the same | Nothing to do. |
| No matching video | No local recording has this content. Add the video to `data/` and scan. |
| Ambiguous | Several identical copies exist and none has the exported filename. |
| Invalid | Duration, labels or intervals do not match the local recording. |

Imported annotations are saved as new local revisions. If annotations change between preview and import, the import is refused and must be previewed again.

The whole selected batch is checked before writing. Import backups and a recovery journal are saved under `workspace/annotation_imports/`. A failed write restores the affected drafts; a process interrupted before the commit marker is rolled back on backend startup. These local backups are private research data and remain outside Git.

### VLM failure handling

Responses must contain exactly `label` (P0–P4 or unclear) and a nonblank string `reason` of at most 2,000 characters. Invalid responses get one format retry and are recorded as `invalid_output` if still invalid; they never become unclear automatically. Each target retains its response attempts, raw output and error.

Runs are saved even when no prediction is valid. VLM Tasks and recording details show `completed`, `partially completed` or `failed`; the result view exposes response details. A failed run keeps its run ID in the processing job, so it remains accessible from history. Preparation errors before requests begin remain job errors. Retries may make more requests than the target count shown before starting.

## 7. Build without the frontend development server

After installing dependencies:

```sh
fnm exec --using 24 npm run build --prefix app/frontend
python3 scripts/dev_workspace.py --production
```

Open **<http://127.0.0.1:8000>**. Stop the development services first if port 8000 is occupied. Rebuild the frontend and restart the server after changing the source.

## 8. Common setup issues

| Symptom | Check |
| --- | --- |
| No recordings appear | Put MP4 files under this checkout's `data/`, then scan; convert VRS files on **VRS → MP4**. Check folder/search filters. |
| `ffmpeg` / `ffprobe` is missing | Install FFmpeg and ensure both commands are on PATH. |
| Backend environment is missing | Create `app/backend/.venv` using Python 3.12 and install `requirements.lock`. |
| fnm cannot find Node 24 | Run `fnm install 24`. |
| Port 5173 or 8000 is already in use | Use the already-running instance, or stop its original terminal with Ctrl+C before restarting. |
| Aria dependency installation fails | Check Python is 3.12 and use a supported platform with a matching Project Aria Tools wheel; another Python version may not have a compatible wheel. |
| A recording cannot play | Read its media error; try **Prepare preview** if available. |
| Annotation export is disabled | Save edits first. A draft without any phase labels is not an annotated recording for export. |

The backend health endpoint is <http://127.0.0.1:8000/api/health>. It should report `status: "ok"`, `ffmpeg: true` and `ffprobe: true`.

## More details

- [Application workflow, API/data contracts and validation commands](app/README.md)
- [Development scope and checklist](outputs/data_library_development_checklist_zh.md)
- [Workbench plan](outputs/local_vlm_analysis_workbench_plan_zh.md)

The services bind to `127.0.0.1` for local use. Run one backend process: media jobs use an in-process queue with persistent statuses, not a distributed worker service. Keep recordings, generated data, annotations, local environments and secrets out of source control.
