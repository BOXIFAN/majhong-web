"""BRML 的 Flask 应用工厂和 WSGI 入口。"""

from __future__ import annotations

import os
import sqlite3
from datetime import timedelta
from pathlib import Path

import click
from flask import Flask, flash, g, redirect, render_template, request, session, url_for
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from brml.config import (
    BOARD_MAX_REQUEST_BYTES,
    DATABASE,
    DEFAULT_MEETUP_VENUE,
    ENABLE_EXPERIMENTS,
    SEED_DEMO_DATA,
    SITE_VERSION,
)
from brml.avatars import AVATARS, avatar_meta
from brml.db import close_db, get_db, init_db, query_one
from brml.i18n import ROLE_LABELS, get_locale, translate
from brml.migrations import ensure_board_tables, ensure_schema
from brml.board_service import (
    board_storage_mb,
    cleanup_expired_posts,
    max_upload_mb,
    sweep_orphan_images,
)
from brml.routes.board import register_routes as register_board_routes
from brml.routes.finance import register_routes as register_finance_routes
from brml.routes.accounts import register_routes as register_account_routes
from brml.routes.community import register_routes as register_community_routes
from brml.routes.competition import register_routes as register_competition_routes
from brml.routes.content import register_routes as register_content_routes
from brml.routes.experiment import register_routes as register_experiment_routes
from brml.routes.mobile import register_routes as register_mobile_routes
from brml.routes.seasons import register_routes as register_season_routes
from brml.routes.honours import register_routes as register_honours_routes
from brml.routes.recap import register_routes as register_recap_routes
from brml.routes.theme import register_routes as register_theme_routes
from brml.theme import (
    THEME_COLORS,
    THEME_LOGOS,
    THEME_QUERY_KEY,
    THEME_STYLESHEETS,
    resolve_theme,
    theme_switch_url,
)
from brml.match_service import current_season, match_type_label
from brml.rules import FIELD_LABELS, RULE_LABELS
from brml.titles import title_description, title_text
from brml.timeutils import today_date


