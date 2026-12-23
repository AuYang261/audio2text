#!/usr/bin/env python3
"""Windows 登录自启入口：通过 pythonw 无窗口启动 frpc 客户端。"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FRPC = ROOT / "frpc.exe"
CONFIG = ROOT / "frpc_audio2text.toml"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def main() -> int:
    if not FRPC.is_file():
        return 1
    proc = subprocess.Popen(
        [str(FRPC), "-c", str(CONFIG)],
        cwd=str(ROOT),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=CREATE_NO_WINDOW,
    )
    return proc.wait()


if __name__ == "__main__":
    sys.exit(main())
