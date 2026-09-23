import hmac
import os
from typing import Optional

from fastapi import Request


def _env(key: str, default: str) -> str:
    v = os.getenv(key)
    return v if v not in (None, "") else default


APP_USERNAME = _env("APP_USERNAME", "").split(",")
APP_PASSWORD = _env("APP_PASSWORD", "").split(",")
SESSION_COOKIE_NAME = _env("APP_SESSION_COOKIE", "whisper_session")
SESSION_SECRET = _env("APP_SESSION_SECRET", "")


def configure_auth(username: str, password: str, session_secret: str) -> None:
    """Configure one local account without exposing credentials in the environment."""
    if not username or not password or not session_secret:
        raise ValueError("用户名、密码和会话密钥不能为空")

    global APP_USERNAME, APP_PASSWORD, SESSION_SECRET
    APP_USERNAME = [username]
    APP_PASSWORD = [password]
    SESSION_SECRET = session_secret


def _ensure_configured() -> None:
    if not any(APP_USERNAME) or not any(APP_PASSWORD) or not SESSION_SECRET:
        raise RuntimeError("登录配置缺失，请使用 start.py 启动并传入用户名和密码")


def _sign(username: str) -> str:
    _ensure_configured()
    msg = username.encode("utf-8")
    key = SESSION_SECRET.encode("utf-8")
    return hmac.new(key, msg, digestmod="sha256").hexdigest()


def make_session_value(username: str) -> str:
    return f"{username}.{_sign(username)}"


def verify_session_value(value: str) -> Optional[str]:
    try:
        username, sig = value.split(".", 1)
    except ValueError:
        return None

    expected = _sign(username)
    if hmac.compare_digest(sig, expected):
        return username

    return None


def verify_credentials(username: str, password: str) -> bool:
    _ensure_configured()
    for u, p in zip(APP_USERNAME, APP_PASSWORD):
        if hmac.compare_digest(username, u) and hmac.compare_digest(password, p):
            return True
    return False

def get_logged_in_user(request: Request) -> Optional[str]:
    v = request.cookies.get(SESSION_COOKIE_NAME)
    if not v:
        return None
    return verify_session_value(v)
