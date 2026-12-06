"""赛季总刊（Season Almanac）与个人赛季回顾（Personal Recap）统计引擎。

按赛季缓存语言无关的原始聚合数据，并在读取时根据当前语言解析文案与称号，
这样历史归档赛季可直接命中缓存，活跃赛季在新增对局/罚则/荣誉/称号后自动失效，
切换中英文时也能立即反映当前语言。
"""

from __future__ import annotations

from collections import OrderedDict
import json
import math
from typing import Any

from flask import current_app, has_app_context, has_request_context, url_for

from brml.analytics import (
    build_player_radar,
    get_leaderboard,
    season_radar_median,
)
from brml.db import query_all, query_one
from brml.honours import get_season_honours
from brml.i18n import get_locale, translate
from brml.match_service import SEAT_ORDER
from brml.rules import normalize_rules
from brml.titles import get_season_title_map, title_description, title_text

_RECAP_CACHE_MAX = 16
# Keyed by (db_key, season_id, cache_signature) -> locale-independent season bundle
_RECAP_CACHE: OrderedDict[tuple[str, int, tuple], dict[str, Any]] = OrderedDict()


def clear_recap_cache() -> None:
    """清空赛季总刊内存缓存（供测试或显式刷新使用）。"""
    _RECAP_CACHE.clear()


def _db_cache_key() -> str:
    if has_app_context():
        return str(current_app.config.get("DATABASE_PATH", ""))
    return ""


def _season_cache_signature(season_id: int) -> tuple | None:
    """单次查询生成赛季缓存签名；赛季不存在时返回 None。"""
    row = query_one(
        """
        select
            s.id as season_id,
            s.updated_at as season_updated_at,
            (select count(*) from matches where season_id = ?) as match_count,
            (select coalesce(max(id), 0) from matches where season_id = ?) as max_match_id,
            (select coalesce(max(id), 0) from penalties where season_id = ?) as max_penalty_id,
            (select updated_at from season_honours where season_id = ?) as honours_updated_at,
            (select count(*) from season_titles where season_id = ?) as title_count,
            (select coalesce(max(awarded_at), '') from season_titles where season_id = ?) as max_title_awarded_at,
            (
                select coalesce(max(me.id), 0)
                from match_entries me
                join matches m on m.id = me.match_id
                where m.season_id = ?
            ) as max_entry_id
        from seasons s
        where s.id = ?
        """,
        (season_id, season_id, season_id, season_id, season_id, season_id, season_id, season_id),
    )
    if row is None:
        return None
    return (
        int(row["match_count"] or 0),
        int(row["max_match_id"] or 0),
        int(row["max_penalty_id"] or 0),
        row["honours_updated_at"] or "",
        int(row["title_count"] or 0),
        row["max_title_awarded_at"] or "",
        int(row["max_entry_id"] or 0),
        row["season_updated_at"] or "",
    )


def _format_signed_points(value: float) -> str:
    rounded = round(float(value), 1)
    if rounded > 0:
        return f"+{rounded:.1f}"
    if rounded == 0:
        return "0.0"
    return f"{rounded:.1f}"


def _pop_std(values: list[float]) -> float:
    n = len(values)
    if n < 2:
        return 0.0
    mean = sum(values) / n
    variance = sum((v - mean) ** 2 for v in values) / n
    return math.sqrt(variance)


def _longest_streak(entries: list[dict], predicate) -> int:
    best = 0
    current = 0
    for entry in entries:
        if predicate(entry):
            current += 1
            if current > best:
                best = current
        else:
            current = 0
    return best


