# Audio2Text Web Demo

*本项目基本由 VSCode Copilot with GPT5.2 完成（Vibe coding 大法好）*

> 语音转写后端会自动适配平台：Apple Silicon Mac 优先使用 **MLX Whisper + Metal**，其他平台继续使用 **Faster-Whisper**。

[![GitHub](https://img.shields.io/badge/GitHub-SYSTRAN%2Ffaster--whisper-181717?logo=github&logoColor=white)](https://github.com/SYSTRAN/faster-whisper)
[![Hugging Face](https://img.shields.io/badge/Hugging%20Face-Systran/faster--whisper--large--v3-FFD21E?logo=huggingface&logoColor=black)](https://huggingface.co/Systran/faster-whisper-large-v3)

这是一个本地语音转文字网页：上传音频/视频文件，然后在浏览器里拿到转写文本（含时间戳分段）。

## 安装

### 1) 创建虚拟环境并安装依赖

**Windows**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**Linux / macOS**

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

也可以使用 [uv](https://github.com/astral-sh/uv)：

```bash
uv venv --python 3.12 .venv
uv pip install -r requirements.txt
```

### 2) 系统依赖

FFmpeg **不是必需的**：音频解码由 PyAV 负责，其 wheel 已内置 FFmpeg，`wav/mp3/m4a/flac/mp4` 均可直接解码。仅当你需要自行预处理音频时才建议单独安装。

### 3) 模型

默认使用完整、未量化的 `large-v3`。若项目内存在 `models/faster-whisper-large-v3/`，启动时会自动使用该目录，转写期间不访问网络；否则会从 Hugging Face 下载（首次启动较慢）。

## 运行

`start.py` 会逐项询问以下内容，**直接回车即采用方括号内的默认值**。默认值取**上次成功启动时用的参数**（记在 `audio2text.last.json`，不提交到 Git）；第一次运行、或缓存不可用时，才用下表的值。优先级：**命令行参数 > 上次使用的 > 下表**。

| 询问项 | 默认值（无缓存时） |
| --- | --- |
| 用户名 | `admin` |
| 密码 | 每次都问；回车则自动生成一个 14 位随机密码 |
| 监听地址 | `127.0.0.1` |
| 端口 | `8000` |
| 设备 | 自动检测：有可用 CUDA 则为 `cuda`，否则 `cpu` |
| 计算精度 | `float16`（CPU 上为 `float32`） |
| 模型 | `models/faster-whisper-large-v3`，不存在则为 `large-v3` |

已通过命令行参数指定的项**不会再询问**：

```powershell
# 只询问密码、地址、设备、精度、模型；用户名与端口直接采用给定值
.\.venv\Scripts\python.exe start.py --username admin --port 9000
```

全部可用参数：

| 参数 | 说明 |
| --- | --- |
| `--username` | 用户名 |
| `--password` | 密码 |
| `--host-address` | 监听地址 |
| `--port` | 端口 |
| `--device` | `cuda` / `cpu` |
| `--compute-type` | 计算精度，如 `float16`、`float32` |
| `--model` | 模型名或本地目录 |
| `--backend` | `auto` / `mlx` / `faster-whisper` |
| `--no-input` | 完全不询问，未指定项全部使用默认值 |

启动后会打印访问地址、登录信息以及实际使用的设备与精度。服务在后台运行，**不会弹出命令行窗口**，关掉启动它的终端也不会停。停止服务：

```bash
python start.py stop
```

运行日志保存在 `audio2text.log`，进程号保存在 `audio2text.pid`，当前凭据记录在 `audio2text.credentials.json`（仅作记录，下次启动不会复用它），上次参数记录在 `audio2text.last.json`（**不含密码**）；均不会提交到 Git。

> 默认使用 `--root-path /audio2text`，因此访问路径带前缀：`http://127.0.0.1:8000/audio2text/`

### 精度策略

默认使用完整、未量化的模型：

- `WHISPER_BACKEND=auto`：Apple Silicon Mac 自动选择 MLX，其他平台使用 Faster-Whisper
- MLX：Apple GPU / Metal + `float16`
- Faster-Whisper：自动检测 NVIDIA CUDA；可用时优先使用 GPU，否则使用 CPU
- CUDA 自动精度：优先 `float16`（Whisper 权重原生精度，不做量化），依次回退 `float32` / `bfloat16` / `int8_float16`
- CPU 自动精度：优先 `float32`（不做量化），依次回退 `int8_float32` / `int8`

> `auto` 不会选择 int8 量化精度，除非该设备上不存在任何非量化的可用精度。如需用精度换显存/速度，请显式指定，例如 `--compute-type int8_float16`。

## 功能

- 网页端上传录音文件（`wav/mp3/m4a/flac/mp4` 等）
- 可选择上传前压缩，关闭时直接上传原始文件
- MLX 转写期间按内部解码窗口更新网页进度
- 服务端调用 `faster_whisper.WhisperModel.transcribe()`
- 返回：
  - 纯文本（拼接）
  - 带时间戳的分段列表
  - 检测语言、时长信息

## 环境变量（可选）

鉴权不需要环境变量：`start.py` 会把用户名密码写进一次性配置文件交给后台进程读取，Cookie 签名密钥每次启动随机生成。

后端仍兼容以下环境变量，但用 `start.py` 的参数即可，无需手动设置：

- `WHISPER_BACKEND`（默认 `auto`，可选 `mlx` / `faster-whisper`）
- `WHISPER_MODEL_SIZE`（默认 `large-v3`）
- `WHISPER_DEVICE`（默认 `auto`，可选 `cuda` / `cpu`）
- `WHISPER_COMPUTE_TYPE`（默认 `auto`，也可显式设置 `float16`、`float32`、`int8` 等）

## 使用说明（网页）

1. 打开页面并登录
2. 选择音频/视频文件，设置 `beam_size`、语言、领域关键词
3. 点击”上传并转写”——文件自动分块上传（5MB/块），显示实时速度/进度/预估剩余时间
4. 上传完成后进入转写阶段，页面轮询任务进度，显示：
   - 识别语言/概率/时长
   - 转写文本
   - 分段时间戳结果
5. 转写过程中可点击”终止当前转写”
6. 刷新页面会尝试恢复上一次任务结果；若上次上传未完成则自动取消旧任务

## 部署：公网云服务器（宝塔）+ 内网算力机（audio2text）的 frp 转发

适用场景：

- 云服务器（公网、性能弱）跑宝塔/Nginx，只负责 HTTPS/路由
- 内网服务器（性能强）跑本项目 uvicorn
- 通过 frp 把云服务器的某个本地端口转发到内网的 uvicorn

### 架构

- 云服务器 A：运行 `frps`（对外/对内网机提供转发表）
- 内网服务器 B：运行 `frpc`，把本机 `127.0.0.1:8000` 映射到云服务器 A 的某个端口（例如 `18000`）
- 宝塔 Nginx：把 `/audio2text/` 反代到 `http://127.0.0.1:18000/`

### A（云服务器）准备 frps

- 放行安全组：`7000`（frps 控制端口）、`18000`（转发端口，方案示例）
- `frps.ini` 示例：

```ini
[common]
bind_port = 7000
```

启动 frps 后，等待内网机连接。

### B（内网服务器）配置 frpc

本项目目录中的 `frpc_web.toml` 示例：

```toml
serverAddr = "<云服务器A公网IP>"
serverPort = 7000

[[proxies]]
name = "audio2text_18000"
type = "tcp"
localIP = "127.0.0.1"
localPort = 8000
remotePort = 18000
```

内网机上启动：

```bash
# 1) 启动 Audio2Text（默认回环地址 + /audio2text root path）
python start.py

# 2) 再启动 frpc
frpc -c ./frpc_audio2text.toml
```

可执行 `python autostart.py install` 注册两个登录自启任务（跨平台：Windows 用计划任务，Linux 用 systemd 用户服务，macOS 用 launchd）：

```bash
python autostart.py install
```

- `Audio2Text`：登录后运行 `autostart.py` 启动服务；凭据从已忽略的 `audio2text.credentials.json` 读取，不写进任务参数。Windows 下通过 `pythonw.exe` 启动，不弹命令行窗口。
- `Audio2Text-FRP`：Windows 下通过 `pythonw.exe frp_launcher.py` 以 `CREATE_NO_WINDOW` 无窗口运行 `frpc.exe -c frpc_audio2text.toml`；Linux/macOS 直接运行 `frpc -c frpc_audio2text.toml`。
- 安装动作只注册任务，不重启当前实例；任务会在下次用户登录时运行。

> 同一个 FRP 服务端不能同时存在两个名为 `audio2text_18000` 的客户端代理。迁移客户端前，应先在旧机器执行 `sudo systemctl disable --now frpc_audio2text.service`，否则新客户端会持续报 `proxy already exists`。

### A（云服务器）宝塔 Nginx 配置

把 `/audio2text/` 反代到本机 18000（由 frps 接入并转发到内网机）：

```nginx
location ^~ /audio2text/ {
    proxy_pass http://127.0.0.1:18000/;

    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;

    client_max_body_size 4096m;
    proxy_connect_timeout 6000s;
    proxy_send_timeout 6000s;
    proxy_read_timeout 6000s;
    proxy_buffering off;
    client_body_timeout 6000s;
    proxy_request_buffering off;
}
```

### 常见排错

- 宝塔报 502 且日志含 `connect() failed (111: Connection refused)`：

  - 说明 Nginx 连接不上 upstream（例如 `127.0.0.1:18000` 没有监听）
  - 先在云服务器 A 上 `ss -ltnp | grep 18000`，确认 frps 是否在监听
  - 再看 frps/frpc 日志是否已建立 proxy
- 访问 `/audio2text/` 跳转到 `/login`（不带前缀）导致 404：

  - 多半是后端重定向写死 `/login` 或未设置 `--root-path /audio2text`
  - 本项目已修复重定向，并建议始终使用 `--root-path /audio2text`
- 上传时报 `413 Content Too Large`：

  - 这是 Nginx/宝塔限制了上传体积（不是 FastAPI 报错）
  - 在对应 `location` 或 `server` 中增大限制，例如：

```nginx
client_max_body_size 1024m;
```

## 文件结构

- `app.py`: FastAPI 后端
- `templates/index.html`: 简单前端页面
- `templates/login.html`: 登录页
- `auth.py`: 简单 Cookie Session（HMAC 签名）
- `progress.py`: 内存任务状态（进度/取消/结果）
- `start.py`: 跨平台交互式启动入口（默认全精度 `float16`）
- `autostart.py`: 登录自启入口，从本地凭据和上次参数启动服务；`install` 子命令跨平台注册登录自启（Windows 计划任务 / Linux systemd 用户服务 / macOS launchd）
- `frp_launcher.py`: 登录自启入口，无窗口启动 `frpc.exe`
- `local_server.py`: 启动器调用的实际服务进程（`serve` / `write-config`）
- `transcription_backend.py`: 后端选择与设备/精度自动决策
- `models/faster-whisper-large-v3/`: 项目内完整模型（不提交，运行时离线加载）
- `frpc_audio2text.toml`: FRP 客户端配置（不提交）
- `requirements.txt`: Python 依赖

## 接口

### 页面

- `GET /`：主页面（未登录会重定向到 `/login`）
- `GET /login`：登录页

### 登录

- `POST /api/login`：JSON `{username, password}`
- `POST /api/logout`
- `GET /api/me`：返回当前登录用户及上次任务 ID

### 异步转写（网页使用，三阶段）

**Phase 1 — 创建任务（秒返）**

- `POST /api/transcribe_async`
  - JSON body: `{ beam_size, language, initial_prompt, filename }`
  - 返回：`{ task_id }`

**Phase 2 — 分块上传**

- `POST /api/upload_chunk/{task_id}`

  - form-data: `file`（单个 5MB 分块）, `chunk`（块序号）
  - 返回：`{ ok, chunk }`
- `POST /api/upload_done/{task_id}`

  - 无 body
  - 组装所有分块 → 启动后台转写线程 → 返回 `{ ok }`

**Phase 3 — 轮询**

- `GET /api/task/{task_id}`

  - 返回：`{ task_id, status, progress, message, result? }`
  - status: `queued` → `awaiting_upload` → `running` → `done` / `error`
  - running 阶段会尽早写入 `result.language` 等 meta 信息
- `POST /api/task/{task_id}/cancel`：终止转写（协作式取消）

### 同步转写（保留接口）

- `POST /api/transcribe`
  - form-data: `file`, `beam_size`, `language`, `initial_prompt`
  - 返回：`{ text, segments, language, language_probability, duration, duration_after_vad }`
