"""赛季总刊 & 个人赛季回顾公开页面与异步切换 API。"""

from __future__ import annotations

from flask import flash, g, jsonify, redirect, render_template, request, url_for

from brml.i18n import get_locale, translate
from brml.match_service import current_season, list_seasons
from brml.recap import (
    build_personal_recap,
    build_season_almanac,
    build_season_race,
)


def _select_season(seasons: list[dict], requested_id: int | None) -> dict | None:
    """按查询参数选赛季；未指定时回退到当前活跃赛季，再回退到最新赛季。"""
    if requested_id is not None:
        for season in seasons:
            if season["id"] == requested_id:
                return season
    active = current_season()
    if active is not None:
        for season in seasons:
            if season["id"] == active["id"]:
                return season
    return seasons[0] if seasons else None


def _select_player_id(players: list[dict], requested_player_id: int | None) -> int | None:
    """选择要展示的个人回顾选手：请求参数 -> 当前登录用户 -> 榜首 -> None。"""
    if not players:
        return None
    player_ids = {player["user_id"] for player in players}
    if requested_player_id is not None and requested_player_id in player_ids:
        return requested_player_id
    user = g.get("user")
    if user is not None and user["id"] in player_ids:
        return int(user["id"])
    return int(players[0]["user_id"])


def _render_recap_page(
    seasons: list[dict],
    selected_season: dict | None,
    requested_player_id: int | None,
):
    if selected_season is None:
        bootstrap_json = {
            "season": None,
            "almanac_race": None,
            "personal": None,
            "locale": get_locale(),
            "urls": {
                "recap": url_for("recap"),
                "season_recap": url_for("recap"),
                "player_api_template": "",
                "leaderboard": url_for("leaderboard"),
                "honours": url_for("honours"),
                "matches": url_for("matches"),
                "avatar_upload_base": url_for("static", filename="uploads/avatars/"),
            },
        }
        return render_template(
            "recap.html",
            seasons=seasons,
            selected_season=None,
            almanac=None,
            personal=None,
            selected_player_id=None,
            players=[],
            bootstrap_json=bootstrap_json,
        )

    season_id = int(selected_season["id"])
    almanac = build_season_almanac(season_id)
    players = almanac["players"] if almanac else []
    selected_player_id = _select_player_id(players, requested_player_id)

    if almanac is not None and selected_player_id is not None:
        almanac["race"] = build_season_race(season_id, selected_player_id=selected_player_id)

    personal = (
        build_personal_recap(season_id, selected_player_id)
        if selected_player_id is not None
        else None
    )

    sample_api_url = url_for("api_season_recap_player", season_id=season_id, user_id=0)
    player_api_template = sample_api_url.rsplit("/0", 1)[0] + "/{user_id}"

    bootstrap_json = {
        "season": almanac["season"] if almanac else None,
        "almanac_race": almanac["race"] if almanac else None,
        "personal": personal,
        "locale": get_locale(),
        "urls": {
            "recap": url_for("recap"),
            "season_recap": url_for("season_recap", season_id=season_id),
            "player_api_template": player_api_template,
            "leaderboard": url_for("leaderboard"),
            "honours": url_for("honours"),
            "matches": url_for("matches"),
            "avatar_upload_base": url_for("static", filename="uploads/avatars/"),
        },
    }

    return render_template(
        "recap.html",
        seasons=seasons,
        selected_season=selected_season,
        almanac=almanac,
        personal=personal,
        selected_player_id=selected_player_id,
        players=players,
        bootstrap_json=bootstrap_json,
    )


def register_routes(app) -> None:
    @app.route("/recap")
    def recap():
        seasons = [dict(row) for row in list_seasons()]
        selected_season = _select_season(seasons, request.args.get("season_id", type=int))
        requested_player_id = request.args.get("player_id", type=int)
        return _render_recap_page(seasons, selected_season, requested_player_id)

    @app.route("/seasons/<int:season_id>/recap")
    def season_recap(season_id: int):
        seasons = [dict(row) for row in list_seasons()]
        selected_season = next((s for s in seasons if s["id"] == season_id), None)
        if selected_season is None:
            flash(translate("flash.season_missing"), "error")
            return redirect(url_for("seasons"))
        requested_player_id = request.args.get("player_id", type=int)
        return _render_recap_page(seasons, selected_season, requested_player_id)

    @app.route("/api/seasons/<int:season_id>/recap/player/<int:user_id>")
    def api_season_recap_player(season_id: int, user_id: int):
        personal = build_personal_recap(season_id, user_id)
        if personal is None:
            return jsonify({"ok": False, "error": "not_found"}), 404
        race = build_season_race(season_id, selected_player_id=user_id)
        return jsonify({"ok": True, "personal": personal, "race": race}), 200
