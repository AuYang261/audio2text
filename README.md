# Audio2Text Web Demo

*本项目基本由 VSCode Copilot with GPT5.2 完成（Vibe coding 大法好）*

> 语音转写后端会自动适配平台：Apple Silicon Mac 优先使用 **MLX Whisper + Metal**，其他平台继续使用 **Faster-Whisper**。

[![GitHub](https://img.shields.io/badge/GitHub-SYSTRAN%2Ffaster--whisper-181717?logo=github&logoColor=white)](https://github.com/SYSTRAN/faster-whisper)
[![Hugging Face](https://img.shields.io/badge/Hugging%20Face-Systran/faster--whisper--large--v3-FFD21E?logo=huggingface&logoColor=black)](https://huggingface.co/Systran/faster-whisper-large-v3)

这是一个本地语音转文字网页：上传音频/视频文件，然后在浏览器里拿到转写文本（含时间戳分段）。

## Linux / macOS 运行

`run_web.sh` 默认监听 `0.0.0.0`，本机和局域网均可访问（是否能从公网访问取决于路由器、防火墙和端口映射）。Apple Silicon Mac 会自动选择 MLX：

```bash
/opt/homebrew/bin/python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt

./run_web.sh --username admin --password '请设置自己的密码'
```

脚本通过 `nohup` 在后台启动服务。启动后访问：`http://127.0.0.1:8000/audio2text/`。

停止服务：

```bash
./run_web.sh stop
```

用户名和密码只通过启动参数传入，无需设置环境变量。脚本会生成权限仅限当前用户的一次性配置，后台进程读取后立即删除。运行日志保存在 `audio2text.log`，进程号保存在 `audio2text.pid`；二者均不会提交到 Git。

本地启动脚本默认使用完整、未量化的 `large-v3`：

- `WHISPER_BACKEND=auto`：Apple Silicon Mac 自动选择 MLX，其他平台使用 Faster-Whisper
- MLX：Apple GPU / Metal + `float16`
- Faster-Whisper：自动检测 NVIDIA CUDA；可用时优先使用 GPU，否则使用 CPU
- CUDA 自动精度：优先 `int8_float16`，再根据显卡能力回退
- CPU 自动精度：优先 `int8`

如需手动指定，可使用 `--device cuda|cpu`、`--compute-type <精度>`、`--backend mlx|faster-whisper`；也可用 `--port` 和 `--model` 修改端口与模型。显式指定 `--device cuda` 时，如果 CUDA 运行库不可用，服务会在启动阶段直接报错。

## Windows 运行

先创建环境并安装依赖，然后使用 PowerShell 启动：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\run_web.ps1 -Username admin -Password '请设置自己的密码'
```

停止服务：

```powershell
.\run_web.ps1 -Stop
```

Windows 脚本使用相同的自动硬件策略，也支持显式参数，例如：

```powershell
.\run_web.ps1 -Username admin -Password '请设置自己的密码' -Device cuda -ComputeType int8_float16 -Model large-v3
```

## 功能

- 网页端上传录音文件（`wav/mp3/m4a/flac/mp4` 等）
- 可选择上传前压缩，关闭时直接上传原始文件
- MLX 转写期间按内部解码窗口更新网页进度
- 服务端调用 `faster_whisper.WhisperModel.transcribe()`
- 返回：
  - 纯文本（拼接）
  - 带时间戳的分段列表
  - 检测语言、时长信息

## 安装

建议使用虚拟环境。

## 运行

### 1) 安装依赖

- Python 依赖：见 `requirements.txt`
- 系统依赖：建议安装 FFmpeg（用于解码 m4a/mp3 等）

### 2) 配置鉴权（必须）

Linux/macOS 使用 `run_web.sh --username <用户名> --password <密码>`；Windows 使用 `run_web.ps1 -Username <用户名> -Password <密码>`。无需设置鉴权环境变量，Cookie 签名密钥由脚本在每次启动时自动随机生成。

### 3) 启动服务

项目提供了脚本：

- `run_web.sh`：Linux/macOS 后台启动脚本
- `run_web.ps1`：Windows 后台启动脚本

> 当前默认使用 `--root-path /audio2text`，方便后续挂到站点子路径。

启动后访问（本机）：

- `http://127.0.0.1:8000/audio2text/`

后端仍兼容以下环境变量，但使用启动参数即可，无需手动设置：

- `WHISPER_BACKEND`（默认 `auto`，可选 `mlx` / `faster-whisper`）
- `WHISPER_MODEL_SIZE`（默认 `large-v3`）
- `WHISPER_DEVICE`（默认 `auto`，可选 `cuda` / `cpu`）
- `WHISPER_COMPUTE_TYPE`（默认 `auto`，也可显式设置 `int8_float16`、`float16`、`int8` 等）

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
# 1) 先启动 uvicorn（建议回环 + root-path）
uvicorn app:app --host 127.0.0.1 --port 8000 --root-path /audio2text

# 2) 再启动 frpc
frpc -c ./frpc_web.toml
```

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
- `run_web.sh`: Linux/macOS 后台启动脚本
- `run_web.ps1`: Windows 后台启动脚本
- `frpc_web.toml`: FRP 客户端示例配置（内网服务器使用）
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
