#!/bin/sh
set -eu
umask 077

PROJECT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$PROJECT_DIR"

PYTHON_BIN="$PROJECT_DIR/.venv/bin/python"
PID_FILE="$PROJECT_DIR/audio2text.pid"
LOG_FILE="$PROJECT_DIR/audio2text.log"
CONFIG_FILE="$PROJECT_DIR/audio2text.local.json"

usage() {
    echo "用法: $0 --username <用户名> --password <密码> [--host <地址>] [--port <端口>] [--backend <auto|mlx|faster-whisper>] [--model <模型>] [--device <auto|cuda|cpu>] [--compute-type <精度>]" >&2
    echo "停止: $0 stop" >&2
}

stop_server() {
    if [ ! -f "$PID_FILE" ]; then
        rm -f "$CONFIG_FILE"
        echo "服务未运行。"
        return 0
    fi

    SERVER_PID=$(sed -n '1p' "$PID_FILE")
    case "$SERVER_PID" in
        ''|*[!0-9]*)
            rm -f "$PID_FILE" "$CONFIG_FILE"
            echo "PID 文件无效，服务未运行。"
            return 0
            ;;
    esac

    if ! kill -0 "$SERVER_PID" 2>/dev/null; then
        rm -f "$PID_FILE" "$CONFIG_FILE"
        echo "服务未运行。"
        return 0
    fi

    SERVER_COMMAND=$(ps -p "$SERVER_PID" -o command= 2>/dev/null || true)
    case "$SERVER_COMMAND" in
        *"$PROJECT_DIR/local_server.py serve"*) ;;
        *)
            echo "PID ${SERVER_PID} 不属于本项目，已拒绝停止。" >&2
            return 1
            ;;
    esac

    kill "$SERVER_PID"
    for _attempt in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
        if ! kill -0 "$SERVER_PID" 2>/dev/null; then
            rm -f "$PID_FILE" "$CONFIG_FILE"
            echo "服务已停止。"
            return 0
        fi
        sleep 0.5
    done

    echo "服务未能在 10 秒内停止（PID: ${SERVER_PID}）。" >&2
    return 1
}

if [ "${1:-}" = "stop" ]; then
    [ "$#" -eq 1 ] || { usage; exit 1; }
    stop_server
    exit $?
fi

USERNAME=""
PASSWORD=""
HOST="0.0.0.0"
PORT="8000"
BACKEND="auto"
MODEL_SIZE="large-v3"
DEVICE="auto"
COMPUTE_TYPE="auto"

while [ "$#" -gt 0 ]; do
    case "$1" in
        --username)
            [ "$#" -ge 2 ] || { usage; exit 1; }
            USERNAME="$2"
            shift 2
            ;;
        --password)
            [ "$#" -ge 2 ] || { usage; exit 1; }
            PASSWORD="$2"
            shift 2
            ;;
        --host)
            [ "$#" -ge 2 ] || { usage; exit 1; }
            HOST="$2"
            shift 2
            ;;
        --port)
            [ "$#" -ge 2 ] || { usage; exit 1; }
            PORT="$2"
            shift 2
            ;;
        --backend)
            [ "$#" -ge 2 ] || { usage; exit 1; }
            BACKEND="$2"
            shift 2
            ;;
        --model)
            [ "$#" -ge 2 ] || { usage; exit 1; }
            MODEL_SIZE="$2"
            shift 2
            ;;
        --device)
            [ "$#" -ge 2 ] || { usage; exit 1; }
            DEVICE="$2"
            shift 2
            ;;
        --compute-type)
            [ "$#" -ge 2 ] || { usage; exit 1; }
            COMPUTE_TYPE="$2"
            shift 2
            ;;
        *)
            usage
            exit 1
            ;;
    esac
done

if [ -z "$USERNAME" ] || [ -z "$PASSWORD" ]; then
    usage
    exit 1
fi

if [ ! -x "$PYTHON_BIN" ]; then
    echo "未找到 Python 环境：${PYTHON_BIN}" >&2
    echo "请先在项目目录创建 .venv 并安装 requirements.txt。" >&2
    exit 1
fi

if [ -f "$PID_FILE" ]; then
    EXISTING_PID=$(sed -n '1p' "$PID_FILE")
    case "$EXISTING_PID" in
        ''|*[!0-9]*) rm -f "$PID_FILE" ;;
        *)
            if kill -0 "$EXISTING_PID" 2>/dev/null; then
                EXISTING_COMMAND=$(ps -p "$EXISTING_PID" -o command= 2>/dev/null || true)
                case "$EXISTING_COMMAND" in
                    *"$PROJECT_DIR/local_server.py serve"*)
                        echo "服务已在运行（PID: ${EXISTING_PID}）。" >&2
                        exit 1
                        ;;
                esac
            fi
            rm -f "$PID_FILE"
            ;;
    esac
fi

"$PYTHON_BIN" "$PROJECT_DIR/local_server.py" write-config \
    --config "$CONFIG_FILE" \
    --username "$USERNAME" \
    --password "$PASSWORD" \
    --host "$HOST" \
    --port "$PORT" \
    --backend "$BACKEND" \
    --model "$MODEL_SIZE" \
    --device "$DEVICE" \
    --compute-type "$COMPUTE_TYPE"

: >"$LOG_FILE"
chmod 600 "$LOG_FILE"
nohup "$PYTHON_BIN" "$PROJECT_DIR/local_server.py" serve --config "$CONFIG_FILE" \
    >>"$LOG_FILE" 2>&1 </dev/null &
SERVER_PID=$!
printf '%s\n' "$SERVER_PID" >"$PID_FILE"

for _attempt in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
    if ! kill -0 "$SERVER_PID" 2>/dev/null; then
        rm -f "$CONFIG_FILE"
        echo "服务启动失败，日志如下：" >&2
        sed -n '1,80p' "$LOG_FILE" >&2
        exit 1
    fi
    if curl -fsS "http://127.0.0.1:$PORT/audio2text/login" >/dev/null 2>&1; then
        echo "服务已在后台运行（PID: ${SERVER_PID}）。"
        echo "监听地址：${HOST}:${PORT}"
        echo "本机访问：http://127.0.0.1:$PORT/audio2text/"
        echo "日志文件：${LOG_FILE}"
        exit 0
    fi
    sleep 0.5
done

kill "$SERVER_PID" 2>/dev/null || true
rm -f "$PID_FILE" "$CONFIG_FILE"
echo "服务启动超时，请查看日志：${LOG_FILE}" >&2
exit 1
