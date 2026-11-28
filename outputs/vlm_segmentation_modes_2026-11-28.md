# VLM Temporal Segmentation Modes: Sliding Window vs. Two-Stage (0.1 s)

Updated: 28 November 2026

This document describes the two Vision-Language Model (VLM) execution modes implemented in `app/backend/devworkspace/vlm.py` for temporal dressing-phase segmentation on egocentric Project Aria recordings.

---

## 1. Shared Foundation

Both modes operate on the same underlying media cache, label taxonomy, and versioned prompt library so their outputs remain directly comparable:

- **Shared `0.1 s` frame cache (`frame_sets.py`)**: Every recording is decoded once via FFmpeg onto a `100 ms` (`10 fps`) grid at `1280 px` max width, matching the native `10 fps` RGB rate of Project Aria recordings while preserving exact source presentation timestamps (`actual_ms`).
- **Label set**: `P0` (No garment action), `P1` (Acquire garment), `P2` (Orient garment), `P3` (Position garment), `P4` (Adjust / fasten garment), and `unclear`.
- **Versioned prompts (`prompts/v*.json`)**: Both modes read the same `context`, `phases`, and `guidance` fields from the selected prompt version and record `prompt_id`, `prompt_hash`, and prompt text in the saved run JSON (`workspace/vlm/<asset_id>/<run_id>.json`).
- **Validation and retry**: Every VLM call enforces `temperature = 0` and strict Pydantic JSON validation; if a response fails schema validation, the backend retries once with the validation error appended before marking that request `invalid_output`.

---

## 2. Mode 1: Sliding Window (`mode: "slide"`)

### Mechanism

Ported from the DM2350 pilot baseline, the sliding-window mode treats temporal segmentation as independent point-wise classification over fixed-width time cells:

1. **Grid partitioning**: The recording duration $D$ is divided into contiguous cells $[s_i, e_i)$ of length `step_ms` (`0.5 s`, `1.0 s`, or `2.0 s`).
2. **Target and context sampling**: For each cell, the `0.1 s` cached frame nearest the cell center (ties rounded up) is marked `[TARGET]`. Up to $k = \lfloor \text{context\_ms} / \text{step\_ms} \rfloor$ context frames are attached on each side at `step_ms` intervals (dropping out-of-range timestamps near the start and end of the recording).
3. **Independent inference**: Each cell triggers one stateless VLM request (executed concurrently across worker threads) returning `{"label": "...", "reason": "..."}` for the `[TARGET]` frame only.
4. **Interval merging**: Each cell $[s_i, e_i)$ inherits its target's predicted label, and adjacent cells with identical labels are merged into contiguous phase intervals.

### Cost Profile

For a recording of duration $D$:

- **API requests**: $\lceil D / \text{step\_ms} \rceil$ (e.g., `60` requests for a `30 s` clip at `step = 0.5 s`).
- **Frames sent per request**: up to $1 + 2 \lfloor \text{context\_ms} / \text{step\_ms} \rfloor$ at `640 px` max width (e.g., `9` frames per request when `step = 0.5 s` and `context = ±2.0 s`, totaling ~`540` transmitted images across `60` requests).

### Strengths and Limitations

- **Strengths**:
  - Bounded visual token count per request regardless of total recording duration.
  - Stateless requests never propagate an early mistake to later windows.
  - Approximates a local-context regime relevant to bounded-buffer or streaming baselines.
- **Limitations**:
  - **Heavy frame redundancy**: Neighboring windows overlap in most of their frames (e.g., 8 of 9 frames shared between adjacent `0.5 s` steps), multiplying token cost.
  - **Temporal flickering**: Because each cell is predicted without knowledge of neighboring predictions or global task progress, visually similar hand postures (such as unfolding fabric in `P2` vs. adjusting fabric in `P4`) frequently produce short, physically implausible oscillations (`P2 → P4 → P2`).
  - **Resolution–cost coupling**: Reaching `0.1 s` boundary resolution in sliding-window mode would require `step_ms = 100` (`300` requests for a `30 s` recording).

---

## 3. Mode 2: Two-Stage Coarse-to-Fine (`mode: "two_stage"`)

### Mechanism

The two-stage mode decouples **global sequence understanding** from **fine-grained boundary localization**:

#### Stage 1: Global Coarse Segmentation (~`1 fps`)

1. **Full-recording sampling**: Frames are sampled uniformly across the entire recording on the `0.1 s` grid:
   - `1.0 s` (`1 fps`) for standard recordings up to `60 s`;
   - Automatically scaled up in `0.1 s` increments for recordings longer than `60 s` so Stage 1 never exceeds `60` frames;
   - `0.2 s` (`5 fps`) for very short clips (`≤ 3.0 s`).
2. **Single global request**: All coarse frames (resized to `≤ 512 px` width, each preceded by its timestamp `t=X.Xs`) are sent in one request. The VLM segments `[0.0, D]` into ordered, contiguous phases `[{"label", "start_s", "end_s", "reason"}, ...]`.
3. **Normalization**: Any adjacent coarse segments carrying the same label are merged before Stage 2, yielding $M$ coarse segments and $M - 1$ transition boundaries.

