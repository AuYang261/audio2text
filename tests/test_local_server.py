import argparse
import json
import sys
from types import SimpleNamespace

import local_server


def _write_args(config_path, *extra):
    return local_server._parser().parse_args(
        [
            "write-config",
            "--config",
            str(config_path),
            "--username",
            "tester",
            "--password",
            "secret",
            "--host",
            "127.0.0.1",
            "--port",
            "8000",
            "--backend",
            "auto",
            "--model",
            "large-v3",
            *extra,
        ]
    )


def test_default_local_config_uses_automatic_device_and_compute_type(tmp_path):
    config_path = tmp_path / "audio2text.local.json"
    args = _write_args(config_path)

    args.handler(args)

    config = json.loads(config_path.read_text(encoding="utf-8"))
    assert config["device"] == "auto"
    assert config["compute_type"] == "auto"


def test_server_applies_configured_device_and_compute_type(tmp_path, monkeypatch):
    config_path = tmp_path / "audio2text.local.json"
    config_path.write_text(
        json.dumps(
            {
                "username": "tester",
                "password": "secret",
                "session_secret": "session-secret",
                "host": "127.0.0.1",
                "port": 8000,
                "backend": "faster-whisper",
                "model": "large-v3",
                "device": "cuda",
                "compute_type": "int8_float16",
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setitem(
        sys.modules,
        "auth",
        SimpleNamespace(configure_auth=lambda *_args: None),
    )
    monkeypatch.setitem(sys.modules, "app", SimpleNamespace(app=object()))
    monkeypatch.setitem(sys.modules, "uvicorn", SimpleNamespace(run=lambda *_args, **_kwargs: None))
    monkeypatch.delenv("WHISPER_DEVICE", raising=False)
    monkeypatch.delenv("WHISPER_COMPUTE_TYPE", raising=False)

    local_server._serve(argparse.Namespace(config=str(config_path)))

    assert local_server.os.environ["WHISPER_DEVICE"] == "cuda"
    assert local_server.os.environ["WHISPER_COMPUTE_TYPE"] == "int8_float16"
