<div align="center">

# Aria Dev Workspace

**A local-first workbench for reviewing Project Aria recordings, annotating dressing phases, extracting timestamped frames, and running VLM phase segmentation experiments.**

<p>
  <strong>English</strong>
  &nbsp;·&nbsp;
  <a href="README.zh-CN.md">简体中文</a>
</p>

[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Node.js 24](https://img.shields.io/badge/Node.js-24-339933?style=flat-square&logo=nodedotjs&logoColor=white)](https://nodejs.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React 19](https://img.shields.io/badge/React-19%20%2B%20Vite-61DAFB?style=flat-square&logo=react&logoColor=111111)](https://react.dev/)
[![Local First](https://img.shields.io/badge/Storage-Local%20Only-1F2937?style=flat-square)](#project-structure--local-storage)

<p>
  <a href="#quick-start">Quick Start</a>
  &nbsp;·&nbsp;
  <a href="#workflows">Workflows</a>
  &nbsp;·&nbsp;
  <a href="#vlm-configuration">VLM Setup</a>
  &nbsp;·&nbsp;
  <a href="SELF_HOSTED_VLM.md">Self-Hosted vLLM</a>
  &nbsp;·&nbsp;
  <a href="AGENTS.md">Dev/Test Runbook</a>
  &nbsp;·&nbsp;
  <a href="app/README.md">API &amp; Contracts</a>
</p>

</div>

> [!IMPORTANT]
> **All MP4 recordings sent to third-party APIs (AIHubMix, OpenRouter, Vercel AI Gateway, or any other hosted provider) come from the pilot study.** To protect participants' privacy and comply with data privacy requirements, inference on formal study recordings runs on GPUs in the KTH compute cluster, keeping all formal data strictly local.

---

## Table of Contents

- [Overview](#overview)
- [Quick Start](#quick-start)
  - [Prerequisites](#prerequisites)
  - [Install & Launch (Development)](#install--launch-development)
  - [Production Build (Single Server)](#production-build-single-server)
  - [VLM Configuration](#vlm-configuration)
- [Workflows](#workflows)
  - [1. Add Recordings & Metadata](#1-add-recordings--metadata)
  - [2. Convert Aria VRS → MP4](#2-convert-aria-vrs--mp4)
  - [3. Annotate & Extract Frames](#3-annotate--extract-frames)
  - [4. Run VLM Inference, Batches & Prompts](#4-run-vlm-inference-batches--prompts)
  - [5. Export, Import & Compare](#5-export-import--compare)
- [Project Structure & Local Storage](#project-structure--local-storage)
- [Troubleshooting](#troubleshooting)
- [Additional Documentation](#additional-documentation)

---

## Overview

Each teammate runs their own local instance bound to `127.0.0.1`. Research recordings, extracted frames, annotations, SQLite databases, and API credentials stay local and are excluded from Git. No local GPU is required to run the app—VLM inference targets either a configured API provider or a self-hosted vLLM server.

| Module | What it does |
| --- | --- |
| **Data Library** | Index, filter, inspect, and manage local MP4 recordings under `data/`, plus bulk annotation export/import. |
| **Recording Detail** | Synchronized MP4 playback, 0.1 s timeline phase annotation (`P0`–`P4` / `unclear`), full-video frame extraction & QC, study metadata editing, and single-recording **VLM Run**. |
| **VRS → MP4** | Convert Project Aria `.vrs` files from `vrs/` into MP4s with selectable resolution, optional mono audio, and projected eye-gaze / 21-point hand-tracking overlays. |
| **Prompt Library** | Manage immutable, versioned VLM prompts (`prompts/v1.json`, `v2.json`, …) with live rendered previews and prompt hashes. |
| **VLM Tasks** | Browse all single and batch VLM runs across recordings, launch **Batch VLM tasks** with shared settings, monitor progress, and export phase segments as CSV/JSON. |
| **Compare** | Side-by-side comparison of human annotations and/or VLM runs (from local workspace or exported files) with saved comparison history. |

---

## Quick Start

### Prerequisites

The verified environment is **macOS with Python 3.12, Node.js 24, and FFmpeg/ffprobe**. A Windows PowerShell launcher (`start.cmd` / `scripts/dev_workspace.ps1`) is also included, though macOS is the primary verified platform.

On macOS, install any missing prerequisites via Homebrew:

```sh
brew install python@3.12 ffmpeg fnm
fnm install 24
```

### Install & Launch (Development)

Clone the repository and run all commands from the repository root:

```sh
git clone git@github.com:CallMeSaltyF1sh/aria-dev-workspace.git
cd aria-dev-workspace
```

1. **Set up the Python backend environment:**

   ```sh
   python3.12 -m venv app/backend/.venv
   app/backend/.venv/bin/python -m pip install -r app/backend/requirements.lock
   ```

2. **Install frontend dependencies:**

   ```sh
   fnm exec --using 24 npm ci --prefix app/frontend
   ```

   *(If Node 24 is installed without `fnm`, run `npm ci --prefix app/frontend` directly.)*

3. **Start both services:**

   ```sh
   python3 scripts/dev_workspace.py
   ```

   *(On Windows, double-click `start.cmd` or run `powershell -ExecutionPolicy Bypass -File scripts\dev_workspace.ps1`.)*

Open **<http://127.0.0.1:5173>** in your browser. Press **Ctrl+C** in the terminal to stop both services.

- The launcher runs the FastAPI backend on `127.0.0.1:8000`, applies SQLite migrations automatically, and creates `data/` and `workspace/` on first start.
- An empty Data Library on first launch is expected—add recordings as described in [Add Recordings & Metadata](#1-add-recordings--metadata).
- Always run a single backend process: media jobs use an in-process queue with persistent SQLite status, not a distributed worker.

### Production Build (Single Server)

To serve the compiled frontend directly from the FastAPI backend without Vite:

```sh
fnm exec --using 24 npm run build --prefix app/frontend
python3 scripts/dev_workspace.py --production
```

Open **<http://127.0.0.1:8000>**. Stop the development services first if port 8000 is occupied, and rebuild after frontend source changes.

### VLM Configuration

VLM Run and Batch tasks support **AIHubMix**, **Vercel AI Gateway**, **OpenRouter**, and a **self-hosted vLLM server**. Credentials and model lists are read from `.env.local` in the repository root (ignored by Git) when the backend starts:

```sh
test -e .env.local || cp .env.example .env.local
```

Edit `.env.local` without removing any keys already present:

```dotenv
AIHUBMIX_API_KEY=your_aihubmix_key_here
AI_GATEWAY_API_KEY=your_vercel_gateway_key_here
VLM_MODELS=qwen3-vl-plus
VLM_API_URL=https://aihubmix.com/v1/chat/completions

# Optional: OpenRouter alongside AIHubMix
OPENROUTER_API_KEY=your_openrouter_key_here
OPENROUTER_MODELS=qwen/qwen3.5-9b

# Optional: Self-hosted vLLM server (no API key, e.g. over SSH tunnel)
SELF_HOSTED_API_URL=http://127.0.0.1:18000/v1/chat/completions
SELF_HOSTED_MODELS=Qwen/Qwen3.5-27B
```

- The model picker groups options by API channel and routes each request strictly to that channel's endpoint and key, with no silent fallback.
- Vercel AI Gateway offers `alibaba/qwen3.8-27b`; AIHubMix options come from `VLM_MODELS`; models listed only in `OPENROUTER_MODELS` or `SELF_HOSTED_MODELS` route to their respective endpoints.
- For OpenRouter and self-hosted models, the **Reasoning** toggle controls thinking (`chat_template_kwargs` on self-hosted Qwen).
- Restart the launcher after editing `.env.local`. Never commit real keys to `.env.example`.
- The "API key configured" indicator only checks that a key is present, not that it is valid or authorized for the chosen model.
- For GPU server setup and SSH tunneling, see **[SELF_HOSTED_VLM.md](SELF_HOSTED_VLM.md)**.

---

## Workflows

### 1. Add Recordings & Metadata

Add MP4 recordings using either method:

- Copy `.mp4` files into `data/` (subdirectories like `data/dev_set/` or `data/heldout_test_set/` are supported), then click **Scan data/** in the Data Library.
- Click **Add recordings** in the Data Library to copy files into a chosen subfolder under `data/` (originals are not moved).

> [!WARNING]
> **File deletions are real:** confirming deletion in the UI removes the source file from `data/`. Historical index rows, annotations, and frame caches are preserved and marked as missing. Symbolic links and paths outside `data/` are rejected.

**Automatic filename metadata defaults:** scanning or opening a recording fills empty study fields from filenames matching `Pxx_0N_YYYYMMDD_NNNNNN.mp4` or `Pxx_0N_NV_YYYYMMDD_NNNNNN.mp4` (two-digit participant ID, garment `01`–`05` → `G1`–`G5`, valid date, six-digit trial ID; `NV` sets condition to `without vision`, otherwise `with vision`). Existing non-empty metadata is preserved and source files are never renamed.

| Garment ID | Rendered prompt description |
| --- | --- |
| `G1` | `button-up shirt` |
| `G2` | `zip-up jacket` |
| `G3` | `short-sleeve T-shirt` |
| `G4` | `tie-front cardigan` |
| `G5` | `belted coat` |

*(Legacy `shirt`/`jacket` and `sighted`/`touch-only` metadata remain readable.)*

### 2. Convert Aria VRS → MP4

Place Aria `.vrs` files in `vrs/` and open **VRS → MP4** in the sidebar. Click **Convert** to configure export options per recording; converted MP4s are written to `data/<name>.mp4` and indexed automatically. Existing MP4s are never overwritten—delete or rename the target in Data Library first to re-convert.

- **Video:** preserves real `DEVICE_TIME` spacing (10 fps for `profile8`, 30 fps for `profile10`).
- **Resolution:** original (`2560×1920` for `profile8`, `2016×1512` for `profile10`) or `1920`, `1280`, `960`, or `640` px wide (4:3, never upscaled).
- **Audio:** mixes all microphone channels to mono with +30 dB gain and a limiter. *(Contains participant voices—share only under study consent.)*
- **Overlays (burned into pixels):** optional **eye gaze** (red circle) and **hand tracking** (21-point skeleton: left green, right blue), projected via camera calibration using the nearest 30 Hz sample within 50 ms. Mark **RGB overlay → annotated** in Metadata if the output should not be treated as clean footage.

A 21-second `profile8` recording converts in ~30 s at 1280 px and ~1 min at full resolution. Requesting a stream absent from the recording (e.g., hand tracking in `profile8_ml_et`) fails cleanly without writing a file.

### 3. Annotate & Extract Frames

1. Open a recording from **Data Library** → **Video & Annotation**.
2. Seek to an interior timestamp and click **Add split point** (boundaries snap to 0.1 s; duplicates and video start/end are ignored).
3. Assign `P0`–`P4` or `unclear` to each interval, then click **Save**. Unsaved edits stay in the browser until saved; **Restore** reverts to the latest saved draft (or a blank timeline if unsaved).
4. Open **Frames & QC** and click **Generate frames** to sample the full recording at `0.0, 0.1, 0.2, …` s (strictly before end). Nearest original frames are deduplicated on disk, paginated at 24 frames/page, and cached by source hash + extraction config. Source changes are flagged automatically.

### 4. Run VLM Inference, Batches & Prompts

- **Single recording (**`VLM Run`**):** pick a model/channel, prompt version, inference mode (`two_stage`, `coarse_p1`, `coarse_tiles`, or sliding window), and garment (`G1`–`G5`). Frames are drawn from the 0.1 s cache (auto-generated if missing). Results are saved to `workspace/vlm/<asset_id>/<run_id>.json` alongside the human annotation.
- **Batch tasks (**`VLM Tasks → New batch task`**):** run multiple recordings with shared model, prompt, mode, image width, and per-recording request concurrency. Up to two recordings share the processing queue; one failure does not halt others. Closing or refreshing the browser does not interrupt the queue, whereas restarting the backend interrupts unfinished jobs without auto-retrying paid calls.
- **Versioned prompts (**`Prompt Library`**):** prompts live in `prompts/v1.json`, `v2.json`, … (`v1` is ported from the DM2350 pilot). Creating a new version writes a new file and never modifies existing ones—**commit new prompt files** so teammates share identical wording and hashes.

> [!NOTE]
> **Frozen Dev/Test main line:** prompt **`v4`** (`prompt_hash = 8981b546f67c`) + mode **`coarse_p1`** + **`Qwen/Qwen3.5-27B`** (bf16, reasoning off, 640 px, concurrency 8). Select these explicitly—the UI defaults to prompt `v5` (which did not pass Dev68) and mode `two_stage`. See **[AGENTS.md](AGENTS.md)** for the full frozen Dev/Test run protocol.

<details>
<summary><strong>VLM output validation &amp; failure handling details</strong></summary>

- Every model response must contain exactly `label` (`P0`–`P4` or `unclear`) and a non-blank `reason` (≤ 2,000 chars).
- Invalid responses receive one format retry; if still invalid, they are recorded as `invalid_output` (never coerced to `unclear`). Each target preserves raw outputs, attempts, and errors.
- Runs are saved even if zero predictions are valid (`completed`, `partially completed`, or `failed`), and failed runs retain their run ID in history. Preparation errors prior to inference remain job errors.

</details>

### 5. Export, Import & Compare

- **Export annotations:** export a single recording from **Annotation → Export → CSV / JSON**, or multiple recordings at once from **Data Library → Export annotations**. Only saved drafts with at least one valid phase label are included; unclassified intervals export as `null` (JSON) or blank (CSV). Exports include relative `video_id`, `source_hash`, timing, and versions—never raw media or absolute paths.
- **Export VLM runs:** export ticked or visible runs from **VLM Tasks** (or a single run from **VLM Run**) as CSV/JSON (multiple runs download as a `.zip`). Columns (`video_id`, `source_hash`, `phase`, `start_ms`, `end_ms`, model, endpoint, reasoning, prompt version) join directly with annotation exports.
- **Import teammate annotations:** choose **Data Library → Import annotations** and upload an exported CSV/JSON. Records match local recordings by `source_hash` (independent of filename/folder) and preview every item before writing, with transactional backups and rollback under `workspace/annotation_imports/`.
- **Compare:** open **Compare** in the sidebar to inspect and save side-by-side comparisons across human annotations and VLM runs.

<details>
<summary><strong>Annotation import preview statuses</strong></summary>

| Status | Meaning |
| --- | --- |
| **Will import** | Recording has no saved annotation yet; will be imported. |
| **Differs from local** | A different local annotation exists; kept unless **Overwrite** is ticked. |
| **Already the same** | Local annotation already matches; no write needed. |
| **No matching video** | No local recording matches `source_hash`; add the video to `data/` and scan. |
| **Ambiguous** | Multiple identical copies exist and none matches the exported filename. |
| **Invalid** | Duration, labels, or intervals do not match the local recording. |

</details>

---

## Project Structure & Local Storage

```text
aria-dev-workspace/
├── README.md                  # Project overview, setup, and workflows (English)
├── README.zh-CN.md            # Project overview, setup, and workflows (简体中文)
├── AGENTS.md                  # Frozen Dev/Test VLM evaluation runbook
├── SELF_HOSTED_VLM.md         # Self-hosted vLLM GPU server & SSH tunnel guide
├── .env.example               # Template for local API keys and model lists
├── .node-version              # Node.js version (24)
├── start.cmd                  # Windows double-click launcher
├── app/
│   ├── README.md              # Detailed workflow, API/data contracts, validation
│   ├── frontend/              # React 19 + TypeScript + Vite UI
│   │   ├── src/               # Pages, annotation editor, compare view, API types
│   │   └── package-lock.json  # Locked frontend dependencies
│   └── backend/               # FastAPI media, annotation, and VLM service
│       ├── devworkspace/      # Application code
│       ├── migrations/        # SQLite schema migrations
│       ├── tests/             # Isolated backend tests
│       └── requirements.lock  # Locked Python dependencies
├── prompts/                   # Immutable versioned VLM prompts (v1.json … v5.json)
├── scripts/
│   ├── dev_workspace.py       # macOS/POSIX launcher (dev & production modes)
│   └── dev_workspace.ps1      # Windows PowerShell launcher
├── outputs/                   # Project plans, evaluations, and technical reports
├── data/                      # LOCAL ONLY (gitignored): MP4 recordings
├── vrs/                       # LOCAL ONLY (gitignored): Aria VRS recordings
├── workspace/                 # LOCAL ONLY (gitignored): SQLite DB & generated artifacts
└── exports/                   # LOCAL ONLY (gitignored): optional folder for downloads
```

<details>
<summary><strong>Local <code>workspace/</code> layout &amp; action-to-disk mapping</strong></summary>

```text
workspace/
├── app.db / app.db-wal / app.db-shm         # SQLite index, metadata, and job status
├── annotations/<asset_id>/draft.json        # Latest saved human annotation
├── annotation_imports/                      # Transactional import backups & recovery journal
├── frames/<asset_id>/<set_id>/              # 0.1 s JPEG frames + manifest.json
├── vlm/<asset_id>/<run_id>.json             # VLM run settings, responses, merged phases
├── vlm_batches/<batch_id>.json              # Batch VLM manifests
├── previews/<asset_id>/<source_hash>/       # On-demand browser playback proxy (preview.mp4)
└── exports/<name>/manifest.json             # VRS → MP4 conversion manifests
```

| Action | Saved result |
| --- | --- |
| Scan or import recordings | Index & metadata in `workspace/app.db` (no frame extraction) |
| Edit annotation (unsaved) | Browser memory only |
| Click **Save** in Annotation | `workspace/annotations/<asset_id>/draft.json` |
| Click **Generate frames** | JPEGs + `manifest.json` in `workspace/frames/<asset_id>/<set_id>/` |
| Prepare playback preview | Proxy in `workspace/previews/<asset_id>/<source_hash>/preview.mp4` |
| Click **Convert** on VRS → MP4 | `data/<name>.mp4` + `workspace/exports/<name>/manifest.json` |
| Export CSV / JSON | Browser download (save anywhere, e.g. `exports/`) |

</details>

> [!CAUTION]
> **Back up `data/` and the entire `workspace/` directory together** (after stopping the app). Do **not** delete `workspace/app.db` to reset a view: rescanning identical videos into a new database assigns new `asset_id`s, disconnecting existing annotation and frame-cache folders.

---

## Troubleshooting

Verify the backend is healthy at **<http://127.0.0.1:8000/api/health>** — it should return `status: "ok"`, `ffmpeg: true`, and `ffprobe: true`.

| Symptom | What to check |
| --- | --- |
| No recordings appear | Place `.mp4` files in `data/` and click **Scan data/** (convert `.vrs` files on **VRS → MP4**). Check active folder/search filters. |
| `ffmpeg` / `ffprobe` missing | Install FFmpeg and ensure both binaries are on `PATH`. |
| Backend environment missing | Create `app/backend/.venv` with Python 3.12 and install `app/backend/requirements.lock`. |
| `fnm` cannot find Node 24 | Run `fnm install 24`. |
| Port `5173` or `8000` in use | Reuse the running instance, or stop its terminal with `Ctrl+C` before restarting. |
| Aria dependency install fails | Verify Python is `3.12` on a platform with a compatible `projectaria-tools` wheel. |
| Recording cannot play | Check the media error message and try **Prepare preview** if offered. |
| Annotation export disabled | Save your edits first; drafts with no phase labels are not eligible for export. |

---

## Additional Documentation

- **[app/README.md](app/README.md)** — Detailed application workflows, API/data contracts, pilot CSV migration utility, and validation commands
- **[SELF_HOSTED_VLM.md](SELF_HOSTED_VLM.md)** — Running Qwen3.5 VLM servers on KTH / GPU clusters via vLLM and SSH tunnels
- **[AGENTS.md](AGENTS.md)** — Frozen Dev68 and Held-Out Test100 VLM evaluation settings and checklist
- **[outputs/kth_qwen35_9b_168_report_2026-12-10.md](outputs/kth_qwen35_9b_168_report_2026-12-10.md)** — Qwen3.5-9B 168-video analysis report
- **[outputs/data_library_development_checklist_zh.md](outputs/data_library_development_checklist_zh.md)** — Development scope and checklist
- **[outputs/local_vlm_analysis_workbench_plan_zh.md](outputs/local_vlm_analysis_workbench_plan_zh.md)** — Workbench architecture and plan