#### Stage 2: High-Rate Boundary Refinement (`0.1 s` / `10 fps`)

1. **Dense local window**: Around each coarse transition $b_j$ (`from_label → to_label` near `approx_ms`), the backend extracts **all consecutive `0.1 s` cached frames** within `±1.2 s` (`[approx_ms - 1200, approx_ms + 1200]`, up to `25` frames at `640 px` width).
2. **Focused onset query**: One concurrent VLM request per boundary asks for `transition_s` — the exact `0.1 s` timestamp of the **first frame** where `to_label` begins — together with a one-sentence visual cue.
3. **Monotonic assembly and fallback**:
   - Each refined timestamp is snapped to the `0.1 s` grid, clamped to its candidate window, and constrained so boundaries remain strictly monotonic across the recording.
   - If Stage 1 fails, the run is marked `failed`. If Stage 1 succeeds and an individual Stage 2 boundary request fails, that boundary falls back to Stage 1's coarse `approx_ms` and the run status becomes `partially_completed`.

### Cost Profile

For a recording with $M$ distinct phase intervals (typically $M \in [5, 9]$ for a single dressing trial):

- **API requests**: $1 + (M - 1) = M$ total requests (`1` global overview + $M - 1$ boundary refinements).
- **Frames sent**: $\le 60$ coarse frames in Stage 1 plus ~`25` frames per transition in Stage 2 (typically `150–220` images total, with zero overlap outside transition windows).

### Strengths and Limitations

- **Strengths**:
  - **Global temporal coherence**: Seeing the entire trial from start to finish prevents mid-trial phase reversals and eliminates single-step flickering.
  - **Visual `0.1 s` boundary accuracy**: Boundary timestamps come from inspecting actual consecutive `10 fps` frames around each transition rather than interpolating between sparse samples.
  - **5–10× lower request count**: Scales with the number of phase transitions rather than total duration divided by `0.1 s`.
- **Limitations**:
  - **Offline only**: Requires the full recording upfront and cannot run causally on live video streams.
  - **Stage 1 recall dependency**: If Stage 1 completely omits a very brief sub-second phase, Stage 2 will not create a new segment for it; likewise, if a Stage 1 coarse boundary is off by more than `±1.2 s`, Stage 2 is bounded by the `±1.2 s` refinement window.

---

## 4. Side-by-Side Comparison

| Dimension | Sliding Window (`slide`) | Two-Stage (`two_stage`) |
| --- | --- | --- |
| **Temporal context** | Local window only (`±context_ms`) | Full recording (Stage 1) + local `±1.2 s` window (Stage 2) |
| **Boundary resolution** | `step_ms` (`0.5 s`, `1.0 s`, or `2.0 s`) | `0.1 s` (`100 ms` / `10 fps`) |
| **Request count (`35.5 s` clip)** | `71` requests (`step = 0.5 s`) | `8` requests (`1` coarse + `7` boundaries) |
| **Measured latency (`qwen3-vl-plus`)** | `48.3 s` | `29.4 s` (`15.8 s` Stage 1 + `10.2 s` Stage 2) |
| **Temporal stability** | Prone to local `P2 ↔ P4` / `P3 ↔ P4` flicker | Globally ordered, contiguous segments |
| **Streaming / online applicability** | Adaptable to fixed-lag streaming | Offline full-recording analysis only |
| **Failure isolation** | Per-cell (`partially_completed` if some cells fail) | Stage 1 required; Stage 2 falls back per boundary to coarse timestamp |

### Pilot Observation on `unknown_20261127_111719.mp4` (`35.5 s`, `shirt`, `qwen3-vl-plus`, prompt `v1`)

- **Sliding window (`step = 0.5 s`, `context = ±2.0 s`)**: Issued `71` requests in `48.3 s` and produced `14` intervals (`P0 → P1 → P2 → P4 → P2 → P4 → P2 → P3 → P4 → P3 → P4 → P3 → P4 → P0`), including false `P4` spikes during early garment unfolding (`4.0–4.5 s`, `6.5–7.0 s`) before the shirt had reached the mannequin, and `P3` spikes during a brief hands-off pause (`26.5–28.5 s`).
- **Two-stage (`1 fps` coarse + `10 fps` boundary refinement)**: Issued `8` requests in `29.4 s` and produced `8` intervals at `0.1 s` precision (`P0 0.0–1.5 s → P1 1.5–5.5 s → P2 5.5–11.2 s → P3 11.2–14.5 s → P4 14.5–24.7 s → P0 24.7–28.0 s → P4 28.0–32.6 s → P0 32.6–35.5 s`), removing pre-placement `P4` flickers and recovering the hands-off pause at `24.7–28.0 s`.

---

## 5. Practical Guidance

- **Use `Two-stage (0.1 s)`** as the default for offline recording review, pre-annotation, prompt iteration on phase definitions and onset criteria, and `0.1 s`-level comparison against human timeline annotations.
- **Use `Sliding window`** as a controlled baseline when replicating the DM2350 pilot protocol or evaluating how models behave under strictly local temporal windows without full-trial context.
