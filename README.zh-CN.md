<div align="center">

# Aria Dev Workspace

**面向 Project Aria 录屏的本地优先研究工作台，支持穿衣阶段标注、时间戳抽帧、VRS 转换与 VLM 阶段分割实验。**

<p>
  <a href="README.md">English</a>
  &nbsp;·&nbsp;
  <strong>简体中文</strong>
</p>

[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Node.js 24](https://img.shields.io/badge/Node.js-24-339933?style=flat-square&logo=nodedotjs&logoColor=white)](https://nodejs.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React 19](https://img.shields.io/badge/React-19%20%2B%20Vite-61DAFB?style=flat-square&logo=react&logoColor=111111)](https://react.dev/)
[![Local First](https://img.shields.io/badge/Storage-Local%20Only-1F2937?style=flat-square)](#项目结构与本地存储)

<p>
  <a href="#快速开始">快速开始</a>
  &nbsp;·&nbsp;
  <a href="#核心工作流">核心工作流</a>
  &nbsp;·&nbsp;
  <a href="#vlm-配置">VLM 配置</a>
  &nbsp;·&nbsp;
  <a href="SELF_HOSTED_VLM.md">自部署 vLLM</a>
  &nbsp;·&nbsp;
  <a href="AGENTS.md">Dev/Test 运行规范</a>
  &nbsp;·&nbsp;
  <a href="app/README.md">API 与数据契约</a>
</p>

</div>

> [!IMPORTANT]
> **所有发送到第三方 API（AIHubMix、OpenRouter、Vercel AI Gateway 或其他托管服务）的 MP4 录屏均仅限于预实验（pilot study）数据。** 为保护受试者隐私并满足数据隐私合规要求，正式研究录屏的推理将在 KTH 计算集群的 GPU 上运行，正式数据全程保留在本地。

---

## 目录

- [概览](#概览)
- [快速开始](#快速开始)
  - [环境要求](#环境要求)
  - [安装与启动（开发模式）](#安装与启动开发模式)
  - [生产构建（单服务模式）](#生产构建单服务模式)
  - [VLM 配置](#vlm-配置)
- [核心工作流](#核心工作流)
  - [1. 添加录屏与元数据](#1-添加录屏与元数据)
  - [2. 转换 Aria VRS → MP4](#2-转换-aria-vrs--mp4)
  - [3. 阶段标注与抽帧](#3-阶段标注与抽帧)
  - [4. VLM 推理、批量任务与 Prompt 版本](#4-vlm-推理批量任务与-prompt-版本)
  - [5. 导出、导入与对比](#5-导出导入与对比)
- [项目结构与本地存储](#项目结构与本地存储)
- [常见问题排查](#常见问题排查)
- [更多文档](#更多文档)

---

## 概览

每位成员各自在本地运行独立实例（仅绑定 `127.0.0.1`）。研究录屏、抽取帧、标注草稿、SQLite 数据库与 API 密钥均保留在本地且被 Git 忽略。运行本工作台不需要本地 GPU：VLM 推理可对接第三方 API 渠道或自部署的 vLLM 服务。

| 模块 | 功能说明 |
| --- | --- |
| **Data Library** | 索引、筛选、查看和管理 `data/` 目录下的本地 MP4 录屏，并支持批量导出/导入标注。 |
| **Recording Detail** | 同步 MP4 播放、0.1 s 精度时间轴阶段标注（`P0`–`P4` / `unclear`）、全视频抽帧与质检（Frames & QC）、研究元数据编辑以及单条录屏 **VLM Run**。 |
| **VRS → MP4** | 将 `vrs/` 中的 Project Aria `.vrs` 文件转换为 MP4，可选分辨率、单声道音频，以及投影叠加眼动（eye gaze）和 21 点手部追踪骨架。 |
| **Prompt Library** | 管理不可变的版本化 VLM Prompt（`prompts/v1.json`、`v2.json` …），支持完整 Prompt 实时预览与哈希记录。 |
| **VLM Tasks** | 查看所有录屏的单次与批量 VLM 运行记录，创建共享配置的 **Batch VLM tasks**，监控进度，并将阶段分割结果导出为 CSV/JSON。 |
| **Compare** | 并排对比人工标注与/或 VLM 运行结果（可从本地工作区加载或上传导出文件），支持保存和切换对比历史。 |

---

## 快速开始

### 环境要求

主验证环境为 **macOS + Python 3.12 + Node.js 24 + FFmpeg/ffprobe**。仓库中也提供了 Windows PowerShell 启动脚本（`start.cmd` / `scripts/dev_workspace.ps1`），但 macOS 为主要验证平台。

在 macOS 上可通过 Homebrew 安装缺失的依赖：

```sh
brew install python@3.12 ffmpeg fnm
fnm install 24
```

### 安装与启动（开发模式）

克隆仓库，并在仓库根目录执行以下命令：

```sh
git clone git@github.com:CallMeSaltyF1sh/aria-dev-workspace.git
cd aria-dev-workspace
```

1. **创建后端 Python 虚拟环境并安装锁定依赖：**

   ```sh
   python3.12 -m venv app/backend/.venv
   app/backend/.venv/bin/python -m pip install -r app/backend/requirements.lock
   ```

2. **安装前端依赖：**

   ```sh
   fnm exec --using 24 npm ci --prefix app/frontend
   ```

   *（如果未使用 `fnm` 而直接安装了 Node 24，可直接执行 `npm ci --prefix app/frontend`。）*

3. **启动前后端服务：**

   ```sh
   python3 scripts/dev_workspace.py
   ```

   *（Windows 下可双击 `start.cmd`，或运行 `powershell -ExecutionPolicy Bypass -File scripts\dev_workspace.ps1`。）*

在浏览器中打开 **<http://127.0.0.1:5173>**。在启动终端中按 **Ctrl+C** 即可同时停止前后端服务。

- 启动脚本会在 `127.0.0.1:8000` 运行 FastAPI 后端，自动执行 SQLite 数据库迁移，并在首次启动时创建 `data/` 与 `workspace/` 目录。
- 首次启动时 Data Library 为空属于正常现象，请参考[添加录屏与元数据](#1-添加录屏与元数据)导入录屏。
- 请始终只运行**单个后端进程**：媒体任务使用进程内队列配合 SQLite 持久化状态，并非分布式 worker 架构。

### 生产构建（单服务模式）

无需 Vite 开发服务器，直接由 FastAPI 托管编译后的前端静态产物：

```sh
fnm exec --using 24 npm run build --prefix app/frontend
python3 scripts/dev_workspace.py --production
```

打开 **<http://127.0.0.1:8000>**。若 8000 端口已被占用，请先停止开发模式服务；修改前端源码后需重新构建并重启。

### VLM 配置

VLM Run 和 Batch 任务支持 **AIHubMix**、**Vercel AI Gateway**、**OpenRouter** 以及 **自部署 vLLM 服务**。后端启动时会从仓库根目录的 `.env.local`（已被 Git 忽略）读取密钥与模型列表：

```sh
test -e .env.local || cp .env.example .env.local
```

编辑 `.env.local`（注意保留文件中已有的其他密钥）：

```dotenv
AIHUBMIX_API_KEY=your_aihubmix_key_here
AI_GATEWAY_API_KEY=your_vercel_gateway_key_here
VLM_MODELS=qwen3-vl-plus
VLM_API_URL=https://aihubmix.com/v1/chat/completions

# 可选：与 AIHubMix 并行启用 OpenRouter
OPENROUTER_API_KEY=your_openrouter_key_here
OPENROUTER_MODELS=qwen/qwen3.5-9b

# 可选：自部署 vLLM 服务（无需 API Key，例如经由 SSH 隧道转发）
SELF_HOSTED_API_URL=http://127.0.0.1:18000/v1/chat/completions
SELF_HOSTED_MODELS=Qwen/Qwen3.5-27B
```

- 模型选择器按 API 渠道分组展示，每次请求严格走所选渠道的端点与密钥，不会静默回退到其他渠道。
- Vercel AI Gateway 提供 `alibaba/qwen3.8-27b`；AIHubMix 模型来自 `VLM_MODELS`；仅列在 `OPENROUTER_MODELS` 或 `SELF_HOSTED_MODELS` 中的模型会路由至对应端点。
- 对 OpenRouter 和自部署模型，**Reasoning** 开关用于控制思考模式（自部署 Qwen 通过 `chat_template_kwargs` 切换）。
- 修改 `.env.local` 后需重启启动器。切勿将真实密钥写入 `.env.example`。
- 界面上的 “API key configured” 提示仅检查是否填写了密钥，不验证密钥有效性或模型调用权限。
- 自部署 GPU 服务器与 SSH 隧道配置请参阅 **[SELF_HOSTED_VLM.md](SELF_HOSTED_VLM.md)**。

---

## 核心工作流

### 1. 添加录屏与元数据

可通过以下任一方式添加 MP4 录屏：

- 将 `.mp4` 文件复制到仓库的 `data/` 目录（支持子目录，如 `data/dev_set/`、`data/heldout_test_set/`），然后在 Data Library 点击 **Scan data/**。
- 在 Data Library 点击 **Add recordings**，选择目标子文件夹和文件；应用会将文件复制到 `data/` 下（不会移动原文件）。

> [!WARNING]
> **删除操作会真实删除本地文件：** 在界面中确认删除会直接移除 `data/` 里的源视频文件。历史索引记录、已保存标注和帧缓存仍会保留，并标记为 missing。应用会拒绝符号链接以及 `data/` 之外的路径。

**文件名自动填充元数据：** 扫描文件夹或打开录屏详情页时，若文件名严格匹配 `Pxx_0N_YYYYMMDD_NNNNNN.mp4` 或 `Pxx_0N_NV_YYYYMMDD_NNNNNN.mp4`（两位受试者编号、服装编号 `01`–`05` → `G1`–`G5`、有效日期、六位 trial ID；带 `NV` 记为 `without vision`，否则记为 `with vision`），系统会自动补全为空的研究字段。已有非空元数据不会被覆盖，源文件也不会被重命名。

| 服装编号 | 渲染到 Prompt 中的描述 |
| --- | --- |
| `G1` | `button-up shirt` |
| `G2` | `zip-up jacket` |
| `G3` | `short-sleeve T-shirt` |
| `G4` | `tie-front cardigan` |
| `G5` | `belted coat` |

*（旧版 `shirt`/`jacket` 以及 `sighted`/`touch-only` 元数据仍可正常读取。）*

### 2. 转换 Aria VRS → MP4

将 Aria `.vrs` 文件放入 `vrs/` 目录，在侧边栏打开 **VRS → MP4**。点击 **Convert** 为单条录屏配置导出参数；转换生成的 MP4 会写入 `data/<name>.mp4` 并自动出现在 Data Library 中。系统不会覆盖已有同名 MP4——如需重新转换，请先在 Data Library 中删除或重命名目标文件。

- **视频：** 保留真实 `DEVICE_TIME` 时间间隔（`profile8` 为 10 fps，`profile10` 为 30 fps）。
- **分辨率：** 原尺寸（`profile8` 为 `2560×1920`，`profile10` 为 `2016×1512`）或宽 `1920`、`1280`、`960`、`640` px（保持 4:3，不做放大）。
- **音频：** 将所有麦克风通道混音为单声道，施加 +30 dB 增益与限幅器。*（包含受试者人声，请严格遵守研究知情同意范围再共享。）*
- **叠加层（直接烧录进画面像素）：** 可选 **眼动追踪**（红圈）与 **手部追踪**（21 点骨架：左手绿色、右手蓝色），基于相机标定投影，并取 50 ms 内最近的 30 Hz 采样点。若视频不再视为干净原始画面，请在元数据中标记 **RGB overlay → annotated**。

一段 21 秒的 `profile8` 录屏在 1280 px 下约需 30 秒，原分辨率约需 1 分钟。如果录屏不包含所选数据流（例如 `profile8_ml_et` 不含手部追踪），任务会报错退出且不写入文件。

### 3. 阶段标注与抽帧

1. 在 **Data Library** 中点击录屏，进入 **Video & Annotation**。
2. 定位到视频内部时间点并点击 **Add split point**（边界自动吸附到 0.1 s；重复时间点与视频起止点不会产生多余分段）。
3. 为每个区间选择 `P0`–`P4` 或 `unclear`，然后点击 **Save**。未保存的修改仅留在浏览器中；**Restore** 会放弃当前编辑并恢复到最近一次保存的草稿（无草稿时重置为空白时间轴）。
4. 切换到 **Frames & QC** 点击 **Generate frames**，按 `0.0, 0.1, 0.2, …` 秒（严格早于视频结尾）对整段视频采样。最近的原始帧会在磁盘上去重共享 JPEG，按每页 24 帧分页展示，并按源视频哈希与抽帧配置复用缓存；源文件变更时会自动标记提示。

### 4. VLM 推理、批量任务与 Prompt 版本

- **单条录屏（`VLM Run`）：** 选择模型/渠道、Prompt 版本、推理模式（`two_stage`、`coarse_p1`、`coarse_tiles` 或滑动窗口）和服装编号（`G1`–`G5`）。帧自动取自 0.1 s 帧缓存（缺失时自动生成），结果保存到 `workspace/vlm/<asset_id>/<run_id>.json` 并与人工标注并列展示。
- **批量任务（`VLM Tasks → New batch task`）：** 对多条录屏应用统一模型、Prompt、模式、图像宽度与单视频请求并发度。队列最多同时处理两条录屏，单条失败不影响其余录屏。刷新或关闭浏览器不会中断后台任务；重启后端会中断未完成任务，且不会自动重试付费请求。
- **版本化 Prompt（`Prompt Library`）：** Prompt 保存在 `prompts/v1.json`、`v2.json` …（`v1` 移植自 DM2350 预实验）。新建版本只会写入新文件，绝不修改历史版本——**新建后请提交到 Git**，确保团队共享一致的 Prompt 文本与哈希。

> [!NOTE]
> **冻结的 Dev/Test 主线配置：** Prompt **`v4`**（`prompt_hash = 8981b546f67c`）+ 模式 **`coarse_p1`** + **`Qwen/Qwen3.5-27B`**（bf16，Reasoning 关闭，640 px，并发 8）。请手动显式选择——界面当前默认是未通过 Dev68 评估的 `v5` 以及 `two_stage` 模式。完整冻结规范请参阅 **[AGENTS.md](AGENTS.md)**。

<details>
<summary><strong>VLM 输出校验与失败处理细节</strong></summary>

- 模型响应必须严格包含 `label`（`P0`–`P4` 或 `unclear`）以及非空 `reason`（不超过 2,000 字符）。
- 格式不合法的响应会获得一次格式重试；若仍无效则记为 `invalid_output`（绝不自动转为 `unclear`）。每个目标点均保留重试记录、原始输出与错误信息。
- 即使没有任何有效预测，运行记录仍会保存（状态为 `completed`、`partially completed` 或 `failed`），失败记录也可从历史中查看。请求发起前的准备阶段错误会保留为任务级错误。

</details>

### 5. 导出、导入与对比

- **导出人工标注：** 单条录屏使用 **Annotation → Export → CSV / JSON**；多条录屏使用 **Data Library → Export annotations**。仅包含已保存且至少有一个有效阶段标签的草稿；未分类区间在 JSON 中导出为 `null`，在 CSV 中留空。导出文件包含相对 `video_id`、`source_hash`、时间戳与版本号，不包含视频文件或本机绝对路径。
- **导出 VLM 运行结果：** 在 **VLM Tasks** 勾选或导出当前列表（或在 **VLM Run** 导出单条）为 CSV/JSON（多条结果自动打包为 `.zip`）。字段（`video_id`、`source_hash`、`phase`、`start_ms`、`end_ms`、模型、端点、reasoning、prompt 版本）可直接与人工标注导出结果关联。
- **导入队友标注：** 选择 **Data Library → Import annotations** 上传导出的 CSV/JSON。系统通过 `source_hash` 自动匹配本地 `data/` 中的录屏（不受文件名或目录差异影响），写入前完整预览状态，并在 `workspace/annotation_imports/` 中保留事务备份与崩溃回滚日志。
- **对比（`Compare`）：** 在侧边栏打开 **Compare**，对人工标注与 VLM 结果进行并排对比，并可保存、切换历史对比记录。

<details>
<summary><strong>标注导入预览状态说明</strong></summary>

| 状态 | 含义 |
| --- | --- |
| **Will import** | 本地尚无已保存标注，将直接导入。 |
| **Differs from local** | 本地已有不同标注；默认保留本地，勾选 **Overwrite** 才会覆盖。 |
| **Already the same** | 本地标注内容一致，无需写入。 |
| **No matching video** | 本地没有匹配该 `source_hash` 的视频，请先添加到 `data/` 并扫描。 |
| **Ambiguous** | 本地存在多个相同内容的副本且无一匹配导出文件名。 |
| **Invalid** | 时长、标签或时间区间与本地录屏不匹配。 |

</details>

---

## 项目结构与本地存储

```text
aria-dev-workspace/
├── README.md                  # 英文主说明文档
├── README.zh-CN.md            # 中文说明文档（本文件）
├── AGENTS.md                  # 冻结的 Dev/Test VLM 评估运行规范
├── SELF_HOSTED_VLM.md         # 自部署 vLLM GPU 服务器与 SSH 隧道指南
├── .env.example               # 本地 API 密钥与模型列表配置模板
├── .node-version              # Node.js 版本（24）
├── start.cmd                  # Windows 双击启动脚本
├── app/
│   ├── README.md              # 详细工作流、API/数据契约与校验命令
│   ├── frontend/              # React 19 + TypeScript + Vite 前端界面
│   │   ├── src/               # 页面、标注编辑器、对比视图与 API 类型
│   │   └── package-lock.json  # 锁定的前端依赖
│   └── backend/               # FastAPI 媒体、标注与 VLM 后端服务
│       ├── devworkspace/      # 后端应用代码
│       ├── migrations/        # SQLite 数据库迁移脚本
│       ├── tests/             # 隔离后端测试
│       └── requirements.lock  # 锁定的 Python 依赖
├── prompts/                   # 不可变的版本化 VLM Prompt（v1.json … v5.json）
├── scripts/
│   ├── dev_workspace.py       # macOS/POSIX 启动脚本（开发与生产模式）
│   └── dev_workspace.ps1      # Windows PowerShell 启动脚本
├── outputs/                   # 项目规划、评估报告与技术文档
├── data/                      # 仅本地（Git 忽略）：MP4 录屏
├── vrs/                       # 仅本地（Git 忽略）：Aria VRS 录屏
├── workspace/                 # 仅本地（Git 忽略）：SQLite 数据库与生成数据
└── exports/                   # 仅本地（Git 忽略）：可选的导出文件存放目录
```

<details>
<summary><strong>本地 <code>workspace/</code> 目录布局与操作落盘映射</strong></summary>

```text
workspace/
├── app.db / app.db-wal / app.db-shm         # SQLite 索引、元数据与任务状态
├── annotations/<asset_id>/draft.json        # 最新保存的人工标注草稿
├── annotation_imports/                      # 导入事务备份与恢复日志
├── frames/<asset_id>/<set_id>/              # 0.1 s 抽取帧 JPEG 与 manifest.json
├── vlm/<asset_id>/<run_id>.json             # VLM 运行配置、逐点响应与合并阶段
├── vlm_batches/<batch_id>.json              # 批量 VLM 任务清单
├── previews/<asset_id>/<source_hash>/       # 按需生成的浏览器播放代理（preview.mp4）
└── exports/<name>/manifest.json             # VRS → MP4 转换记录清单
```

| 操作 | 落盘结果 |
| --- | --- |
| 扫描或导入录屏 | 索引与元数据写入 `workspace/app.db`（不触发抽帧） |
| 编辑标注（未保存） | 仅保存在浏览器内存中 |
| 在 Annotation 点击 **Save** | 写入 `workspace/annotations/<asset_id>/draft.json` |
| 点击 **Generate frames** | 在 `workspace/frames/<asset_id>/<set_id>/` 生成 JPEG 与 `manifest.json` |
| 准备播放预览 | 生成 `workspace/previews/<asset_id>/<source_hash>/preview.mp4` |
| 在 VRS → MP4 点击 **Convert** | 生成 `data/<name>.mp4` 与 `workspace/exports/<name>/manifest.json` |
| 导出 CSV / JSON | 触发浏览器下载（可自行保存到 `exports/` 等位置） |

</details>

> [!CAUTION]
> **请将 `data/` 与整个 `workspace/` 目录一起备份**（备份前先停止应用）。**切勿**为了重置界面而删除 `workspace/app.db`：重新扫描相同视频会生成新的 `asset_id`，导致已有标注和帧缓存目录无法自动重新关联。

---

## 常见问题排查

可访问 **<http://127.0.0.1:8000/api/health>** 检查后端健康状态，正常应返回 `status: "ok"`、`ffmpeg: true` 与 `ffprobe: true`。

| 现象 | 排查项 |
| --- | --- |
| 列表里看不到录屏 | 将 `.mp4` 放入 `data/` 并点击 **Scan data/**（`.vrs` 文件请在 **VRS → MP4** 页面转换）；同时检查文件夹与搜索筛选条件。 |
| 缺少 `ffmpeg` / `ffprobe` | 安装 FFmpeg 并确认两个命令均在 `PATH` 中。 |
| 后端环境缺失 | 使用 Python 3.12 创建 `app/backend/.venv` 并安装 `app/backend/requirements.lock`。 |
| `fnm` 找不到 Node 24 | 运行 `fnm install 24`。 |
| `5173` 或 `8000` 端口被占用 | 直接使用已运行的实例，或在原终端按 `Ctrl+C` 停止后再重启。 |
| Aria 依赖安装失败 | 确认 Python 为 `3.12` 且平台存在对应的 `projectaria-tools` wheel。 |
| 录屏无法播放 | 查看界面上的媒体报错提示，如有 **Prepare preview** 按钮可先尝试生成预览代理。 |
| 标注导出按钮不可用 | 请先点击保存；不包含任何有效阶段标签的草稿无法导出。 |

---

## 更多文档

- **[app/README.md](app/README.md)** — 详细应用工作流、API/数据契约、预实验 CSV 迁移工具与校验命令
- **[SELF_HOSTED_VLM.md](SELF_HOSTED_VLM.md)** — 在 KTH / GPU 集群上通过 vLLM 与 SSH 隧道部署 Qwen3.5 服务
- **[AGENTS.md](AGENTS.md)** — 冻结的 Dev68 与 Held-Out Test100 VLM 评估参数与检查清单
- **[outputs/kth_qwen35_9b_168_report_2026-12-10.md](outputs/kth_qwen35_9b_168_report_2026-12-10.md)** — Qwen3.5-9B 168 条视频分析报告
- **[outputs/data_library_development_checklist_zh.md](outputs/data_library_development_checklist_zh.md)** — 开发范围与检查清单
- **[outputs/local_vlm_analysis_workbench_plan_zh.md](outputs/local_vlm_analysis_workbench_plan_zh.md)** — 本地 VLM 分析工作台规划文档
