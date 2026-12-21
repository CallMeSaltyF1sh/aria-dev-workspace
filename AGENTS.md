# Running the Dev and Test sets

Frozen settings for the final VLM phase segmentation. Server setup is in [SELF_HOSTED_VLM.md](SELF_HOSTED_VLM.md).

## Settings

Use the same settings for Dev and Test.

| Item | Value |
|---|---|
| Pipeline code | commit `773a0bc` |
| Model | `Qwen/Qwen3.5-27B`, bf16, not quantized |
| Prompt | `v4` ([prompts/v4.json](prompts/v4.json)), `prompt_hash = 8981b546f67c` |
| Mode (segmentation strategy) | `coarse_p1` |
| Reasoning | Off |
| Image width | 640 px |
| Request concurrency | 8 |

**Do not rely on the form defaults.** A new batch task starts with prompt `v5`, mode `two_stage` and concurrency 4. Set the model, prompt, mode and concurrency yourself.

`coarse_p1` segments the whole recording in one request (Stage 1), then searches only the part before the garment is placed for missed P1. It does not refine boundaries at 0.1 s.

## Dev and Test sets

Split by participant; nobody appears in both sets.

| | Dev | Test |
|---|---|---|
| Folder | `dev_set` | `heldout_test_set` |
| Recordings | 68 | 100 |
| Participants | P01, P02, P03, P05, P11, P14, P17 | P04, P06, P07, P08, P09, P10, P12, P13, P15, P16 |

P01 has no G5 recordings, so Dev has 68 recordings instead of 70.

## Before running

- Check that the pipeline is unchanged. This must print nothing:

  ```bash
  git diff 773a0bc -- prompts app/backend/devworkspace
  ```

- Record the model revision, vLLM version, image digest and launch command. Keep them the same for both sets.
- Run one Dev recording first to check that the server works.

## While running

- Run Dev and Test as two separate batch tasks.
- If a recording ends in `request_failed` or `invalid_output`, retry only that recording with the same settings and note the number of retries.
- Do not change the prompt, mode, model or settings after seeing Test results.
- Do not edit existing files in `prompts/`.

## After running

Export the runs and check that there is one completed run per recording (68 Dev, 100 Test), each with:

- `model = Qwen/Qwen3.5-27B`
- `prompt_id = v4` and `prompt_hash = 8981b546f67c`
- `mode = coarse_p1`
- `reasoning = off`
- `run_status = completed`