def create_app(*, enable_experiments: bool | None = None) -> Flask:
    """创建并配置应用；所有路由在此注册，便于 WSGI 与测试复用。"""
    app = Flask(__name__, instance_relative_config=True)
    is_render = os.environ.get("RENDER", "false").lower() in {"1", "true", "yes", "on"}
    secure_cookie = os.environ.get(
        "SESSION_COOKIE_SECURE",
        "true" if is_render else "false",
    ).lower() in {"1", "true", "yes", "on"}
    app.config.from_mapping(
        DATABASE_PATH=DATABASE,
        SEED_DEMO_DATA=SEED_DEMO_DATA,
        # 留言板允许上传较大的原图（服务端会自动压缩），这里只需要挡住异常巨大的请求体。
        MAX_CONTENT_LENGTH=BOARD_MAX_REQUEST_BYTES,
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-secret-change-me"),
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=secure_cookie,
        SESSION_REFRESH_EACH_REQUEST=True,
    )
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)

    # 称号徽标在排行榜、玩家页与后台复用；展示文案按当前请求语言解析。
    app.jinja_env.globals.update(
        title_text=title_text,
        title_description=title_description,
    )

    @app.before_request
    def load_user() -> None:
        if request.endpoint == "static":
            return
        ensure_schema()
        user_id = session.get("user_id")
        g.user = query_one("select * from users where id = ? and is_deleted = 0", (user_id,)) if user_id else None
        if user_id and g.user is None:
            session.clear()

    @app.context_processor
    def inject_globals() -> dict:
        season = current_season()
        locale = get_locale()
        theme = resolve_theme()
        return {
            "current_user": g.get("user"),
            "roles": ROLE_LABELS[locale],
            "current_season": season,
            "rule_labels": RULE_LABELS,
            "field_labels": FIELD_LABELS,
            "today_date": today_date(),
            "locale": locale,
            "t": translate,
            "match_type_label": match_type_label,
            "default_meetup_venue": DEFAULT_MEETUP_VENUE,
            "avatar_options": AVATARS,
            "avatar_meta": avatar_meta,
            "site_version": SITE_VERSION,
            "is_mobile_app": request.path.startswith("/app"),
            # 主题：Web 端模板用；PWA 壳有自己的浅色 / 深色切换，不读这些变量。
            "theme": theme,
            "theme_stylesheets": THEME_STYLESHEETS[theme],
            "theme_color": THEME_COLORS[theme],
            "theme_logo": THEME_LOGOS[theme],
            "theme_switch_url": theme_switch_url,
        }

    @app.after_request
    def keep_theme_preview(response):
        """一次性主题预览（`?theme=`）在站内重定向后继续生效。

        `/dashboard`、`/admin/finance` 这类路由会 302 到别的地址，查询参数随之丢失，
        预览就会退回默认主题。这里把 `theme` 补回 Location；`/theme/<name>` 自身
        写 cookie 的跳转不处理，避免用旧的查询参数盖掉刚写入的 cookie。
        """
        theme = request.args.get(THEME_QUERY_KEY)
        if not theme or request.path.startswith("/theme/"):
            return response
        if response.status_code not in (301, 302, 303, 307, 308):
            return response
        location = response.headers.get("Location")
        if not location:
            return response
        parts = urlsplit(location)
        if parts.scheme or parts.netloc or not parts.path.startswith("/") or parts.path.startswith("//"):
            return response
        query = parse_qsl(parts.query, keep_blank_values=True)
        if any(key == THEME_QUERY_KEY for key, _ in query):
            return response
        query.append((THEME_QUERY_KEY, theme))
        response.headers["Location"] = urlunsplit(
            (parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment)
        )
        return response

    # 404 品牌化：Flask 默认英文页没有导航、没有语言切换（报告 P1-10 / 可用性 11）。
    @app.errorhandler(404)
    def handle_not_found(_error):
        return render_template("404.html"), 404

    @app.errorhandler(413)
    def handle_request_too_large(_error):
        """上传体积超过请求上限时回到留言板表单，避免直接抛出错误页。"""
        flash(translate("board.image_too_large", max_upload_mb=max_upload_mb()), "error")
        return redirect(url_for("board_new"))

    @app.cli.command("init-db")
    @click.option("--force", is_flag=True, help="Overwrite an existing database after taking a backup.")
    def init_db_command(force: bool) -> None:
        try:
            init_db(force=force)
        except FileExistsError as error:
            raise click.ClickException(str(error)) from error
        print("Initialized the database.")

    @app.cli.command("board-cleanup")
    def board_cleanup_command() -> None:
        """删除到期留言与孤儿图片，并收缩数据库文件；建议交给定时任务每日执行。"""
        # 定时任务可能在没有任何请求的情况下运行，这里先补齐表结构再清理。
        ensure_board_tables()
        count = cleanup_expired_posts(sweep_min_age_seconds=0)
        orphans = sweep_orphan_images(min_age_seconds=0)
        # VACUUM 会把删除后的空闲页还给文件系统，让 Render 磁盘占用真正下降。
        vacuumed = False
        try:
            get_db().execute("vacuum")
            vacuumed = True
        except sqlite3.Error as error:  # pragma: no cover - 依赖运行环境
            print(f"Vacuum skipped: {error}")
        print(
            f"Removed {count} expired/deleted board post(s), "
            f"{orphans} orphan image(s); vacuum: {'ok' if vacuumed else 'skipped'}; "
            f"board image storage: {board_storage_mb()} MB."
        )

    register_community_routes(app)

    register_content_routes(app)

    register_account_routes(app)

    register_board_routes(app)

    register_season_routes(app)

    register_honours_routes(app)

    register_recap_routes(app)

    register_competition_routes(app)

    register_finance_routes(app)

    register_mobile_routes(app)

    register_theme_routes(app)

    experiments_enabled = ENABLE_EXPERIMENTS if enable_experiments is None else enable_experiments
    if experiments_enabled:
        register_experiment_routes(app)

    app.teardown_appcontext(close_db)

    return app


app = create_app()
