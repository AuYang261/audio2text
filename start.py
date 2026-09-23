#!/usr/bin/env python3
"""Audio2Text 交互式启动器（跨平台单一入口）。

Windows / Linux / macOS 共用同一个脚本、同一套参数写法，交互式询问必要信息。

用法:
    python start.py                 交互式启动（每项回车即用默认值；密码回车则自动生成）
    python start.py stop            停止服务
    python start.py --no-input      不询问，全部使用默认值（自动化场景）
    python start.py --username bob  已指定的项不再询问，只询问其余项

默认保持全精度：计算精度 float16（Whisper 原生精度，不做量化），
模型优先使用项目内的 models/faster-whisper-large-v3（不联网）。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent
PID_FILE = PROJECT_DIR / "audio2text.pid"
LOG_FILE = PROJECT_DIR / "audio2text.log"
ERROR_LOG_FILE = PROJECT_DIR / "audio2text.error.log"
CONFIG_FILE = PROJECT_DIR / "audio2text.local.json"
CRED_FILE = PROJECT_DIR / "audio2text.credentials.json"
LAST_FILE = PROJECT_DIR / "audio2text.last.json"
LOCAL_MODEL_DIR = PROJECT_DIR / "models" / "faster-whisper-large-v3"

DEFAULTS = {
    "username": "admin",
    "host": "127.0.0.1",
    "port": 8000,
    "backend": "faster-whisper",
    "device": "cuda",
    "compute_type": "float16",
}

ROOT_PATH = "/audio2text"
SERVER_SCRIPT = "local_server.py"

# Windows 下 CREATE_NO_WINDOW：子进程完全不带控制台窗口。
# 注意不要改用 DETACHED_PROCESS —— 实测它反而会弹出一个可见的命令行窗口
# （GetConsoleWindow() 非 0，IsWindowVisible() 为 1）。POSIX 上该值为 0。
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


# --------------------------------------------------------------------------- #
# 环境探测
# --------------------------------------------------------------------------- #
def venv_python() -> Path | None:
    """定位项目内的虚拟环境解释器。"""
    if os.name == "nt":
        candidates = [
            PROJECT_DIR / ".venv" / "Scripts" / "python.exe",
            PROJECT_DIR / "env" / "Scripts" / "python.exe",
        ]
    else:
        candidates = [
            PROJECT_DIR / ".venv" / "bin" / "python",
            PROJECT_DIR / "env" / "bin" / "python",
        ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


def reexec_in_venv() -> None:
    """若当前不是用虚拟环境解释器运行，则切换过去（保证依赖可用）。"""
    if os.environ.get("AUDIO2TEXT_REEXEC") == "1":
        return
    target = venv_python()
    if target is None:
        return
    try:
        if Path(sys.executable).resolve() == target.resolve():
            return
    except OSError:
        return
    os.environ["AUDIO2TEXT_REEXEC"] = "1"
    os.execv(str(target), [str(target), str(Path(__file__).resolve()), *sys.argv[1:]])


def detect_device() -> tuple[str, str]:
    """检测可用算力，返回 (device, 人类可读说明)。"""
    try:
        sys.path.insert(0, str(PROJECT_DIR))
        from transcription_backend import _cuda_runtime_error  # type: ignore

        error = _cuda_runtime_error()
        if error is None:
            import ctranslate2  # type: ignore

            count = ctranslate2.get_cuda_device_count()
            return "cuda", f"CUDA 可用（{count} 个设备）"
        return "cpu", f"回退 CPU（{error}）"
    except Exception as exc:  # 依赖缺失或运行库异常
        return "cpu", f"回退 CPU（{type(exc).__name__}: {exc}）"


def supported_compute_types(device: str) -> list[str]:
    try:
        import ctranslate2  # type: ignore

        return sorted(ctranslate2.get_supported_compute_types(device))
    except Exception:
        return []


def detect_model() -> str:
    if LOCAL_MODEL_DIR.is_dir():
        return str(LOCAL_MODEL_DIR)
    return "large-v3"


# --------------------------------------------------------------------------- #
# 交互询问
# --------------------------------------------------------------------------- #
def ask(label: str, default: str | None, no_input: bool) -> str:
    """询问一项；回车沿用默认值；无法读取输入时也沿用默认值。"""
    hint = f" [{default}]" if default else ""
    if no_input:
        print(f"{label}{hint}: {default if default is not None else ''}")
        return default or ""
    try:
        answer = input(f"{label}{hint}: ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return default or ""
    return answer or (default or "")


def ask_password(no_input: bool, username: str) -> str:
    """密码每次都问；回车则自动生成一个新的，不去复用上次保存的。"""
    if no_input:
        password = generate_and_save_password(username)
        print(f"密码 [自动生成]: {password}")
        return password

    # 必须 flush：stdout 是行缓冲的，print(..., end="") 没有换行就不会刷出去，
    # 而 getpass 直接从控制台读键，于是“密码 [回车=自动生成]:”一直留在缓冲区里，
    # 用户只看到一个空光标，像是提示被藏起来了。（ask() 用 input() 自带刷新，所以只有这里会这样。）
    print("密码 [回车=自动生成]: ", end="", flush=True)
    try:
        if sys.stdin is not None and sys.stdin.isatty():
            import getpass

            typed = getpass.getpass("").strip()
        else:
            # 非交互终端（管道/重定向）：getpass 在 Windows 上直接读控制台，
            # 会绕开 stdin 而阻塞，这里改用普通读取。
            typed = input().strip()
    except (EOFError, KeyboardInterrupt):
        print()
        typed = ""
    except Exception as exc:
        # 隐藏输入在极少数环境（拿不到控制台句柄）会失败。退回明文读取并说明，
        # 而不是静默换成随机密码——否则用户以为输了却没生效。
        print(f"\n（隐藏输入不可用：{type(exc).__name__}，改为明文读取）", file=sys.stderr)
        try:
            typed = input().strip()
        except (EOFError, KeyboardInterrupt):
            print()
            typed = ""

    if typed:
        save_password(username, typed)
        return typed

    password = generate_and_save_password(username)
    print(f"已生成新密码：{password}")
    return password


def load_last() -> dict:
    """读取上次成功启动时用的参数；没有或读不动都当作没有。"""
    try:
        data = json.loads(LAST_FILE.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_last(settings: dict) -> None:
    # 密码永远不写进这个文件；在这里再挡一次，免得调用方漏了过滤。
    data = {k: v for k, v in settings.items() if k != "password"}
    try:
        LAST_FILE.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",  # 不带 BOM
        )
    except OSError:
        pass


def _model_usable(value: str) -> bool:
    """上次用的模型还能不能用：像路径但已经不存在，就退回自动检测的结果。"""
    if not value:
        return False
    if ("/" in value or "\\" in value) and not Path(value).exists():
        return False
    return True


def save_password(username: str, password: str) -> None:
    """把凭据写入本地文件，仅作记录，下次启动不会复用它。"""
    try:
        CRED_FILE.write_text(
            json.dumps({"username": username, "password": password}),
            encoding="utf-8",  # 不带 BOM
        )
    except OSError:
        pass


def generate_and_save_password(username: str) -> str:
    import secrets
    import string

    alphabet = string.ascii_letters + string.digits
    password = "".join(secrets.choice(alphabet) for _ in range(14))
    save_password(username, password)
    return password


# --------------------------------------------------------------------------- #
# 进程管理
# --------------------------------------------------------------------------- #
def read_pid() -> int | None:
    if not PID_FILE.exists():
        return None
    try:
        return int(PID_FILE.read_text().strip())
    except (OSError, ValueError):
        return None


def process_command(pid: int) -> str:
    """取指定 pid 的完整命令行，用于确认它确实属于本项目。"""
    try:
        if os.name == "nt":
            completed = subprocess.run(
                [
                    "powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                    f"(Get-CimInstance Win32_Process -Filter 'ProcessId={pid}')"
                    ".CommandLine",
                ],
                capture_output=True, text=True, timeout=20,
                creationflags=NO_WINDOW,
            )
            return completed.stdout.strip()
        completed = subprocess.run(
            ["ps", "-p", str(pid), "-o", "command="],
            capture_output=True, text=True, timeout=20,
        )
        return completed.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def pid_alive(pid: int) -> bool:
    if os.name == "nt":
        completed = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True, text=True, creationflags=NO_WINDOW,
        )
        return str(pid) in completed.stdout
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def belongs_to_project(pid: int) -> bool:
    return f"{PROJECT_DIR / SERVER_SCRIPT} serve" in process_command(pid)


def stop_server() -> int:
    pid = read_pid()
    if pid is None or not pid_alive(pid):
        PID_FILE.unlink(missing_ok=True)
        CONFIG_FILE.unlink(missing_ok=True)
        print("服务未运行。")
        return 0

    if not belongs_to_project(pid):
        print(f"PID {pid} 不属于本项目（{PROJECT_DIR / SERVER_SCRIPT}），已拒绝停止。", file=sys.stderr)
        return 1

    if os.name == "nt":
        # /T 连子进程一起结束：uv 建的 venv 里 .venv\Scripts\python.exe 只是个启动器，
        # 真正跑服务、占着端口的是它下面那个基础解释器进程。
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                       capture_output=True, creationflags=NO_WINDOW)
    else:
        os.kill(pid, 15)

    for _ in range(20):
        if not pid_alive(pid):
            PID_FILE.unlink(missing_ok=True)
            CONFIG_FILE.unlink(missing_ok=True)
            print("服务已停止。")
            return 0
        time.sleep(0.5)

    print(f"服务未能在 10 秒内停止（PID: {pid}）。", file=sys.stderr)
    return 1


def write_config(python: Path, settings: dict) -> None:
    subprocess.run(
        [
            str(python), str(PROJECT_DIR / SERVER_SCRIPT), "write-config",
            "--config", str(CONFIG_FILE),
            "--username", settings["username"],
            "--password", settings["password"],
            "--host", settings["host"],
            "--port", str(settings["port"]),
            "--backend", settings["backend"],
            "--model", settings["model"],
            "--device", settings["device"],
            "--compute-type", settings["compute_type"],
        ],
        check=True,
    )


def spawn_server(python: Path) -> int:
    command = [str(python), str(PROJECT_DIR / SERVER_SCRIPT), "serve", "--config", str(CONFIG_FILE)]
    with open(LOG_FILE, "w", encoding="utf-8") as log, \
            open(ERROR_LOG_FILE, "w", encoding="utf-8") as errlog:
        if os.name == "nt":
            # 用 CREATE_NO_WINDOW 而不是 DETACHED_PROCESS：后者会弹出可见的命令行窗口。
            # 子进程自带一个隐藏控制台，因此关闭启动它的终端不会把它带走。
            process = subprocess.Popen(
                command, cwd=str(PROJECT_DIR), stdout=log, stderr=errlog,
                stdin=subprocess.DEVNULL, creationflags=NO_WINDOW | 0x00000200,
            )
        else:
            process = subprocess.Popen(
                command, cwd=str(PROJECT_DIR), stdout=log, stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL, start_new_session=True,
            )
    return process.pid


def wait_ready(port: int, seconds: float = 20.0) -> bool:
    url = f"http://127.0.0.1:{port}{ROOT_PATH}/login"
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return True
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(0.5)
    return False


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #
def build_settings(args: argparse.Namespace) -> dict:
    no_input = args.no_input
    last = load_last()

    print("Audio2Text 启动配置" + ("（直接回车使用默认值）" if not no_input else "（--no-input，全部使用默认值）"))
    print("=" * 58)

    python = venv_python()
    print(f"Python 环境 : {python if python else '未找到（将使用当前解释器）'}")

    detected_device, device_note = detect_device()
    detected_model = detect_model()
    print(f"算力检测    : {device_note}")
    print(f"模型路径    : {detected_model}")
    if last:
        print(f"上次参数    : 已载入 {LAST_FILE.name}")
    print("-" * 58)

    # 默认值优先级：命令行 > 上次使用的 > 自动检测/内置默认。
    device_default = last.get("device") if last.get("device") in ("cuda", "cpu") else detected_device
    model_default = last.get("model") if _model_usable(str(last.get("model", ""))) else detected_model

    username = args.username or ask("用户名", last.get("username") or DEFAULTS["username"], no_input)
    password = args.password or ask_password(no_input, username)
    host = args.host_address or ask("监听地址", last.get("host") or DEFAULTS["host"], no_input)
    port_default = last.get("port") or DEFAULTS["port"]
    port_raw = args.port if args.port is not None else ask("端口", str(port_default), no_input)
    try:
        port = int(port_raw)
    except (TypeError, ValueError):
        print(f"端口无效：{port_raw}", file=sys.stderr)
        raise SystemExit(1)

    device = args.device or ask("设备", device_default, no_input)
    device = device.strip().lower()
    if device not in {"cuda", "cpu"}:
        print(f"设备必须是 cuda 或 cpu：{device}", file=sys.stderr)
        raise SystemExit(1)

    available = supported_compute_types(device)
    compute_default = DEFAULTS["compute_type"] if DEFAULTS["compute_type"] in available else (
        available[0] if available else DEFAULTS["compute_type"]
    )
    if device == "cpu" and "float16" not in available:
        compute_default = "float32"
    # 上次用的精度如果当前设备仍支持就继续沿用，否则回到上面的自动选择，
    # 免得换了机器还拿着一个跑不了的精度当默认值。
    if last.get("compute_type") in available:
        compute_default = last["compute_type"]
    compute_type = args.compute_type or ask("计算精度", compute_default, no_input)
    compute_type = compute_type.strip().lower()
    if available and compute_type not in available:
        print(f"{device} 不支持计算精度 {compute_type}；可用：{', '.join(available)}", file=sys.stderr)
        raise SystemExit(1)

    model = args.model or ask("模型", model_default, no_input)
    print("-" * 58)

    if "int8" in compute_type:
        print(f"警告：计算精度 {compute_type} 含 int8 量化，会降低识别精度。", file=sys.stderr)

    return {
        "username": username,
        "password": password,
        "host": host,
        "port": port,
        "backend": args.backend or last.get("backend") or DEFAULTS["backend"],
        "device": device,
        "compute_type": compute_type,
        "model": model,
    }


def start(args: argparse.Namespace) -> int:
    existing = read_pid()
    if existing is not None and pid_alive(existing) and belongs_to_project(existing):
        print(f"服务已在运行（PID: {existing}）。如需重启请先：python start.py stop", file=sys.stderr)
        return 1
    if existing is not None:
        PID_FILE.unlink(missing_ok=True)

    settings = build_settings(args)

    python = venv_python() or Path(sys.executable)
    if not python.exists():
        print(f"未找到 Python 解释器：{python}", file=sys.stderr)
        print("请先创建 .venv 并安装 requirements.txt。", file=sys.stderr)
        return 1

    write_config(python, settings)
    pid = spawn_server(python)

    if not wait_ready(settings["port"]):
        print("服务启动失败，日志如下：", file=sys.stderr)
        for path in (ERROR_LOG_FILE, LOG_FILE):
            if path.exists():
                print(f"--- {path.name} ---", file=sys.stderr)
                print(path.read_text(encoding="utf-8", errors="replace")[:4000], file=sys.stderr)
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(pid), "/F"],
                               capture_output=True, creationflags=NO_WINDOW)
            else:
                os.kill(pid, 15)
        except OSError:
            pass
        PID_FILE.unlink(missing_ok=True)
        CONFIG_FILE.unlink(missing_ok=True)
        return 1

    PID_FILE.write_text(str(pid), encoding="utf-8")
    # 只在启动成功后缓存，避免把打错的端口之类记成下次的默认值。
    # 密码不缓存，它每次都要问。
    save_last({k: v for k, v in settings.items() if k != "password"})

    print("服务已在后台运行（PID: %d）。" % pid)
    print(f"监听地址：{settings['host']}:{settings['port']}")
    print(f"本机访问：http://127.0.0.1:{settings['port']}{ROOT_PATH}/")
    print(f"登录信息：{settings['username']} / {settings['password']}")
    print(f"设备参数：{settings['device']}；计算精度：{settings['compute_type']}")
    print(f"转写模型：{settings['model']}")
    print(f"日志文件：{LOG_FILE}")
    print("停止服务：python start.py stop")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Audio2Text 交互式启动器（跨平台）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("action", nargs="?", default="start", choices=("start", "stop"),
                        help="start（默认）或 stop")
    parser.add_argument("--username")
    parser.add_argument("--password")
    parser.add_argument("--host-address", dest="host_address")
    parser.add_argument("--port", type=int)
    parser.add_argument("--backend", choices=("auto", "mlx", "faster-whisper"))
    parser.add_argument("--model")
    parser.add_argument("--device", choices=("cuda", "cpu"))
    parser.add_argument("--compute-type", dest="compute_type")
    parser.add_argument("--no-input", action="store_true",
                        help="不进行交互询问，未指定的项全部使用默认值")
    args = parser.parse_args()

    if args.action == "stop":
        return stop_server()
    return start(args)


if __name__ == "__main__":
    reexec_in_venv()
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n已取消。")
        sys.exit(130)