def _compute_club_awards(
    matches: list[dict],
    entries_by_match: dict[int, list[dict]],
    entries_by_user: dict[int, list[dict]],
    leaderboard: list[dict],
    required_matches: int,
) -> dict:
    """计算赛季社群奇奖（语言无关）。"""
    max_matches = max((int(row["matches"]) for row in leaderboard), default=0)
    if max_matches == 0:
        effective_min = required_matches
    elif any(int(row["matches"]) >= required_matches for row in leaderboard):
        effective_min = required_matches
    else:
        effective_min = min(3, max_matches)

    iron_man = None
    if leaderboard:
        top_im = max(
            leaderboard,
            key=lambda row: (int(row["matches"]), float(row["total_points"]), -float(row["avg_place"])),
        )
        im_uid = int(top_im["user_id"])
        im_days = len(
            {(e["played_at"] or "")[:10] for e in entries_by_user.get(im_uid, []) if e["played_at"]}
        )
        iron_man = {
            "user_id": im_uid,
            "display_name": top_im["display_name"],
            "avatar": top_im["avatar"],
            "avatar_upload": top_im["avatar_upload"],
            "matches": int(top_im["matches"]),
            "total_points": round(float(top_im["total_points"]), 1),
            "play_days": im_days,
        }

    iron_wall = None
    wall_candidates = [row for row in leaderboard if int(row["matches"]) >= effective_min]
    if wall_candidates:
        best_wall = min(
            wall_candidates,
            key=lambda row: (
                float(row["fourth_rate"]),
                float(row["avg_place"]),
                -int(row["matches"]),
                -float(row["total_points"]),
            ),
        )
        iw_uid = int(best_wall["user_id"])
        iw_fourths = sum(
            1 for e in entries_by_user.get(iw_uid, []) if float(e["placement"]) == 4
        )
        iron_wall = {
            "user_id": iw_uid,
            "display_name": best_wall["display_name"],
            "avatar": best_wall["avatar"],
            "avatar_upload": best_wall["avatar_upload"],
            "fourth_rate": round(float(best_wall["fourth_rate"]), 1),
            "fourth_count": iw_fourths,
            "matches": int(best_wall["matches"]),
            "avg_place": round(float(best_wall["avg_place"]), 2),
        }

    closest_finish = None
    tightest_table = None
    bloodbath_table = None

    for match in matches:
        match_id = int(match["id"])
        m_entries = entries_by_match.get(match_id, [])
        if len(m_entries) < 2:
            continue
        ordered = sorted(
            m_entries,
            key=lambda e: (-int(e["final_score"]), int(e["entry_id"])),
        )
        winner = ordered[0]
        runner_up = ordered[1]
        loser = ordered[-1]
        margin = int(winner["final_score"]) - int(runner_up["final_score"])
        spread = int(winner["final_score"]) - int(loser["final_score"])

        cf_key = (margin, match["played_at"], match_id)
        if closest_finish is None or cf_key < closest_finish["_key"]:
            closest_finish = {
                "_key": cf_key,
                "match_id": match_id,
                "played_at": match["played_at"],
                "margin": margin,
                "winner_id": int(winner["user_id"]),
                "winner_name": winner["display_name"],
                "winner_score": int(winner["final_score"]),
                "runner_up_id": int(runner_up["user_id"]),
                "runner_up_name": runner_up["display_name"],
                "runner_up_score": int(runner_up["final_score"]),
            }

        tt_key = (spread, match["played_at"], match_id)
        if tightest_table is None or tt_key < tightest_table["_key"]:
            tightest_table = {
                "_key": tt_key,
                "match_id": match_id,
                "played_at": match["played_at"],
                "spread": spread,
                "high_score": int(winner["final_score"]),
                "low_score": int(loser["final_score"]),
                "top_score": int(winner["final_score"]),
                "bottom_score": int(loser["final_score"]),
                "players": [e["display_name"] for e in ordered],
            }

        bb_key = (-spread, -int(winner["final_score"]), match["played_at"], match_id)
        if bloodbath_table is None or bb_key < bloodbath_table["_key"]:
            bloodbath_table = {
                "_key": bb_key,
                "match_id": match_id,
                "played_at": match["played_at"],
                "spread": spread,
                "winner_name": winner["display_name"],
                "winner_score": int(winner["final_score"]),
                "loser_name": loser["display_name"],
                "loser_score": int(loser["final_score"]),
                "top_score": int(winner["final_score"]),
                "bottom_score": int(loser["final_score"]),
                "players": [e["display_name"] for e in ordered],
            }

    for award in (closest_finish, tightest_table, bloodbath_table):
        if award is not None:
            award.pop("_key", None)

    ref_counts: dict[int, dict] = {}
    for match in matches:
        ref_id = match["referee_id"]
        if ref_id is None or not match["referee_name"]:
            continue
        bucket = ref_counts.get(ref_id)
        if bucket is None:
            ref_counts[ref_id] = {
                "user_id": int(ref_id),
                "display_name": match["referee_name"],
                "avatar": match["referee_avatar"],
                "avatar_upload": match["referee_avatar_upload"],
                "matches": 1,
            }
        else:
            bucket["matches"] += 1

    top_referee = None
    if ref_counts:
        top_referee = min(
            ref_counts.values(),
            key=lambda item: (-item["matches"], item["display_name"].lower(), item["user_id"]),
        )

    return {
        "min_games": effective_min,
        "iron_man": iron_man,
        "iron_wall": iron_wall,
        "closest_finish": closest_finish,
        "tightest_table": tightest_table,
        "bloodbath_table": bloodbath_table,
        "top_referee": top_referee,
    }


def _compute_race_series_map(
    season_start_date: str,
    matches: list[dict],
    entries_by_match: dict[int, list[dict]],
    leaderboard: list[dict],
) -> dict[int, list[dict]]:
    """为赛季内每位选手预计算按场次 seq 0..total_games 的累计积分轨迹。"""
    if not matches or not leaderboard:
        return {}
    running: dict[int, float] = {int(row["user_id"]): 0.0 for row in leaderboard}
    start_label = season_start_date or (matches[0]["played_at"][:10] if matches[0]["played_at"] else "")
    series_map: dict[int, list[dict]] = {
        uid: [{"seq": 0, "date": start_label, "value": 0.0}] for uid in running
    }

    for seq, match in enumerate(matches, start=1):
        date_str = (match["played_at"] or "")[:10]
        match_deltas: dict[int, float] = {}
        for entry in entries_by_match.get(int(match["id"]), []):
            uid = int(entry["user_id"])
            match_deltas[uid] = match_deltas.get(uid, 0.0) + float(entry["rank_points"])
        for uid in running:
            if uid in match_deltas:
                running[uid] = round(running[uid] + match_deltas[uid], 1)
            series_map[uid].append({"seq": seq, "date": date_str, "value": running[uid]})

    return series_map


def _build_race_payload(bundle: dict[str, Any], selected_player_id: int | None) -> dict:
    """从预计算轨迹中选出前四名（以及未进前四的所选选手）组装 race 数据。"""
    matches = bundle["matches"]
    leaderboard = bundle["leaderboard"]
    series_map = bundle["race_series_map"]
    total_games = len(matches)
    if total_games == 0 or not leaderboard:
        return {
            "total_games": total_games,
            "min_y": 0.0,
            "max_y": 0.0,
            "series": [],
        }

    rank_lookup = bundle["rank_lookup"]
    row_lookup = bundle["row_lookup"]

    chosen_ids: list[int] = [int(row["user_id"]) for row in leaderboard[:4]]
    if selected_player_id is not None and selected_player_id in row_lookup and selected_player_id not in chosen_ids:
        chosen_ids.append(selected_player_id)

    series = []
    all_values = [0.0]
    for slot, uid in enumerate(chosen_ids):
        row = row_lookup[uid]
        rank = rank_lookup[uid]
        points = [dict(pt) for pt in series_map.get(uid, [])]
        for pt in points:
            all_values.append(pt["value"])
        series.append(
            {
                "user_id": uid,
                "display_name": row["display_name"],
                "rank": rank,
                "final_points": round(float(row["total_points"]), 1),
                "is_top4": rank <= 4,
                "is_selected": uid == selected_player_id,
                "color_slot": min(slot, 4),
                "points": points,
            }
        )

    return {
        "total_games": total_games,
        "min_y": round(min(all_values), 1),
        "max_y": round(max(all_values), 1),
        "series": series,
    }


