"""荣誉墙公开页与超级管理员录入入口。"""

from __future__ import annotations

from flask import flash, g, redirect, render_template, request, url_for

from brml.auth import role_required
from brml.db import query_all
from brml.honours import (
    get_all_time_high,
    get_honours_admin_rows,
    get_season_honours,
    get_season_rows,
    save_season_honours,
)
from brml.i18n import translate
from brml.match_service import current_season


def _form_user_id(name: str) -> tuple[int | None, bool]:
    """解析可选玩家 id；返回 (id, valid)。空值合法，非法输入不静默清空。"""
    raw = (request.form.get(name) or "").strip()
    if not raw:
        return None, True
    try:
        return int(raw), True
    except ValueError:
        return None, False


def _select_season(seasons: list[dict], requested_id: int | None):
    """按查询参数选赛季；没有参数时回退到当前赛季，再回退到最新赛季。"""
    if requested_id:
        for season in seasons:
            if season["id"] == requested_id:
                return season
    active = current_season()
    if active:
        for season in seasons:
            if season["id"] == active["id"]:
                return season
    return seasons[0] if seasons else None


def register_routes(app) -> None:
    @app.route("/honours")
    def honours():
        seasons = get_season_rows()
        selected_season = _select_season(seasons, request.args.get("season_id", type=int))
        rows = [get_season_honours(season) for season in seasons]
        selected = next(
            (row for row in rows if selected_season and row["season"]["id"] == selected_season["id"]),
            rows[0] if rows else None,
        )
        return render_template(
            "honours.html",
            seasons=seasons,
            selected_season=selected_season,
            selected=selected,
            rows=rows,
            all_time_high=get_all_time_high(),
        )

    @app.route("/honours/admin", methods=("GET", "POST"))
    @role_required("super_admin")
    def honours_admin():
        if request.method == "POST":
            season_id = request.form.get("season_id", type=int)
            champion_user_id, champion_valid = _form_user_id("champion_user_id")
            yakitori_user_id, yakitori_valid = _form_user_id("yakitori_user_id")
            if season_id is None:
                flash(translate("honours.admin_season_missing"), "error")
                return redirect(url_for("honours_admin"))
            if not champion_valid or not yakitori_valid:
                flash(translate("honours.admin_error_player_invalid"), "error")
                return redirect(url_for("honours_admin"))

            error = save_season_honours(
                season_id,
                champion_user_id,
                yakitori_user_id,
                g.user["id"],
            )
            if error:
                flash(translate(f"honours.admin_error_{error}"), "error")
            else:
                flash(translate("honours.admin_saved"), "success")
            return redirect(url_for("honours_admin", season_id=season_id))

        players = [
            dict(row)
            for row in query_all(
                """
                select id, display_name, avatar, avatar_upload
                from users
                where is_deleted = 0
                order by display_name collate nocase
                """
            )
        ]
        rows = get_honours_admin_rows()
        return render_template(
            "honours_admin.html",
            rows=rows,
            players=players,
        )
