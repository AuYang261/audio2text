import argparse
import json
import os
import secrets
from pathlib import Path
from typing import Any


def _positive_port(value: str) -> int:
    port = int(value)
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("端口必须在 1 到 65535 之间")
    return port


def _write_config(args: argparse.Namespace) -> None:
    config = {
        "username": args.username,
        "password": args.password,
        "session_secret": secrets.token_hex(32),
        "host": args.host,
        "port": args.port,
        "backend": args.backend,
        "model": args.model,
        "device": args.device,
        "compute_type": args.compute_type,
    }
    config_path = Path(args.config).resolve()
    config_path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(config_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as config_file:
        json.dump(config, config_file, ensure_ascii=False)


def _load_config(config_path: Path) -> dict[str, Any]:
    try:
        with config_path.open(encoding="utf-8") as config_file:
            config = json.load(config_file)
    finally:
        config_path.unlink(missing_ok=True)

    required = {
        "username",
        "password",
        "session_secret",
        "host",
        "port",
        "backend",
        "model",
        "device",
        "compute_type",
    }
    if not isinstance(config, dict) or not required.issubset(config):
        raise ValueError("本地启动配置无效")
    return config


def _serve(args: argparse.Namespace) -> None:
    config = _load_config(Path(args.config).resolve())

    from auth import configure_auth

    configure_auth(
        str(config["username"]),
        str(config["password"]),
        str(config["session_secret"]),
    )

    # Model settings remain compatible with the original import-time configuration.
    os.environ["WHISPER_BACKEND"] = str(config["backend"])
    os.environ["WHISPER_MODEL_SIZE"] = str(config["model"])
    os.environ["WHISPER_DEVICE"] = str(config["device"])
    os.environ["WHISPER_COMPUTE_TYPE"] = str(config["compute_type"])
    homebrew_bin = "/opt/homebrew/bin"
    current_path = os.environ.get("PATH", "/usr/bin:/bin:/usr/sbin:/sbin")
    if homebrew_bin not in current_path.split(os.pathsep):
        os.environ["PATH"] = homebrew_bin + os.pathsep + current_path

    import uvicorn
    from app import app

    uvicorn.run(
        app,
        host=str(config["host"]),
        port=_positive_port(str(config["port"])),
        root_path="/audio2text",
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Audio2Text 本地后台启动器")
    subparsers = parser.add_subparsers(dest="command", required=True)

    writer = subparsers.add_parser("write-config")
    writer.add_argument("--config", required=True)
    writer.add_argument("--username", required=True)
    writer.add_argument("--password", required=True)
    writer.add_argument("--host", required=True)
    writer.add_argument("--port", type=_positive_port, required=True)
    writer.add_argument("--backend", choices=("auto", "mlx", "faster-whisper"), required=True)
    writer.add_argument("--model", required=True)
    writer.add_argument("--device", choices=("auto", "cuda", "cpu"), default="auto")
    writer.add_argument("--compute-type", default="auto")
    writer.set_defaults(handler=_write_config)

    server = subparsers.add_parser("serve")
    server.add_argument("--config", required=True)
    server.set_defaults(handler=_serve)
    return parser


if __name__ == "__main__":
    parsed_args = _parser().parse_args()
    parsed_args.handler(parsed_args)
