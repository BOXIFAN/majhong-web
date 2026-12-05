"""站内安全回跳地址解析，供登录、主题、语言与留言板路由复用。"""

from __future__ import annotations

from urllib.parse import urlsplit

from flask import request, url_for


def same_site_path(
    candidate: str | None,
    *,
    blocklist: tuple[str, ...] = (),
    blocked_prefixes: tuple[str, ...] = (),
) -> str | None:
    """把候选地址归一化为站内相对路径；站外或非法地址返回 ``None``。

    接受站内相对路径（如 ``/board/new?x=1``）以及同站绝对 URL（用于 Referer 兜底），
    拒绝 ``//evil.com``、``/\\evil.com``、控制字符与其它主机。
    """
    if not candidate:
        return None
    candidate = candidate.strip()
    if not candidate or any(ch in candidate for ch in ("\r", "\n")):
        return None
    parts = urlsplit(candidate)
    if parts.scheme not in ("", "http", "https"):
        return None
    if parts.netloc not in ("", request.host):
        return None
    path = parts.path or "/"
    if not path.startswith("/") or path.startswith("//") or path.startswith("/\\"):
        return None
    if path in blocklist or any(path.startswith(prefix) for prefix in blocked_prefixes):
        return None
    result = f"{path}?{parts.query}" if parts.query else path
    if parts.fragment and all(ch.isalnum() or ch in "-_" for ch in parts.fragment):
        result = f"{result}#{parts.fragment}"
    return result


def safe_next_url(
    candidate: str | None,
    *,
    fallback: str | None = None,
    blocklist: tuple[str, ...] = (),
    blocked_prefixes: tuple[str, ...] = (),
) -> str:
    """解析站内回跳地址，非法或缺失时回退到 ``fallback``（默认首页）。"""
    target = same_site_path(
        candidate,
        blocklist=blocklist,
        blocked_prefixes=blocked_prefixes,
    )
    if target:
        return target
    return fallback if fallback is not None else url_for("index")
