# Compare diff review notes — export contract v1

Review notes are human observations about disagreements. They never update the source annotation labels, prompts, model configuration, or agreement metrics.

## Workflow and local storage

1. In a recording's **Diff review** table, click a row to seek to its start, then **Add note**.
2. Choose an issue type and assessment, optionally write a comment and enter a reviewer, and click **Apply note**.
3. Use the page header **Save** to update the current comparison or save a new one. Notes participate in unsaved-change detection and are stored inside `review_notes` in `workspace/comparisons/<comparison_id>.json`. This directory is private and ignored by Git.
The **Save** button beside Diff review export updates only the current video's review notes in the existing comparison snapshot. The saved snapshot must already contain both source references for this video; otherwise save the overall comparison first. Other videos' staged notes stay unsaved.

4. The page header **Export notes** downloads notes across all recordings. The **Diff review** header's **Export notes** downloads only the current video's notes, matched by content hash, A/B filenames and run IDs, with a filename `<video-basename>-compare_notes.json` or `.csv`. Both include unsaved edits and stale anchors within their scope. Exporting does not save the comparison. JSON/CSV are review exports; they are not annotation files for the annotation importer.

Older saved comparisons without `review_notes` open with an empty list. **New comparison** starts with no notes. **All review notes** supports inspecting, editing, deleting, and jumping to notes across recordings. One editable note is shown per diff interval in the UI.

## Anchor identity and stale notes

A note captures video content hash, A/B filenames and run IDs, exact start/end times, and the two differing phases. Its source metadata and names are captured when the note is created. Renaming a current source does not rewrite provenance on older notes.

`anchor_status` is recomputed at export:

- `current`: both source references still exist and the exact disagreement interval/phases remain present.
- `stale`: a referenced source, run, boundary, or phase changed. The note is preserved with its original provenance. Do not mix stale notes into counts for the current inputs without reviewing them.

The selected recording restricts only the Diff review export; table pagination never restricts either export. An unreviewed disagreement has no exported note; note counts are **not** the total number of disagreements or an error-rate denominator.

## JSON

UTF-8; `schema_version = 1`, `kind = "comparison_diff_review_export"`.

Top-level keys:

| Field | Meaning |
| --- | --- |
| `exported_at` | ISO 8601 timestamp with timezone |
| `comparison_id` | Local comparison UUID, or `null` for an unsaved new comparison |
| `comparison_name` | Saved name, or a name derived from the two sources for a new comparison |
| `scope` | `all_current_view_notes`; exports the current view's data, including unsaved changes |
| `time_unit` | `ms` |
| `time_reference` | `recording_relative`; times start at the beginning of the recording |
| `interval_convention` | `[start_ms,end_ms)` |
| `note_count` | Number of exported notes |
| `notes` | Review note objects |

Each note contains:

| Field | Meaning |
| --- | --- |
| `id` | Note UUID, preserved on edits and copying a comparison; use `(comparison_id, id)` when joining saved comparisons |
| `source_hash` | Video content hash, used for cross-machine matching |
| `start_ms`, `end_ms`, `duration_ms` | Exact numeric milliseconds; start inclusive, end exclusive |
| `start_s`, `end_s` | Convenience values in seconds |
| `phase_a`, `phase_b` | Source phases; `null` means unlabeled |
| `side_a`, `side_b` | Provenance objects described below |
| `issue_type` | Stable category code |
| `assessment` | Reviewer's assessment code, not a ground-truth label; `ignorable` means the diff can be ignored |
| `comment` | Optional free text; omitted or blank input exports as an empty string; Unicode and newlines preserved |
| `reviewer` | Optional manually entered identity, empty string if unspecified |
| `created_at`, `updated_at` | ISO 8601 timestamps with timezone |
| `anchor_status` | `current` or `stale` |

Each provenance object contains `name`, `source_label`, `video_id`, `source_kind` (`human`, `vlm`, or `null`), nullable `run_id`, `model`, `prompt_id`, and `labels_version`. `video_id` may be an absolute path from the source export; use `source_hash` rather than the path as the portable video identifier.

## CSV

UTF-8 with BOM, one row per note, standard CSV quoting. Multiline comments remain a single quoted cell. Top-level `schema_version`, `exported_at`, `comparison_id`, `comparison_name`, `time_unit`, `time_reference`, and `interval_convention` repeat on every row.

The note's scalar fields retain the same names as JSON. The nested provenance is flattened as `a_name`, `a_source_label`, `a_video_id`, `a_source_kind`, `a_run_id`, `a_model`, `a_prompt_id`, `a_labels_version`, and the corresponding `b_` fields. Nullable values become empty cells. Spreadsheet-formula-like text is prefixed with an apostrophe in CSV; JSON retains the exact original text.

```python
import json
import pandas as pd

with open("comparison_reviews.json", encoding="utf-8") as stream:
    export = json.load(stream)
assert export["schema_version"] == 1
notes = pd.json_normalize(export["notes"], sep="_")
current = notes[notes["anchor_status"] == "current"]
counts = current.groupby(["issue_type", "assessment"]).size()
# CSV can be read directly, preserving hashes/IDs as strings:
# notes = pd.read_csv("comparison_reviews.csv", encoding="utf-8-sig", dtype=str, keep_default_na=False)
```

Issue types: `boundary_timing`, `phase_confusion`, `missed_action`, `extra_action`, `annotation_issue`, `insufficient_evidence`, `other`.

Assessments: `a_more_plausible`, `b_more_plausible`, `both_problematic`, `uncertain`.

A future incompatible change must increment `schema_version`; existing codes must not silently change meaning.