def _load_season_bundle(season_id: int) -> dict[str, Any] | None:
    """加载或命中缓存获取赛季语言无关的聚合基础包。"""
    signature = _season_cache_signature(season_id)
    if signature is None:
        return None

    db_key = _db_cache_key()
    cache_key = (db_key, season_id, signature)
    cached = _RECAP_CACHE.get(cache_key)
    if cached is not None:
        _RECAP_CACHE.move_to_end(cache_key)
        return cached

    season_row = query_one("select * from seasons where id = ?", (season_id,))
    if season_row is None:
        return None
    season = dict(season_row)

    rules = normalize_rules(json.loads(season["rules_json"]))
    return_points = int(rules["points"].get("return_points", rules["points"].get("default_starting_points", 30000)))
    required_matches = int(rules["points"].get("final_required_matches", 8))

    matches = [
        dict(row)
        for row in query_all(
            """
            select m.id, m.season_id, m.referee_id, m.played_at, m.table_name, m.memo,
                   r.display_name as referee_name,
                   r.avatar as referee_avatar,
                   r.avatar_upload as referee_avatar_upload
            from matches m
            left join users r on r.id = m.referee_id
            where m.season_id = ?
            order by m.played_at asc, m.id asc
            """,
            (season_id,),
        )
    ]

    entries = [
        dict(row)
        for row in query_all(
            """
            select me.id as entry_id, me.match_id, me.user_id, me.final_score,
                   me.placement, me.rank_points, me.penalty_points, me.seat,
                   m.played_at, m.table_name,
                   u.display_name, u.avatar, u.avatar_upload
            from match_entries me
            join matches m on m.id = me.match_id
            join users u on u.id = me.user_id
            where m.season_id = ?
            order by m.played_at asc, m.id asc, me.placement asc, me.final_score desc, me.id asc
            """,
            (season_id,),
        )
    ]

    penalties = [
        dict(row)
        for row in query_all(
            """
            select p.id, p.match_id, p.user_id, p.penalty_type, p.points, p.reason, m.played_at
            from penalties p
            join matches m on m.id = p.match_id
            where p.season_id = ?
            order by m.played_at asc, p.id asc
            """,
            (season_id,),
        )
    ]

    leaderboard = get_leaderboard(season_id)
    honours = get_season_honours(season)
    title_map = get_season_title_map(season_id)
    radar_median = season_radar_median(season_id)

    entries_by_match: dict[int, list[dict]] = {}
    entries_by_user: dict[int, list[dict]] = {}
    for entry in entries:
        entries_by_match.setdefault(int(entry["match_id"]), []).append(entry)
        entries_by_user.setdefault(int(entry["user_id"]), []).append(entry)

    penalties_by_user: dict[int, list[dict]] = {}
    for pen in penalties:
        penalties_by_user.setdefault(int(pen["user_id"]), []).append(pen)

    rank_lookup: dict[int, int] = {}
    row_lookup: dict[int, dict] = {}
    for idx, row in enumerate(leaderboard, start=1):
        uid = int(row["user_id"])
        rank_lookup[uid] = idx
        row_lookup[uid] = row

    play_days = {m["played_at"][:10] for m in matches if m["played_at"]}
    first_place_scores = [int(e["final_score"]) for e in entries if float(e["placement"]) == 1]
    if not first_place_scores and entries_by_match:
        for m_entries in entries_by_match.values():
            min_place = min(float(e["placement"]) for e in m_entries)
            first_place_scores.extend(
                int(e["final_score"]) for e in m_entries if float(e["placement"]) == min_place
            )

    overview = {
        "total_matches": len(matches),
        "total_players": len(leaderboard),
        "total_play_days": len(play_days),
        "total_points_swung": round(
            sum(float(e["rank_points"]) for e in entries if float(e["rank_points"]) > 0),
            1,
        ),
        "total_score_moved": sum(
            max(int(e["final_score"]) - return_points, 0) for e in entries
        ),
        "bust_count": sum(1 for e in entries if int(e["final_score"]) < 0),
        "avg_top_score": round(sum(first_place_scores) / len(first_place_scores))
        if first_place_scores
        else 0,
        "penalty_count": len(penalties),
    }

    season_meta = {
        "id": int(season["id"]),
        "name": season["name"],
        "status": season["status"],
        "start_date": season["start_date"],
        "end_date": matches[-1]["played_at"][:10]
        if (season["status"] == "archived" and matches and matches[-1]["played_at"])
        else None,
        "required_matches": required_matches,
    }

    club_awards = _compute_club_awards(
        matches, entries_by_match, entries_by_user, leaderboard, required_matches
    )
    race_series_map = _compute_race_series_map(
        season["start_date"],
        matches,
        entries_by_match,
        leaderboard,
    )

    bundle: dict[str, Any] = {
        "season": season_meta,
        "overview": overview,
        "honours": honours,
        "leaderboard": leaderboard,
        "rank_lookup": rank_lookup,
        "row_lookup": row_lookup,
        "title_map": title_map,
        "matches": matches,
        "entries_by_match": entries_by_match,
        "entries_by_user": entries_by_user,
        "penalties_by_user": penalties_by_user,
        "club_awards": club_awards,
        "race_series_map": race_series_map,
        "radar_median": radar_median,
    }

    # Replace any stale entry for the same (db_key, season_id) before inserting.
    stale_keys = [key for key in _RECAP_CACHE if key[0] == db_key and key[1] == season_id]
    for stale in stale_keys:
        _RECAP_CACHE.pop(stale, None)
    _RECAP_CACHE[cache_key] = bundle
    while len(_RECAP_CACHE) > _RECAP_CACHE_MAX:
        _RECAP_CACHE.popitem(last=False)

    return bundle


