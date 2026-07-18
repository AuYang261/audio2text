import asyncio
import os
from pathlib import Path

os.environ.setdefault("APP_USERNAME", "tester")
os.environ.setdefault("APP_PASSWORD", "test-password")
os.environ.setdefault("APP_SESSION_SECRET", "test-session-secret")

import app as app_module
from progress import cancel, new_task


def test_static_scope_with_uvicorn_root_path_is_normalized():
    captured = []

    async def inner(scope, _receive, _send):
        captured.append(scope)

    middleware = app_module._StripPrefixMiddleware(inner)
    scope = {
        "type": "http",
        "path": "/audio2text/static/js/media-preprocessor.js",
        "raw_path": b"/audio2text/static/js/media-preprocessor.js",
        "root_path": "/audio2text",
        "headers": [],
    }

    asyncio.run(middleware(scope, None, None))

    assert captured[0]["path"] == "/static/js/media-preprocessor.js"
    assert captured[0]["root_path"] == ""


def test_upload_done_does_not_start_worker_for_cancelled_task(monkeypatch, tmp_path):
    task = new_task()
    (tmp_path / "chunk_000000").write_bytes(b"audio")
    task.params = {
        "upload_dir": str(tmp_path),
        "filename": "recording.ogg",
        "chunks_received": [0],
    }
    cancel(task.task_id)

    started = []
    monkeypatch.setattr(app_module, "get_logged_in_user", lambda _request: "tester")
    monkeypatch.setattr(
        app_module.threading,
        "Thread",
        lambda *args, **kwargs: started.append((args, kwargs)),
    )

    response = asyncio.run(app_module.api_upload_done(object(), task.task_id))

    assert response.status_code == 400
    assert b"cancel" in response.body or "取消".encode() in response.body
    assert started == []
    assert not Path(tmp_path, "upload.ogg").exists()
