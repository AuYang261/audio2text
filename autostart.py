#!/usr/bin/env python3
"""Windows 登录自启入口：复用本地凭据和上次成功启动参数。"""
from __future__ import annotations

import argparse
import json
import sys

import start as launcher


def main() -> int:
    try:
        credentials = json.loads(launcher.CRED_FILE.read_text(encoding="utf-8-sig"))
        username = str(credentials["username"])
        password = str(credentials["password"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"无法读取自启凭据：{exc}", file=sys.stderr)
        return 1

    args = argparse.Namespace(
        action="start",
        username=username,
        password=password,
        host_address=None,
        port=None,
        backend=None,
        model=None,
        device=None,
        compute_type=None,
        no_input=True,
    )
    return launcher.start(args)


if __name__ == "__main__":
    launcher.reexec_in_venv()
    sys.exit(main())
