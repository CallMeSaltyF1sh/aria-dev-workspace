# Self-hosted VLM server

How to run the VLM on your own GPU server with [vLLM](https://docs.vllm.ai) and use it from Dev Workspace through an SSH tunnel. The workspace talks to the server exactly like it talks to AIHubMix or OpenRouter (an OpenAI-compatible `/v1/chat/completions` endpoint), so no code changes are needed: only server setup and `.env.local`.

> [!IMPORTANT]
> Frames are sent to the server for inference. A rented cloud GPU is a third party, just like AIHubMix or OpenRouter: use it **only for pilot-study recordings**. Formal recordings must be processed on approved compute infrastructure (see [Arrhenius cluster connection](#6-arrhenius-cluster-connection)).

The pilot setup serves **Qwen/Qwen3.5-9B**. Replace the model ID throughout if you serve another model.

**For the final KTH run, serve `Qwen/Qwen3.5-27B`** ([launch command](#serving-the-frozen-27b-model)) and use the frozen prompt, mode and settings in [AGENTS.md](AGENTS.md).

## 1. Server requirements

| Item | Requirement |
|---|---|
| GPU | NVIDIA, **at least 24 GB VRAM** for a 9B model in bf16 (about 18 GB of weights plus KV cache for long, many-image prompts) |
| Software | A recent vLLM release that supports the model, with a matching CUDA driver |
| Disk | Space for model weights, a vLLM environment or container, and temporary download/compile files; check the cluster quota before the first download |
| Access | SSH access to the server. Arrhenius login uses password and 2FA; keep the tunnel terminal open while using the model |
| Network | Outbound access to Hugging Face for the first model download, or weights staged in project storage. The laptop needs only SSH access to the login node; the login node must reach the compute-node service port |

## 2. Deploy vLLM

### Start the server

```bash
vllm serve Qwen/Qwen3.5-9B \
  --host 127.0.0.1 --port 18000 \
  --max-model-len 32000 \
  --max-num-seqs 8 \
  --reasoning-parser qwen3 \
  --default-chat-template-kwargs '{"enable_thinking": false}'
```

Why each flag matters:

- `--host 127.0.0.1`: for a standalone GPU server, the API is reachable only from that server and the workspace reaches it through SSH. On Arrhenius, the login node forwards to the **compute node's network port**, so use the cluster-specific host setting in [Section 6](#6-arrhenius-cluster-connection).
- `--port 18000`: any free port works; the examples below assume 18000. Do not use 8000 on your own machine, because the workspace backend uses it.
- `--max-model-len 65536` (on 96 GB GH200; use `32000` on 24 GB GPUs): two-stage mode sends up to 100 frames (about 300 tokens each at 640 px) in Stage 1. 64k leaves comfortable room for that plus output or optional reasoning tokens.
- `--limit-mm-per-prompt '{"image": 128}'`: ensures vLLM accepts up to 100+ frames in a single Stage 1 request.
- `--max-num-seqs 8`: matches the workspace's default of 8 concurrent requests per recording.
- `--reasoning-parser qwen3`: if thinking is enabled, the reasoning text is returned separately and does not corrupt the JSON answer.
- `--default-chat-template-kwargs '{"enable_thinking": false}'`: Qwen3.5 thinks by default, which made each request about **10× slower** in the pilot with no clear accuracy gain. The workspace turns thinking back on per request when you choose **Reasoning: Low/Medium**.

On a standalone server, run it under `tmux`, `systemd` or `supervisor` if it must survive SSH disconnects. On Arrhenius, run it inside a Slurm allocation; `tmux` does not extend the allocation's lifetime. The first start may download weights and compile kernels; allow enough job time for this. It is ready when the log prints `Application startup complete.`

### Pitfalls on vast.ai vLLM templates

The vast.ai vLLM image already runs `vllm serve` under supervisor, configured through environment variables and `/etc/vllm-args.conf`:

- Set the model with `VLLM_MODEL` and simple flags with `VLLM_ARGS`. Put JSON-valued flags such as `--default-chat-template-kwargs` in `/etc/vllm-args.conf`.
- **Keep `/etc/vllm-args.conf` on one line.** The startup script reads it inside `eval`, so a second line becomes a separate shell command and is silently ignored.
- **`supervisorctl restart vllm` does not stop the old engine process.** The new server then fails with `Address already in use` while the old one keeps answering with the old settings. Restart like this instead:

  ```bash
  supervisorctl stop vllm
  pkill -f "[v]llm serve"; pkill -f "[E]ngineCore"
  nvidia-smi   # GPU memory should be back near 0
  supervisorctl start vllm
  ```

- Confirm the running process really has your flags: `tr '\0' ' ' < /proc/$(pgrep -f "bin/vllm serve" | head -1)/cmdline`.

### Check the deployment on the server

```bash
curl -s http://127.0.0.1:18000/v1/models
```

The response should list `Qwen/Qwen3.5-9B`. Then check that an image request returns clean JSON with no thinking:

```bash
IMG=$(python3 -c "import base64,io;from PIL import Image;b=io.BytesIO();Image.new('RGB',(640,360),'red').save(b,'JPEG');print(base64.b64encode(b.getvalue()).decode())")
curl -s http://127.0.0.1:18000/v1/chat/completions -H 'Content-Type: application/json' -d '{
  "model": "Qwen/Qwen3.5-9B", "temperature": 0, "response_format": {"type": "json_object"},
  "messages": [{"role": "user", "content": [
    {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,'"$IMG"'"}},
    {"type": "text", "text": "What colour is the image? Reply with JSON {\"label\": ..., \"reason\": ...}."}]}]}'
```

`choices[0].message.content` should be a JSON object, and `usage.completion_tokens_details.reasoning_tokens`, if returned, should be 0. For reference, the pilot server answered a single image in about 0.4 s and a 60-image request in under 2 s with thinking off.

## 3. Connect Dev Workspace

### Open the SSH tunnel

For a standalone GPU server, add it to `~/.ssh/config` and keep this tunnel running in its own terminal while you use the model:

```bash
ssh -N -L 18000:127.0.0.1:18000 <server-alias>
```

Check it from another terminal:

```bash
curl -s http://127.0.0.1:18000/v1/models
```

For an Arrhenius compute node, use the login-node tunnel in [Section 6](#6-arrhenius-cluster-connection) instead. The local URL used by Dev Workspace remains the same.

### Configure `.env.local`

Add these lines to `.env.local` in the repository root and keep your other keys:

```dotenv
SELF_HOSTED_API_URL=http://127.0.0.1:18000/v1/chat/completions
SELF_HOSTED_MODELS=Qwen/Qwen3.5-9B
```

Restart the launcher. The model picker now has a **Self-hosted vLLM** group, and the badge shows "Self-hosted vLLM URL configured". AIHubMix, Vercel and OpenRouter models stay available alongside it.

## 4. After deployment

- **Run one recording:** open a recording → **VLM Run** → choose `Qwen/Qwen3.5-9B` → **Run VLM**. A 35 s recording in two-stage mode took about 15–19 s in the pilot.
- **Run many recordings:** **VLM Tasks** → **New batch task**, pick the model and recordings.
- **Reasoning:** keep it **Off** by default. **Low** (≤8k tokens) and **Medium** (≤16k) switch Qwen thinking on per request. In the pilot, Low took about 270 s instead of 15 s for the same recording, several requests used up their token budget, and the phases were not visibly better. Use it only for comparisons.
- **Export for analysis:** **VLM Tasks** → tick runs → **Export** (CSV or JSON). Each file has the run's `provider` (`self_hosted`), model, reasoning and endpoint, in the same columns as the annotation export.
- **Stop paying when idle:** cloud GPU instances are billed while running. Stop the instance when you are done; stopping usually keeps the disk, so the model does not need to be downloaded again.

## 5. Inference flow

The diagram shows a standalone GPU server. On Arrhenius, the SSH connection ends at the login node, which forwards requests to vLLM on the allocated compute node (see [Section 6](#6-arrhenius-cluster-connection)).

```mermaid
sequenceDiagram
    autonumber
    actor R as Researcher
    box rgba(90, 140, 255, 0.10) Local machine
        participant W as Dev Workspace
        participant T as SSH tunnel<br/>127.0.0.1:18000
    end
    box rgba(255, 160, 60, 0.12) GPU server
        participant S as sshd
        participant V as vLLM<br/>127.0.0.1:18000
    end

    R->>T: ssh -N -L 18000:127.0.0.1:18000 server
    T->>S: Encrypted SSH connection
    R->>W: Run VLM or batch task (model, prompt, reasoning)
    W->>W: Read cached 0.1 s frames, build prompt and base64 JPEGs
    loop Every window or boundary request
        W->>T: POST /v1/chat/completions
        T->>S: Forwarded through the tunnel
        S->>V: Server-local request
        V->>V: GPU inference (thinking off unless Reasoning is set)
        V-->>W: JSON answer, back through the tunnel
        W->>W: Validate answer, retry invalid output
    end
    W->>W: Save run to workspace/vlm/ on the local machine
    R->>W: Review timeline, export CSV or JSON
```

1. For a standalone GPU server, the SSH tunnel forwards `127.0.0.1:18000` on your machine to `127.0.0.1:18000` on that server. On Arrhenius, it forwards via the login node to the allocated compute node's port, as shown in [Section 6](#6-arrhenius-cluster-connection).
2. For each request, the workspace backend reads the cached 0.1 s frames, encodes them as base64 JPEGs and posts them to `SELF_HOSTED_API_URL`. The backend sees a local address; the tunnel carries the request to the server.
3. vLLM runs the model on the GPU and returns a JSON answer through the same tunnel. On Arrhenius, the API also needs to be reachable from the login node within the cluster network.
4. The backend validates the answer, retries invalid output, and saves the run under `workspace/vlm/` **on your machine**. Nothing is stored on the server except the model weights and vLLM's own logs.

**What leaves your machine:** the selected frames and the prompt text. **What stays local:** videos, annotations, run results and exports.

## 6. Arrhenius cluster connection

Arrhenius has a login node and Slurm-allocated GPU compute nodes. The compute-node name changes between jobs; the laptop connects to the login node and forwards to the current compute node. Arrhenius GPU nodes are Arm `aarch64`, so use a compatible vLLM environment. The example below uses an [official Arm vLLM image](https://docs.vllm.ai/en/stable/deployment/docker/) with [Apptainer on Arrhenius](https://user.naiss.se/arrhenius_hpc/software_development/containers/). The image and model cache persist in project storage; vLLM must be started again for each allocation.

### Allocate a GPU node

1. Replace the placeholders below with your cluster username, documented login host, and GPU allocation. SSH from your laptop, then request one GPU in the **remote login shell** (adjust the time as needed):

   ```bash
   ssh YOUR_USERNAME@YOUR_LOGIN_HOST
   interactive -A YOUR_GPU_PROJECT -p gpu --gpus=1 -t 01:00:00
   hostname
   ```

   `interactive` enters the allocated compute node once the job starts. Record the `hostname` output as `COMPUTE_NODE` for the tunnel command below. The allocation consumes project GPU time while it runs, and the service ends when the job ends. See the [Arrhenius interactive-job guide](https://user.naiss.se/arrhenius_hpc/job_management/interactive/).

### Prepare the runtime once

In an allocated **GPU compute-node shell**, replace `/path/to/your/project-storage` with a writable project storage path, then prepare a private directory and convert the official image to an Apptainer `.sif` file:

```bash
export VLM_DIR=/path/to/your/project-storage/vllm
mkdir -p "$VLM_DIR/apptainer-tmp" "$VLM_DIR/hf"
chmod 700 "$VLM_DIR"
export APPTAINER_TMPDIR="$VLM_DIR/apptainer-tmp"
apptainer pull --disable-cache "$VLM_DIR/vllm-openai-aarch64.sif" \
  docker://vllm/vllm-openai:latest-aarch64
apptainer exec --nv "$VLM_DIR/vllm-openai-aarch64.sif" vllm --version
```

`apptainer pull` is needed only if the `.sif` file is absent. It downloads a large image and may use substantial temporary space. Check `storagequota` first. The moving `latest-aarch64` tag is suitable for initial setup; record and pin the image version or digest before a reproducible study. [Qwen's model card](https://huggingface.co/Qwen/Qwen3.5-9B) recommends a recent vLLM build for Qwen3.5, so verify that this image actually loads the model before collecting results. The host's Python/PyTorch module is separate from the container environment. These commands have **not** been verified on Arrhenius with vLLM yet.

### Serve and connect

1. Start vLLM **inside the allocated compute-node shell**. Keep this shell and the Slurm allocation active while using the API:

   ```bash
   export VLM_DIR=/path/to/your/project-storage/vllm
   export APPTAINERENV_HF_HOME="$VLM_DIR/hf"
   export APPTAINERENV_HF_HUB_CACHE="$VLM_DIR/hf/hub"
   apptainer exec --nv --bind "$VLM_DIR:$VLM_DIR" \
     "$VLM_DIR/vllm-openai-aarch64.sif" \
     vllm serve Qwen/Qwen3.5-9B \
       --host 0.0.0.0 --port 18000 \
       --max-model-len 65536 --max-num-seqs 8 \
       --limit-mm-per-prompt '{"image": 128}' \
       --gpu-memory-utilization 0.90 \
       --reasoning-parser qwen3 \
       --default-chat-template-kwargs '{"enable_thinking": false}'
   ```

   The first start downloads the public model weights to `$VLM_DIR/hf` if they are not already cached, so the compute node needs access to Hugging Face or the weights must be staged in project storage beforehand. The example starts with two concurrent sequences; vLLM can queue additional workspace requests. If startup runs out of GPU memory, reduce concurrency or context length and retest representative image requests. `--host 0.0.0.0` is necessary for the login node to reach this compute-node port through the tunnel below, but it may also make the API reachable to other hosts on the cluster network. The current Dev Workspace self-hosted client does not configure an API key. Do not send formal recordings until cluster access controls and data handling are approved.

2. In a **separate terminal on your laptop**, open a tunnel through the login node. Replace `COMPUTE_NODE` with the current job's compute-node name and use the same login details as above:

   ```bash
   ssh -N -o ExitOnForwardFailure=yes \
     -L 127.0.0.1:18000:COMPUTE_NODE:18000 \
     YOUR_USERNAME@YOUR_LOGIN_HOST
   ```

   Complete the normal Arrhenius password and 2FA prompts locally and keep this terminal open. This forwards laptop `127.0.0.1:18000` to `COMPUTE_NODE:18000` **via the login node**; it does not SSH from the laptop into the compute node. See the [OpenSSH `-L` documentation](https://man.openbsd.org/ssh.1).

3. In another laptop terminal, check the API and use the same `.env.local` setting from [Section 3](#3-connect-dev-workspace):

   ```bash
   curl -fsS http://127.0.0.1:18000/v1/models
   ```

   Confirm the response lists `Qwen/Qwen3.5-9B`, then send the image request in [Section 2](#2-deploy-vllm) and run one short Dev Workspace task. A reachable port or model list alone does not establish that image inference works. If the SSH tunnel opens but the request fails, check that the Slurm job and vLLM are still running, that the node name and port match, and that the login node can reach the compute-node port.

### Serving the frozen 27B model

The final run uses `Qwen/Qwen3.5-27B` unquantized in bf16 (about 54 GB of weights) on one 96 GB GH200. The steps above stay the same; only the serve command and the model name change:

```bash
apptainer exec --nv --bind "$VLM_DIR:$VLM_DIR" \
  "$VLM_DIR/vllm-openai-aarch64.sif" \
  vllm serve Qwen/Qwen3.5-27B \
    --revision MODEL_COMMIT \
    --dtype bfloat16 \
    --host 0.0.0.0 --port 18000 \
    --max-model-len 65536 --max-num-seqs 8 \
    --limit-mm-per-prompt '{"image": 128}' \
    --gpu-memory-utilization 0.90 \
    --reasoning-parser qwen3 \
    --default-chat-template-kwargs '{"enable_thinking": false}'
```

- Replace `MODEL_COMMIT` with the commit hash from the model's Hugging Face page, and record it with the vLLM version and image digest. Do not pull `latest-aarch64` again between the Dev and Test batches.
- Set `SELF_HOSTED_MODELS=Qwen/Qwen3.5-27B` in `.env.local` and restart the launcher.
- The workspace gives up on a request after 180 s and tries again, up to three times. A batch processes up to 8 recordings at once, so if requests time out, check the vLLM log for a long queue.

This command has **not** been verified on Arrhenius yet. Test one Dev recording before starting a batch.

## 7. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `curl: (7) Failed to connect to 127.0.0.1 port 18000` on your machine | The tunnel is not running. Start `ssh -N -L …` again. |
| `bind [127.0.0.1]:18000: Address already in use` when opening the tunnel | An old tunnel is still running. Close it, or use another local port and change `SELF_HOSTED_API_URL` to match. |
| SSH login or tunnel authentication fails | For Arrhenius, complete the password and 2FA prompts in the tunnel terminal. For a standalone server using keys, check the configured key and `ssh-add`. |
| Workspace says `SELF_HOSTED_API_URL is not set` | Add it to `.env.local` and restart the launcher. |
| Every request is slow and usage shows many `reasoning_tokens` | Thinking is still on by default: check that the running vLLM process has `--default-chat-template-kwargs` (see the vast.ai pitfalls above). |
| Many `invalid_output` results with Reasoning Low/Medium | The model used up the token budget while thinking. Use Reasoning Off, or Medium instead of Low. |
| Requests fail with a context-length error | Raise `--max-model-len`, or lower the image width in VLM Run. |
| Dozens of short segments repeating in a fixed pattern (for example P5/P6 alternating every few seconds), the same reason text repeated, and stage-2 boundaries never moving | Seen with a vLLM 0.19 nightly build: its JSON-constrained decoding (`response_format: json_object`) derails Qwen3.5 on long multi-image prompts, while single images work fine. Dev Workspace therefore no longer sends `response_format` to self-hosted servers and validates the JSON itself. If you see this with another client, drop `response_format` or upgrade vLLM. |