def build_season_race(season_id: int, selected_player_id: int | None = None) -> dict | None:
    """构建赛季榜首冲刺走势数据，可高亮指定选手。"""
    bundle = _load_season_bundle(season_id)
    if bundle is None:
        return None
    return _build_race_payload(bundle, selected_player_id)


def build_season_almanac(season_id: int, selected_player_id: int | None = None) -> dict | None:
    """构建指定赛季的赛季总刊完整数据；赛季不存在时返回 None。"""
    bundle = _load_season_bundle(season_id)
    if bundle is None:
        return None

    # Resolve locale-dependent title text/description at read time.
    _ = get_locale()
    title_map = bundle["title_map"]
    leaderboard = bundle["leaderboard"]

    podium = []
    for idx, row in enumerate(leaderboard[:4], start=1):
        uid = int(row["user_id"])
        title_entry = title_map.get(uid)
        podium.append(
            {
                "rank": idx,
                "user_id": uid,
                "display_name": row["display_name"],
                "avatar": row["avatar"],
                "avatar_upload": row["avatar_upload"],
                "matches": int(row["matches"]),
                "total_points": round(float(row["total_points"]), 1),
                "avg_place": round(float(row["avg_place"]), 2),
                "first_rate": round(float(row["first_rate"]), 1),
                "fourth_rate": round(float(row["fourth_rate"]), 1),
                "title_text": title_text(title_entry) or None,
                "title_desc": title_description(title_entry) or None,
            }
        )

    players = [
        {
            "rank": idx,
            "user_id": int(row["user_id"]),
            "display_name": row["display_name"],
            "avatar": row["avatar"],
            "avatar_upload": row["avatar_upload"],
            "matches": int(row["matches"]),
            "total_points": round(float(row["total_points"]), 1),
            "avg_place": round(float(row["avg_place"]), 2),
        }
        for idx, row in enumerate(leaderboard, start=1)
    ]

    return {
        "season": dict(bundle["season"]),
        "overview": dict(bundle["overview"]),
        "honours": bundle["honours"],
        "podium": podium,
        "players": players,
        "race": _build_race_payload(bundle, selected_player_id),
        "club_awards": bundle["club_awards"],
        "radar_median": bundle["radar_median"],
    }


def _classify_archetype(
    *,
    matches: int,
    total_points: float,
    avg_place: float,
    first_rate: float,
    fourth_rate: float,
    avg_score: int,
    tobi_count: int,
    heartbeat_score: int,
) -> str:
    """根据本季真实战绩归类牌风人格（5 选 1）。"""
    if (first_rate >= 28.0 and fourth_rate >= 28.0) or (
        heartbeat_score >= 68 and fourth_rate >= 22.0
    ):
        return "rollercoaster"
    if first_rate >= 33.0 and (avg_score >= 27000 or total_points > 0):
        return "aggro_hunter"
    if fourth_rate <= 18.0 and tobi_count == 0 and matches >= 3:
        return "iron_wall"
    if heartbeat_score >= 70:
        return "rollercoaster"
    if (total_points >= 0 or avg_place <= 2.45) and fourth_rate <= 25.0:
        return "steady_pro"
    if fourth_rate <= 20.0 and matches >= 2:
        return "iron_wall"
    return "survivor"


def _build_seat_fate(player_entries: list[dict]) -> dict:
    """按起家座位统计胜率、避四率、均点与场均 pt，并评出吉位与凶位。"""
    buckets = {
        seat: {"games": 0, "first": 0, "fourth": 0, "score_sum": 0, "points_sum": 0.0}
        for seat in SEAT_ORDER
    }
    for entry in player_entries:
        seat = entry["seat"]
        bucket = buckets.get(seat)
        if bucket is None:
            continue
        bucket["games"] += 1
        bucket["score_sum"] += int(entry["final_score"])
        bucket["points_sum"] += float(entry["rank_points"])
        placement = float(entry["placement"])
        if placement == 1:
            bucket["first"] += 1
        elif placement == 4:
            bucket["fourth"] += 1

    rows = []
    recorded_games = 0
    populated = []
    for seat in SEAT_ORDER:
        bucket = buckets[seat]
        games = bucket["games"]
        recorded_games += games
        label = translate(f"recap.seat_{seat}")
        if games == 0:
            rows.append(
                {
                    "seat": seat,
                    "label": label,
                    "games": 0,
                    "first_rate": None,
                    "fourth_rate": None,
                    "avg_score": None,
                    "avg_points": None,
                }
            )
            continue
        row = {
            "seat": seat,
            "label": label,
            "games": games,
            "first_rate": round(bucket["first"] * 100 / games, 1),
            "fourth_rate": round(bucket["fourth"] * 100 / games, 1),
            "avg_score": round(bucket["score_sum"] / games),
            "avg_points": round(bucket["points_sum"] / games, 1),
        }
        rows.append(row)
        populated.append(row)

    lucky_seat = None
    cursed_seat = None
    if populated:
        best = max(
            populated,
            key=lambda r: (r["avg_points"], r["first_rate"], r["avg_score"], r["games"]),
        )
        lucky_seat = {
            "seat": best["seat"],
            "label": best["label"],
            "games": best["games"],
            "first_rate": best["first_rate"],
            "avg_score": best["avg_score"],
            "avg_points": best["avg_points"],
        }
        if len(populated) >= 2:
            others = [r for r in populated if r["seat"] != best["seat"]]
            worst = min(
                others,
                key=lambda r: (r["avg_points"], -r["fourth_rate"], r["avg_score"], -r["games"]),
            )
            cursed_seat = {
                "seat": worst["seat"],
                "label": worst["label"],
                "games": worst["games"],
                "fourth_rate": worst["fourth_rate"],
                "avg_score": worst["avg_score"],
                "avg_points": worst["avg_points"],
            }

    return {
        "has_data": recorded_games > 0,
        "recorded_games": recorded_games,
        "rows": rows,
        "lucky_seat": lucky_seat,
        "cursed_seat": cursed_seat,
    }


