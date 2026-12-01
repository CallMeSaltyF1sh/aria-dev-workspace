# Self-hosted VLM server

How to run the VLM on your own GPU server with [vLLM](https://docs.vllm.ai) and use it from Dev Workspace through an SSH tunnel. The workspace talks to the server exactly like it talks to AIHubMix or OpenRouter (an OpenAI-compatible `/v1/chat/completions` endpoint), so no code changes are needed: only server setup and `.env.local`.

> [!IMPORTANT]
> Frames are sent to the server for inference. A rented cloud GPU is a third party, just like AIHubMix or OpenRouter: use it **only for pilot-study recordings**. Formal recordings must be processed on the KTH compute cluster (see [Moving to the KTH cluster](#6-moving-to-the-kth-cluster)).

The pilot setup serves **Qwen/Qwen3.5-9B**. Replace the model ID throughout if you serve another model.

## 1. Server requirements

| Item | Requirement |
|---|---|
| GPU | NVIDIA, **at least 24 GB VRAM** for a 9B model in bf16 (about 18 GB of weights plus KV cache for long, many-image prompts) |
| Software | A recent vLLM release that supports the model, with a matching CUDA driver |
| Disk | About 25 GB free for model weights and the vLLM compile cache |
| Access | SSH with **key-based login** (no password prompt), so the tunnel can run unattended |
| Network | Outbound access to Hugging Face for the first download. No inbound port other than SSH is needed |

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

- `--host 127.0.0.1`: the API is reachable only from the server itself. The workspace reaches it through SSH, so vLLM needs **no API key and no public port**. Never bind it to `0.0.0.0`.
- `--port 18000`: any free port works; the examples below assume 18000. Do not use 8000 on your own machine, because the workspace backend uses it.
- `--max-model-len 32000`: two-stage mode sends up to 60 frames (about 200 tokens each at 512 px) in one request. 32k leaves room for that plus a 16k reasoning budget.
- `--max-num-seqs 8`: matches the workspace's default of 8 concurrent requests per recording.
- `--reasoning-parser qwen3`: if thinking is enabled, the reasoning text is returned separately and does not corrupt the JSON answer.
- `--default-chat-template-kwargs '{"enable_thinking": false}'`: Qwen3.5 thinks by default, which made each request about **10× slower** in the pilot with no clear accuracy gain. The workspace turns thinking back on per request when you choose **Reasoning: Low/Medium**.

Run it under `tmux`, `systemd`, `supervisor` or a Slurm job so it survives SSH disconnects. The first start downloads the weights and compiles kernels, which takes a few minutes. It is ready when the log prints `Application startup complete.`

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

`choices[0].message.content` should be a JSON object, and `usage.completion_tokens_details.reasoning_tokens` should be 0. For reference, the pilot server answered a single image in about 0.4 s and a 60-image request in under 2 s with thinking off.

## 3. Connect Dev Workspace

### Open the SSH tunnel

On your own machine, add the server to `~/.ssh/config` and check that `ssh <server-alias>` logs in without a password prompt. Then keep this running in its own terminal while you use the self-hosted model:

```bash
ssh -N -L 18000:127.0.0.1:18000 <server-alias>
```

Check it from another terminal:

```bash
curl -s http://127.0.0.1:18000/v1/models
```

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
    T->>S: Encrypted SSH connection (key login)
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

1. The SSH tunnel forwards `127.0.0.1:18000` on your machine to `127.0.0.1:18000` on the server, over the encrypted SSH connection.
2. For each request, the workspace backend reads the cached 0.1 s frames, encodes them as base64 JPEGs and posts them to `SELF_HOSTED_API_URL`. The backend sees a local address; the tunnel carries the request to the server.
3. vLLM, reachable only from the server itself, runs the model on the GPU and returns a JSON answer through the same tunnel.
4. The backend validates the answer, retries invalid output, and saves the run under `workspace/vlm/` **on your machine**. Nothing is stored on the server except the model weights and vLLM's own logs.

**What leaves your machine:** the selected frames and the prompt text. **What stays local:** videos, annotations, run results and exports.

## 6. Moving to the KTH cluster

The flow stays the same; only where vLLM runs and how you reach it change. Points to confirm with the cluster documentation or support before processing formal recordings:

- [ ] **GPU allocation:** how to request a GPU node (for example a Slurm job running `vllm serve`) and how long a job may run.
- [ ] **Reaching the compute node:** usually through a login node, for example `ssh -N -J <user>@<login-node> -L 18000:127.0.0.1:18000 <user>@<compute-node>`.
- [ ] **Software:** whether vLLM is available as a module or container, or must be installed in a user environment.
- [ ] **Model weights:** where to store them (project storage rather than home) and whether compute nodes can reach Hugging Face.
- [ ] **Data handling:** whether frames may be sent from your laptop to the cluster, or whether the workspace itself must run inside KTH infrastructure.

## 7. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `curl: (7) Failed to connect to 127.0.0.1 port 18000` on your machine | The tunnel is not running. Start `ssh -N -L …` again. |
| `bind [127.0.0.1]:18000: Address already in use` when opening the tunnel | An old tunnel is still running. Close it, or use another local port and change `SELF_HOSTED_API_URL` to match. |
| `Permission denied (publickey)` | Your key is not loaded or not installed on the server. Run `ssh-add`, or copy the key with `ssh-copy-id`. |
| Workspace says `SELF_HOSTED_API_URL is not set` | Add it to `.env.local` and restart the launcher. |
| Every request is slow and usage shows many `reasoning_tokens` | Thinking is still on by default: check that the running vLLM process has `--default-chat-template-kwargs` (see the vast.ai pitfalls above). |
| Many `invalid_output` results with Reasoning Low/Medium | The model used up the token budget while thinking. Use Reasoning Off, or Medium instead of Low. |
| Requests fail with a context-length error | Raise `--max-model-len`, or lower the image width in VLM Run. |
