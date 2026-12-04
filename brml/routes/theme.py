"""主题切换路由：写 cookie 后跳回原页面。"""

from __future__ import annotations

from flask import Flask, redirect, request

from brml.theme import (
    DEFAULT_THEME,
    THEME_COOKIE,
    THEME_COOKIE_MAX_AGE,
    normalize_theme,
    safe_next_url,
)


def register_routes(app: Flask) -> None:
    @app.route("/theme/<name>")
    def set_theme(name: str):
        """把主题写进 cookie 并回到原页面；未知主题名回退到默认主题。"""
        target = normalize_theme(name) or DEFAULT_THEME
        response = redirect(safe_next_url(request.args.get("next") or request.referrer))
        response.set_cookie(
            THEME_COOKIE,
            target,
            max_age=THEME_COOKIE_MAX_AGE,
            httponly=True,
            samesite="Lax",
            secure=bool(app.config.get("SESSION_COOKIE_SECURE", False)),
        )
        return response