def _build_relationships(
    user_id: int,
    player_entries: list[dict],
    entries_by_match: dict[int, list[dict]],
) -> dict:
    """计算同桌缘分：最常搭子、克星、福星与宿命劲敌。"""
    opponents: dict[int, dict] = {}
    for my_entry in player_entries:
        match_id = int(my_entry["match_id"])
        my_place = float(my_entry["placement"])
        my_pts = float(my_entry["rank_points"])
        for other in entries_by_match.get(match_id, []):
            opp_id = int(other["user_id"])
            if opp_id == user_id:
                continue
            bucket = opponents.get(opp_id)
            if bucket is None:
                bucket = {
                    "user_id": opp_id,
                    "display_name": other["display_name"],
                    "avatar": other["avatar"],
                    "avatar_upload": other["avatar_upload"],
                    "shared_games": 0,
                    "my_points_sum": 0.0,
                    "my_firsts": 0,
                    "my_fourths": 0,
                    "my_beats": 0,
                    "their_beats": 0,
                }
                opponents[opp_id] = bucket
            bucket["shared_games"] += 1
            bucket["my_points_sum"] += my_pts
            if my_place == 1:
                bucket["my_firsts"] += 1
            elif my_place == 4:
                bucket["my_fourths"] += 1
            opp_place = float(other["placement"])
            if my_place < opp_place:
                bucket["my_beats"] += 1
            elif opp_place < my_place:
                bucket["their_beats"] += 1

    min_together = 3
    eligible_raw = [item for item in opponents.values() if item["shared_games"] >= 3]
    if not eligible_raw:
        min_together = 2
        eligible_raw = [item for item in opponents.values() if item["shared_games"] >= 2]

    if not eligible_raw:
        return {
            "min_together": min_together,
            "has_data": False,
            "best_partner": None,
            "nemesis": None,
            "lucky_charm": None,
            "best_rival": None,
        }

    eligible = []
    for item in eligible_raw:
        g_count = item["shared_games"]
        eligible.append(
            {
                "user_id": item["user_id"],
                "display_name": item["display_name"],
                "avatar": item["avatar"],
                "avatar_upload": item["avatar_upload"],
                "shared_games": g_count,
                "my_avg_points": round(item["my_points_sum"] / g_count, 1),
                "my_first_rate": round(item["my_firsts"] * 100 / g_count, 1),
                "my_fourth_rate": round(item["my_fourths"] * 100 / g_count, 1),
                "my_beats": item["my_beats"],
                "their_beats": item["their_beats"],
            }
        )

    best_partner = max(
        eligible,
        key=lambda r: (r["shared_games"], r["my_avg_points"], -r["user_id"]),
    )

    lucky_charm = max(
        eligible,
        key=lambda r: (
            r["my_avg_points"],
            r["my_first_rate"],
            r["my_beats"] - r["their_beats"],
            r["shared_games"],
        ),
    )
    if len(eligible) == 1 and lucky_charm["my_avg_points"] < 0:
        lucky_charm = None

    nemesis_pool = (
        [r for r in eligible if lucky_charm is None or r["user_id"] != lucky_charm["user_id"]]
        if len(eligible) >= 2
        else eligible
    )
    nemesis = min(
        nemesis_pool,
        key=lambda r: (
            r["my_avg_points"],
            r["my_beats"] - r["their_beats"],
            -r["my_fourth_rate"],
            -r["shared_games"],
        ),
    )
    if len(eligible) == 1 and nemesis["my_avg_points"] >= 0:
        nemesis = None

    rival_pool = eligible
    if len(eligible) >= 3:
        used_ids = {r["user_id"] for r in (lucky_charm, nemesis) if r is not None}
        filtered = [r for r in eligible if r["user_id"] not in used_ids]
        if filtered:
            rival_pool = filtered
    best_rival = max(
        rival_pool,
        key=lambda r: (
            r["shared_games"] * 2 - abs(r["my_beats"] - r["their_beats"]) * 3,
            r["shared_games"],
            -abs(r["my_beats"] - r["their_beats"]),
        ),
    )

    return {
        "min_together": min_together,
        "has_data": True,
        "best_partner": dict(best_partner),
        "nemesis": dict(nemesis) if nemesis is not None else None,
        "lucky_charm": dict(lucky_charm) if lucky_charm is not None else None,
        "best_rival": dict(best_rival),
    }


