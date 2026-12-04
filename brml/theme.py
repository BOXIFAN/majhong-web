"""站点主题：解析当前请求使用的主题，并给出主题相关的静态资源清单。

主题只影响 Web 端（`templates/base.html`）；PWA（`/app`，`templates/app_shell.html`）
有自己独立的浅色 / 深色切换，不走这里。

解析顺序：
1. 查询参数 `?theme=`（一次性预览，不写 cookie，方便截图与分享链接）；
2. cookie `brml_theme`（由 `/theme/<name>` 写入，游客与登录用户都生效）；
3. 默认主题 `default`（现站薄荷风格）。
"""

from __future__ import annotations

from urllib.parse import quote, urlencode, urlsplit

from flask import request, url_for

DEFAULT_THEME = "default"
PRESS_THEME = "press"
THEMES = (DEFAULT_THEME, PRESS_THEME)

THEME_COOKIE = "brml_theme"
THEME_QUERY_KEY = "theme"
THEME_COOKIE_MAX_AGE = 60 * 60 * 24 * 365  # 一年

# 每个主题在 base.html 中加载的样式分片；元组顺序即层叠顺序，必须在
# static/style.css 与 static/report/*.css 之后加载。
THEME_STYLESHEETS: dict[str, tuple[str, ...]] = {
    DEFAULT_THEME: (),
    PRESS_THEME: (
        "press/00-press-tokens.css",
        "press/10-press-shell.css",
        "press/20-press-home.css",
        "press/30-press-leaderboard.css",
        "press/40-press-matches.css",
        "press/50-press-account.css",
        "press/60-press-community.css",
        "press/70-press-admin.css",
    ),
}

# <meta name="theme-color"> 与浏览器 UI 配色。
THEME_COLORS = {
    DEFAULT_THEME: "#f4f6f2",
    PRESS_THEME: "#f2ecdf",
}


def normalize_theme(name: str | None) -> str | None:
    """只接受已登记的主题名，其余一律视为未知。"""
    if not name:
        return None
    candidate = name.strip().lower()
    return candidate if candidate in THEMES else None


def resolve_theme() -> str:
    """返回当前请求的主题名；未知值一律回退到默认主题。"""
    from_query = normalize_theme(request.args.get(THEME_QUERY_KEY))
    if from_query:
        return from_query
    from_cookie = normalize_theme(request.cookies.get(THEME_COOKIE))
    if from_cookie:
        return from_cookie
    return DEFAULT_THEME


def theme_switch_url(target: str) -> str:
    """主题切换链接：写 cookie 后回到当前页面，并丢掉一次性的 `theme` 参数。"""
    kept = {key: value for key, value in request.args.items() if key != THEME_QUERY_KEY}
    next_url = request.path + (f"?{urlencode(kept)}" if kept else "")
    # next 整体编码，避免它自带的 ? / & 被当成 /theme/<name> 自己的查询参数。
    return f"{url_for('set_theme', name=target)}?next={quote(next_url, safe='')}"


def safe_next_url(candidate: str | None) -> str:
    """只允许回到本站相对路径，避免 `/theme/<name>` 变成开放重定向。"""
    if candidate:
        parts = urlsplit(candidate)
        if parts.scheme in ("", "http", "https") and parts.netloc in ("", request.host):
            path = parts.path or "/"
            if path.startswith("/") and not path.startswith("//") and not path.startswith("/\\"):
                return path + (f"?{parts.query}" if parts.query else "")
    return url_for("index")