def _build_stamina(player_entries: list[dict]) -> dict:
    """计算日内耐力指标：对比同一活动日内「首局」与「续战（第 2 局及以后）」表现。

    当选手本季没有同日连打（later_games == 0）时优雅降级为「单日轻战型」，
    用首局正分率与出勤日数呈现，避免卡片留白。
    """
    by_day: dict[str, list[dict]] = {}
    for entry in player_entries:
        day = str(entry["played_at"])[:10]
        by_day.setdefault(day, []).append(entry)

    first_entries: list[dict] = []
    later_entries: list[dict] = []
    max_day_games = 0
    multi_game_days = 0
    for day_entries in by_day.values():
        count = len(day_entries)
        if count > max_day_games:
            max_day_games = count
        if count >= 2:
            multi_game_days += 1
        first_entries.append(day_entries[0])
        later_entries.extend(day_entries[1:])

    first_n = len(first_entries)
    later_n = len(later_entries)
    first_avg = round(sum(float(e["rank_points"]) for e in first_entries) / first_n, 1) if first_n else 0.0
    first_pos_rate = (
        round(sum(1 for e in first_entries if float(e["rank_points"]) > 0) * 100 / first_n, 1)
        if first_n
        else 0.0
    )

    if later_n == 0:
        stamina_score = max(15, min(99, round(first_pos_rate)))
        archetype_key = "single_sprint"
        return {
            "has_followup": False,
            "total_days": len(by_day),
            "multi_game_days": 0,
            "max_day_games": max_day_games,
            "first_games": first_n,
            "first_avg_points": first_avg,
            "first_positive_rate": first_pos_rate,
            "later_games": 0,
            "later_avg_points": None,
            "later_positive_rate": None,
            "delta_points": None,
            "stamina_score": stamina_score,
            "archetype_key": archetype_key,
            "archetype_title": translate(f"recap.stamina_type.{archetype_key}"),
            "archetype_tagline": translate(f"recap.stamina_tag.{archetype_key}"),
        }

    later_avg = round(sum(float(e["rank_points"]) for e in later_entries) / later_n, 1)
    later_pos_rate = round(sum(1 for e in later_entries if float(e["rank_points"]) > 0) * 100 / later_n, 1)
    delta = round(later_avg - first_avg, 1)

    if delta >= 4.0:
        archetype_key = "slow_burner"
    elif delta <= -4.0 and first_avg >= 0:
        archetype_key = "fast_starter"
    elif delta <= -4.0 and first_avg < 0:
        archetype_key = "fatigue_fade"
    elif first_avg >= 0 and later_avg >= 0:
        archetype_key = "iron_endurance"
    else:
        archetype_key = "steady_grinder"

    # 耐力分（10..99）：综合续战净胜分、相对首局的抗衰减表现与连战深度。
    raw_score = (
        55.0
        + max(-24.0, min(24.0, later_avg * 1.15))
        + max(-18.0, min(18.0, delta * 0.85))
        + min(max_day_games - 1, 3) * 3.0
    )
    stamina_score = max(10, min(99, round(raw_score)))

    return {
        "has_followup": True,
        "total_days": len(by_day),
        "multi_game_days": multi_game_days,
        "max_day_games": max_day_games,
        "first_games": first_n,
        "first_avg_points": first_avg,
        "first_positive_rate": first_pos_rate,
        "later_games": later_n,
        "later_avg_points": later_avg,
        "later_positive_rate": later_pos_rate,
        "delta_points": delta,
        "stamina_score": stamina_score,
        "archetype_key": archetype_key,
        "archetype_title": translate(f"recap.stamina_type.{archetype_key}"),
        "archetype_tagline": translate(f"recap.stamina_tag.{archetype_key}"),
    }


def build_personal_recap(season_id: int, user_id: int) -> dict | None:
    """构建指定选手在指定赛季的个人回顾；赛季不存在或无出战记录时返回 None。"""
    bundle = _load_season_bundle(season_id)
    if bundle is None:
        return None

    player_entries = bundle["entries_by_user"].get(user_id)
    if not player_entries:
        return None

    # Resolve locale at read time so all translated labels reflect current language.
    _ = get_locale()

    row = bundle["row_lookup"][user_id]
    rank = bundle["rank_lookup"][user_id]
    total_players = len(bundle["leaderboard"])
    percentile = (
        100
        if total_players <= 1
        else max(0, min(100, round((total_players - rank) * 100 / (total_players - 1))))
    )
    required_matches = int(bundle["season"]["required_matches"])
    title_entry = bundle["title_map"].get(user_id)

    matches = len(player_entries)
    scores = [int(e["final_score"]) for e in player_entries]
    rank_points_list = [float(e["rank_points"]) for e in player_entries]
    placements = [float(e["placement"]) for e in player_entries]

    first_count = sum(1 for p in placements if p == 1)
    second_count = sum(1 for p in placements if p == 2)
    third_count = sum(1 for p in placements if p == 3)
    fourth_count = sum(1 for p in placements if p == 4)

    first_rate = round(first_count * 100 / matches, 1)
    second_rate = round(second_count * 100 / matches, 1)
    third_rate = round(third_count * 100 / matches, 1)
    fourth_rate = round(fourth_count * 100 / matches, 1)

    total_points = round(sum(rank_points_list), 1)
    avg_place = round(sum(placements) / matches, 2)
    avg_score = round(sum(scores) / matches)
    max_score = max(scores)
    min_score = min(scores)
    tobi_count = sum(1 for s in scores if s < 0)

    if has_request_context():
        profile_url = url_for("player_profile", user_id=user_id, season=season_id)
    else:
        profile_url = f"/players/{user_id}?season={season_id}"

    player_info = {
        "user_id": int(user_id),
        "display_name": row["display_name"],
        "avatar": row["avatar"],
        "avatar_upload": row["avatar_upload"],
        "rank": rank,
        "total_players": total_players,
        "percentile": percentile,
        "title_text": title_text(title_entry) or None,
        "title_desc": title_description(title_entry) or None,
        "finals_qualified": bool(rank <= 4 and matches >= required_matches),
        "profile_url": profile_url,
    }

    summary = {
        "matches": matches,
        "total_points": total_points,
        "avg_place": avg_place,
        "first_count": first_count,
        "second_count": second_count,
        "third_count": third_count,
        "fourth_count": fourth_count,
        "first_rate": first_rate,
        "second_rate": second_rate,
        "third_rate": third_rate,
        "fourth_rate": fourth_rate,
        "avg_score": avg_score,
        "max_score": max_score,
        "min_score": min_score,
        "tobi_count": tobi_count,
    }

    # Personal cumulative curve & anchors
    curve_points = []
    cum = 0.0
    for game_no, entry in enumerate(player_entries, start=1):
        delta = round(float(entry["rank_points"]), 1)
        cum = round(cum + delta, 1)
        curve_points.append(
            {
                "game_no": game_no,
                "match_id": int(entry["match_id"]),
                "played_at": entry["played_at"],
                "delta": delta,
                "cumulative": cum,
                "placement": float(entry["placement"]),
                "final_score": int(entry["final_score"]),
            }
        )

    peak_pt = max(curve_points, key=lambda p: (p["cumulative"], -p["game_no"]))
    trough_pt = min(curve_points, key=lambda p: (p["cumulative"], p["game_no"]))
    final_pt = curve_points[-1]
    y_values = [0.0] + [p["cumulative"] for p in curve_points]

    curve = {
        "points": curve_points,
        "min_y": round(min(y_values), 1),
        "max_y": round(max(y_values), 1),
        "anchors": {
            "peak": {
                "game_no": peak_pt["game_no"],
                "match_id": peak_pt["match_id"],
                "played_at": peak_pt["played_at"],
                "value": peak_pt["cumulative"],
                "cumulative": peak_pt["cumulative"],
            },
            "trough": {
                "game_no": trough_pt["game_no"],
                "match_id": trough_pt["match_id"],
                "played_at": trough_pt["played_at"],
                "value": trough_pt["cumulative"],
                "cumulative": trough_pt["cumulative"],
            },
            "final": {
                "game_no": final_pt["game_no"],
                "match_id": final_pt["match_id"],
                "played_at": final_pt["played_at"],
                "value": final_pt["cumulative"],
                "cumulative": final_pt["cumulative"],
            },
        },
    }

    # Best & worst matchdays
    day_buckets: dict[str, list[dict]] = {}
    for entry in player_entries:
        day_key = (entry["played_at"] or "")[:10]
        day_buckets.setdefault(day_key, []).append(entry)

    day_summaries = []
    for day_key, d_entries in day_buckets.items():
        d_placements = [float(e["placement"]) for e in d_entries]
        d_scores = [int(e["final_score"]) for e in d_entries]
        day_summaries.append(
            {
                "date": day_key,
                "games": len(d_entries),
                "net_points": round(sum(float(e["rank_points"]) for e in d_entries), 1),
                "placements": d_placements,
                "firsts": sum(1 for p in d_placements if p == 1),
                "fourths": sum(1 for p in d_placements if p == 4),
                "best_score": max(d_scores),
                "worst_score": min(d_scores),
            }
        )

    best_raw = max(
        day_summaries,
        key=lambda d: (d["net_points"], d["firsts"], d["best_score"], d["date"]),
    )
    best_day = {
        "date": best_raw["date"],
        "games": best_raw["games"],
        "net_points": best_raw["net_points"],
        "placements": best_raw["placements"],
        "firsts": best_raw["firsts"],
        "fourths": best_raw["fourths"],
        "best_score": best_raw["best_score"],
    }

    worst_day = None
    if len(day_summaries) >= 2:
        other_days = [d for d in day_summaries if d["date"] != best_raw["date"]]
        worst_raw = min(
            other_days,
            key=lambda d: (d["net_points"], -d["fourths"], d["worst_score"], d["date"]),
        )
        worst_day = {
            "date": worst_raw["date"],
            "games": worst_raw["games"],
            "net_points": worst_raw["net_points"],
            "placements": worst_raw["placements"],
            "firsts": worst_raw["firsts"],
            "fourths": worst_raw["fourths"],
            "worst_score": worst_raw["worst_score"],
        }

    days = {
        "total_days": len(day_summaries),
        "best_day": best_day,
        "worst_day": worst_day,
    }

    # Streaks
    streaks = {
        "win_streak": _longest_streak(player_entries, lambda e: float(e["placement"]) == 1),
        "positive_streak": _longest_streak(player_entries, lambda e: float(e["rank_points"]) > 0),
        "avoid_fourth_streak": _longest_streak(player_entries, lambda e: float(e["placement"]) < 4),
        "fourth_streak": _longest_streak(player_entries, lambda e: float(e["placement"]) == 4),
    }

    # Seat fate
    seat_fate = _build_seat_fate(player_entries)

    # Volatility, archetype & bespoke localized verdict
    score_std = round(_pop_std([float(s) for s in scores]))
    points_std = round(_pop_std(rank_points_list), 1)
    if matches < 2:
        heartbeat_score = 35
    else:
        pt_component = max(0.0, min(1.0, (points_std - 14.0) / 18.0))
        sc_component = max(0.0, min(1.0, (score_std - 4000.0) / 8000.0))
        extreme_component = max(0.0, min(1.0, ((first_rate + fourth_rate) - 35.0) / 45.0))
        heartbeat_score = int(
            round((0.40 * pt_component + 0.35 * sc_component + 0.25 * extreme_component) * 100)
        )
        heartbeat_score = max(5, min(100, heartbeat_score))

    archetype_key = _classify_archetype(
        matches=matches,
        total_points=total_points,
        avg_place=avg_place,
        first_rate=first_rate,
        fourth_rate=fourth_rate,
        avg_score=avg_score,
        tobi_count=tobi_count,
        heartbeat_score=heartbeat_score,
    )
    volatility = {
        "score_std": score_std,
        "points_std": points_std,
        "heartbeat_score": heartbeat_score,
        "archetype_key": archetype_key,
        "archetype_title": translate(f"recap.archetype.{archetype_key}.title"),
        "archetype_tagline": translate(f"recap.archetype.{archetype_key}.tagline"),
        "verdict": translate(
            f"recap.verdict.{archetype_key}",
            matches=matches,
            total_points=_format_signed_points(total_points),
            first_rate=f"{first_rate:.1f}",
            fourth_rate=f"{fourth_rate:.1f}",
            avg_place=f"{avg_place:.2f}",
            max_score=f"{max_score:,}",
            heartbeat=heartbeat_score,
            avoid_fourth_streak=streaks["avoid_fourth_streak"],
        ),
    }

    # Extremes & penalty bill
    entries_by_match = bundle["entries_by_match"]
    narrowest_win = None
    for entry in player_entries:
        if float(entry["placement"]) != 1:
            continue
        m_entries = entries_by_match.get(int(entry["match_id"]), [])
        if len(m_entries) < 2:
            continue
        ordered = sorted(m_entries, key=lambda e: (-int(e["final_score"]), int(e["entry_id"])))
        runner_up = next((e for e in ordered if int(e["user_id"]) != user_id), None)
        if runner_up is None:
            continue
        margin = int(entry["final_score"]) - int(runner_up["final_score"])
        key = (margin, entry["played_at"], int(entry["match_id"]))
        if narrowest_win is None or key < narrowest_win["_key"]:
            narrowest_win = {
                "_key": key,
                "match_id": int(entry["match_id"]),
                "played_at": entry["played_at"],
                "score": int(entry["final_score"]),
                "final_score": int(entry["final_score"]),
                "runner_up_name": runner_up["display_name"],
                "runner_up": runner_up["display_name"],
                "runner_up_score": int(runner_up["final_score"]),
                "margin": margin,
            }
    if narrowest_win is not None:
        narrowest_win.pop("_key", None)

    escape_candidates = [
        e for e in player_entries if float(e["placement"]) < 4 and int(e["final_score"]) >= 0
    ]
    if not escape_candidates:
        escape_candidates = [e for e in player_entries if float(e["placement"]) < 4]
    if not escape_candidates:
        escape_candidates = [e for e in player_entries if int(e["final_score"]) >= 0]

    narrowest_escape = None
    if escape_candidates:
        esc = min(
            escape_candidates,
            key=lambda e: (int(e["final_score"]), e["played_at"], int(e["entry_id"])),
        )
        narrowest_escape = {
            "match_id": int(esc["match_id"]),
            "played_at": esc["played_at"],
            "score": int(esc["final_score"]),
            "final_score": int(esc["final_score"]),
            "placement": float(esc["placement"]),
        }

    hi_entry = max(
        player_entries,
        key=lambda e: (int(e["final_score"]), -int(e["entry_id"])),
    )
    highest_game = {
        "match_id": int(hi_entry["match_id"]),
        "played_at": hi_entry["played_at"],
        "score": int(hi_entry["final_score"]),
        "final_score": int(hi_entry["final_score"]),
        "placement": float(hi_entry["placement"]),
        "rank_points": round(float(hi_entry["rank_points"]), 1),
    }

    lo_entry = min(
        player_entries,
        key=lambda e: (int(e["final_score"]), int(e["entry_id"])),
    )
    lowest_game = {
        "match_id": int(lo_entry["match_id"]),
        "played_at": lo_entry["played_at"],
        "score": int(lo_entry["final_score"]),
        "final_score": int(lo_entry["final_score"]),
        "placement": float(lo_entry["placement"]),
        "rank_points": round(float(lo_entry["rank_points"]), 1),
        "busted": int(lo_entry["final_score"]) < 0,
    }

    user_penalties = bundle["penalties_by_user"].get(user_id, [])
    penalty_items = [
        {
            "match_id": int(p["match_id"]),
            "played_at": p["played_at"],
            "penalty_type": p["penalty_type"],
            "points": -abs(int(p["points"])),
            "reason": p["reason"],
        }
        for p in user_penalties
    ]
    penalty_bill = {
        "clean_record": len(penalty_items) == 0,
        "count": len(penalty_items),
        "total_points": sum(item["points"] for item in penalty_items),
        "items": penalty_items,
    }

    extremes = {
        "narrowest_win": narrowest_win,
        "narrowest_escape": narrowest_escape,
        "highest_game": highest_game,
        "lowest_game": lowest_game,
        "penalty_bill": penalty_bill,
    }

    relationships = _build_relationships(user_id, player_entries, entries_by_match)
    radar = build_player_radar(player_entries)
    stamina = _build_stamina(player_entries)

    return {
        "player": player_info,
        "summary": summary,
        "curve": curve,
        "days": days,
        "streaks": streaks,
        "seat_fate": seat_fate,
        "volatility": volatility,
        "extremes": extremes,
        "relationships": relationships,
        "radar": radar,
        "stamina": stamina,
    }
