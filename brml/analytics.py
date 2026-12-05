"""排行榜、个人图表与决赛资格等只读统计逻辑。"""

from __future__ import annotations

import json
import math
import sqlite3

from brml.db import query_all
from brml.i18n import translate
from brml.match_service import SEAT_ORDER
from brml.rules import normalize_rules

def build_placement_trend(history: list[sqlite3.Row]) -> dict:
    """把新到旧的成绩历史转换为模板可直接绘制的 SVG 折线坐标。"""
    ordered = list(reversed(history))
    if not ordered:
        return {"points": "", "nodes": []}
    left, right = 16, 96
    top, bottom = 14, 86
    span_x = right - left
    span_y = bottom - top
    nodes = []
    for idx, row in enumerate(ordered):
        x = (left + span_x / 2) if len(ordered) == 1 else left + (span_x * idx / (len(ordered) - 1))
        placement = float(row["placement"])
        y = top + ((placement - 1) / 3) * span_y
        nodes.append(
            {
                "x": round(x, 2),
                "y": round(y, 2),
                "placement": placement,
                "rank_points": row["rank_points"],
                "played_at": row["played_at"],
            }
        )
    return {
        "points": " ".join(f"{node['x']},{node['y']}" for node in nodes),
        "nodes": nodes,
    }


_RADAR_CENTER_X = 180
_RADAR_CENTER_Y = 166
_RADAR_RADIUS = 92
_RADAR_LABEL_RADIUS = 126


def _radar_angle(index: int) -> float:
    return -math.pi / 2 + index * math.pi / 3


def _radar_grid_polygons() -> list[str]:
    """生成雷达图 25%/50%/75%/100% 四圈六边形参考网格。"""
    polygons = []
    for factor in (0.25, 0.5, 0.75, 1.0):
        points = []
        for index in range(6):
            angle = _radar_angle(index)
            x = _RADAR_CENTER_X + math.cos(angle) * _RADAR_RADIUS * factor
            y = _RADAR_CENTER_Y + math.sin(angle) * _RADAR_RADIUS * factor
            points.append(f"{x:.1f},{y:.1f}")
        polygons.append(" ".join(points))
    return polygons


def _build_radar_geometry(
    values: list[float],
    labels: list[str],
    display_values: list[str],
    *,
    label_lines_list: list[list[str]] | None = None,
    descriptions: list[str] | None = None,
) -> dict:
    """把六维 0–100 指标转换为模板可直接绘制的雷达图 SVG 几何数据。"""
    metrics = []
    data_points = []
    for index in range(6):
        value = _clip100(values[index])
        angle = _radar_angle(index)
        axis_x = _RADAR_CENTER_X + math.cos(angle) * _RADAR_RADIUS
        axis_y = _RADAR_CENTER_Y + math.sin(angle) * _RADAR_RADIUS
        value_radius = _RADAR_RADIUS * value / 100
        data_points.append(
            f"{_RADAR_CENTER_X + math.cos(angle) * value_radius:.1f},"
            f"{_RADAR_CENTER_Y + math.sin(angle) * value_radius:.1f}"
        )
        label_x = _RADAR_CENTER_X + math.cos(angle) * _RADAR_LABEL_RADIUS
        label_y = _RADAR_CENTER_Y + math.sin(angle) * _RADAR_LABEL_RADIUS
        horizontal = math.cos(angle)
        anchor = "start" if horizontal > 0.35 else "end" if horizontal < -0.35 else "middle"
        label = labels[index] if index < len(labels) else ""
        metric = {
            "label": label,
            "label_lines": label_lines_list[index] if label_lines_list else [label],
            "value": display_values[index],
            "normalized": round(value, 1),
            "axis_x": round(axis_x, 1),
            "axis_y": round(axis_y, 1),
            "label_x": round(label_x, 1),
            "label_y": round(label_y, 1),
            "anchor": anchor,
        }
        if descriptions is not None:
            metric["description"] = descriptions[index]
        metrics.append(metric)

    return {
        "center_x": _RADAR_CENTER_X,
        "center_y": _RADAR_CENTER_Y,
        "grid_polygons": _radar_grid_polygons(),
        "data_points": " ".join(data_points),
        "metrics": metrics,
    }


def build_player_radar(entries: list[sqlite3.Row]) -> dict:
    """计算个人雷达图六维指标，并产出模板绘制所需的 SVG 几何数据。

    归一化口径：一位率 ×2、四位回避率 = 100 − 4位率×2、
    生存指数 = 100 × (1 − 加权风险)；其余三维（正分率、平均打点、火力）维持原口径。
    原始击飞次数与击飞回避率单独在页面展示。
    """
    match_count = len(entries)
    raw = _raw_metrics(entries)
    values = _radar_values(raw)
    display = _radar_display(raw)
    label_keys = (
        ("player.first_rate", "player.first_rate_desc"),
        ("player.positive_rate", "player.positive_rate_desc"),
        ("player.average_score", "player.average_score_desc"),
        ("player.fourth_avoidance", "player.fourth_avoidance_desc"),
        ("player.bust_avoidance", "player.bust_avoidance_desc"),
        ("player.firepower", "player.firepower_desc"),
    )
    labels = [translate(label_key) for label_key, _ in label_keys]
    descriptions = [translate(desc_key) for _, desc_key in label_keys]
    label_lines_list = [
        label.split(" ")
        if label_key in {"player.fourth_avoidance", "player.bust_avoidance"} and " " in label
        else [label]
        for (label_key, _), label in zip(label_keys, labels)
    ]
    geometry = _build_radar_geometry(
        values,
        labels,
        display,
        label_lines_list=label_lines_list,
        descriptions=descriptions,
    )
    return {
        "has_data": match_count > 0,
        "match_count": match_count,
        **geometry,
        "tobi_count": int(raw["tobi_count"]),
        "tobi_note": translate(
            "player.tobi_note",
            count=int(raw["tobi_count"]),
            rate=f"{raw['bust_avoidance']:.1f}",
        ),
    }


def build_vector_radar(
    values: list[float],
    labels: list[str],
    suffix: str = "",
    display_values: list[str] | None = None,
) -> dict:
    """根据六个 0-100 的雷达值直接生成与 build_player_radar 相同的 SVG 几何。

    ``display_values`` 若提供，则用它作为各轴标签的展示文本（如带单位的点值），
    否则回退为 ``f"{value:.1f}{suffix}"``。
    """
    resolved_display = [
        display_values[index]
        if display_values and index < len(display_values)
        else f"{_clip100(values[index]):.1f}{suffix}"
        for index in range(6)
    ]
    return {
        "has_data": True,
        **_build_radar_geometry(values, labels, resolved_display),
    }


def _raw_metrics(entries: list[sqlite3.Row]) -> dict:
    """计算单个选手的六维原始指标（百分率、均分与火力原始值）。

    其中 ``fourth_rate`` 为四位率，``hazard`` 为加权生存风险
    （(1.0·B + 0.5·L10 + 0.2·L20)/N），供生存指数换算；
    另附原始 ``tobi_count`` 与 ``bust_avoidance``（击飞次数与原始击飞回避率）供页面展示。
    """
    count = len(entries)

    def pct(value: int) -> float:
        return round(value / count * 100, 1) if count else 0.0

    first_count = sum(1 for row in entries if float(row["placement"]) == 1)
    positive_count = sum(1 for row in entries if float(row["rank_points"]) > 0)
    fourth_count = sum(1 for row in entries if float(row["placement"]) == 4)
    busted_count = sum(1 for row in entries if int(row["final_score"]) < 0)
    low_score_count = sum(1 for row in entries if 0 <= int(row["final_score"]) < 10000)
    mid_score_count = sum(1 for row in entries if 10000 <= int(row["final_score"]) < 20000)
    bust_avoid_count = sum(1 for row in entries if int(row["final_score"]) >= 0)
    average_score = (
        sum(int(row["final_score"]) for row in entries) / count
        if count
        else 0
    )
    first_scores = [int(row["final_score"]) for row in entries if float(row["placement"]) == 1]
    firepower = sum(first_scores) / len(first_scores) if first_scores else 0
    hazard = (
        (1.0 * busted_count + 0.5 * low_score_count + 0.2 * mid_score_count) / count
        if count
        else 0.0
    )
    return {
        "first_rate": pct(first_count),
        "positive_rate": pct(positive_count),
        "average_score": average_score,
        "fourth_rate": pct(fourth_count),
        "hazard": hazard,
        "tobi_count": busted_count,
        "bust_avoidance": pct(bust_avoid_count),
        "firepower": firepower,
        "count": count,
    }


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    size = len(ordered)
    if size == 0:
        return 0.0
    midpoint = size // 2
    if size % 2 == 1:
        return ordered[midpoint]
    return (ordered[midpoint - 1] + ordered[midpoint]) / 2


def _clip100(value: float) -> float:
    return max(0.0, min(float(value), 100.0))


def _radar_values(metrics: dict) -> list[float]:
    """按给定口径计算六个雷达轴的值（0-100，用于图形形状）。"""
    return [
        _clip100(metrics["first_rate"] * 2),
        _clip100(metrics["positive_rate"]),
        _clip100(metrics["average_score"] / 50000 * 100),
        _clip100(100 - metrics["fourth_rate"] * 2),
        _clip100(100 * (1 - metrics["hazard"])),
        _clip100(metrics["firepower"] / 60000 * 100),
    ]


def _radar_display(metrics: dict) -> list[str]:
    """按给定口径生成六个雷达轴的展示数值（与 _radar_values 同口径）。"""
    return [
        f"{metrics['first_rate']:.1f}%",
        f"{metrics['positive_rate']:.1f}%",
        f"{metrics['average_score']:,.0f}",
        f"{_clip100(100 - metrics['fourth_rate'] * 2):.1f}%",
        f"{_clip100(100 * (1 - metrics['hazard'])):.1f}%",
        f"{metrics['firepower']:,.0f}",
    ]


def _season_players(season_id: int) -> list[dict]:
    """返回当前赛季每位选手的六维原始指标。"""
    rows = query_all(
        """
        select me.user_id, me.final_score, me.placement, me.rank_points
        from match_entries me
        join matches m on m.id = me.match_id
        where m.season_id = ?
        order by me.user_id, m.played_at asc, m.id asc
        """,
        (season_id,),
    )
    by_user: dict[int, list] = {}
    for row in rows:
        by_user.setdefault(row["user_id"], []).append(row)
    return [_raw_metrics(entries) for entries in by_user.values()]


def season_radar_median(season_id: int) -> dict:
    """计算当前赛季所有选手六维指标的中位数，用于雷达图红色对比轮廓。"""
    players = _season_players(season_id)
    if not players:
        return {"has_data": False, "points": "", "nodes": [], "display": []}

    keys = ("first_rate", "positive_rate", "average_score", "fourth_rate", "hazard", "firepower")
    buckets = {key: [] for key in keys}
    for player in players:
        for key in keys:
            buckets[key].append(player[key])
    median_raw = {key: _median(values) for key, values in buckets.items()}
    normalized = _radar_values(median_raw)
    display = _radar_display(median_raw)

    points: list[str] = []
    nodes: list[dict] = []
    for index, value in enumerate(normalized):
        angle = _radar_angle(index)
        value_radius = _RADAR_RADIUS * _clip100(value) / 100
        x = round(_RADAR_CENTER_X + math.cos(angle) * value_radius, 1)
        y = round(_RADAR_CENTER_Y + math.sin(angle) * value_radius, 1)
        points.append(f"{x},{y}")
        nodes.append({"x": x, "y": y})

    return {
        "has_data": True,
        "points": " ".join(points),
        "nodes": nodes,
        "display": display,
    }


def get_leaderboard(season_id: int) -> list[dict]:
    """聚合指定赛季的成绩；罚分已包含在 ``rank_points`` 中。"""
    rows = query_all(
        """
        select
            u.id as user_id,
            u.display_name,
            u.avatar,
            u.avatar_upload,
            count(me.id) as matches,
            round(coalesce(sum(me.rank_points), 0), 1) as total_points,
            round(avg(me.placement), 2) as avg_place,
            round(avg(case when me.placement = 1 then 1.0 else 0 end) * 100, 1) as first_rate,
            round(avg(case when me.placement = 2 then 1.0 else 0 end) * 100, 1) as second_rate,
            round(avg(case when me.placement = 3 then 1.0 else 0 end) * 100, 1) as third_rate,
            round(avg(case when me.placement = 4 then 1.0 else 0 end) * 100, 1) as fourth_rate,
            coalesce(sum(me.penalty_points), 0) as penalty_points
        from users u
        join match_entries me on me.user_id = u.id
        join matches m on m.id = me.match_id
        where m.season_id = ?
        group by u.id, u.display_name, u.avatar, u.avatar_upload
        order by total_points desc, avg_place asc, matches desc
        """,
        (season_id,),
    )
    return [dict(row) for row in rows]


def build_finals_status(season: sqlite3.Row, rows: list[dict], user: sqlite3.Row | None) -> dict:
    """根据排行榜前四/后四和最低局数计算当前用户的杯赛资格。"""
    rules = normalize_rules(json.loads(season["rules_json"]))
    required_matches = int(rules["points"].get("final_required_matches", 8))
    if user is None:
        return {
            "logged_in": False,
            "required_matches": required_matches,
            "matches": 0,
            "remaining_matches": required_matches,
            "matches_met": False,
            "cup_status": translate("finals.login_to_view"),
            "championship_gap": None,
            "yakitori_gap": None,
        }

    user_row = next((row for row in rows if row["user_id"] == user["id"]), None)
    user_rank = next((idx for idx, row in enumerate(rows, start=1) if row["user_id"] == user["id"]), None)
    if user_row is None:
        normalized_name = user["display_name"].strip().lower()
        user_rank, user_row = next(
            (
                (idx, row)
                for idx, row in enumerate(rows, start=1)
                if row["display_name"].strip().lower() == normalized_name
            ),
            (None, None),
        )
    matches = int(user_row["matches"]) if user_row else 0
    points = float(user_row["total_points"]) if user_row else 0.0
    remaining_matches = max(required_matches - matches, 0)
    matches_met = remaining_matches == 0

    bottom_start_rank = max(len(rows) - 3, 1)
    is_top_four = user_rank is not None and user_rank <= 4
    is_bottom_four = user_rank is not None and user_rank >= bottom_start_rank and len(rows) >= 4
    championship_cutoff = float(rows[3]["total_points"]) if len(rows) >= 4 else None
    yakitori_cutoff = float(rows[bottom_start_rank - 1]["total_points"]) if len(rows) >= 4 else None

    if is_top_four:
        cup_status = translate("finals.championship_met")
        championship_gap = 0
        yakitori_gap = None
    elif is_bottom_four:
        cup_status = translate("finals.yakitori_met")
        championship_gap = None
        yakitori_gap = 0
    else:
        championship_gap = max(round((championship_cutoff or 0) - points, 1), 0) if championship_cutoff is not None else None
        yakitori_gap = max(round(points - (yakitori_cutoff or 0), 1), 0) if yakitori_cutoff is not None else None
        if championship_gap is None or yakitori_gap is None:
            cup_status = translate("finals.not_enough_data")
        else:
            cup_status = translate("finals.not_met")

    return {
        "logged_in": True,
        "required_matches": required_matches,
        "matches": matches,
        "remaining_matches": remaining_matches,
        "matches_met": matches_met,
        "rank": user_rank,
        "points": points,
        "cup_status": cup_status,
        "championship_gap": championship_gap,
        "yakitori_gap": yakitori_gap,
    }


def build_player_summary(entries: list[sqlite3.Row]) -> dict | None:
    """从成绩明细聚合个人概览；无场次时返回 None，由页面显示空值。"""
    games = len(entries)
    if not games:
        return None
    placements = [float(entry["placement"]) for entry in entries]
    return {
        "matches": games,
        "total_points": round(sum(float(entry["rank_points"]) for entry in entries), 1),
        "avg_place": round(sum(placements) / games, 2),
        "first_rate": round(sum(1 for value in placements if value == 1) * 100 / games, 1),
        "second_rate": round(sum(1 for value in placements if value == 2) * 100 / games, 1),
        "third_rate": round(sum(1 for value in placements if value == 3) * 100 / games, 1),
        "fourth_rate": round(sum(1 for value in placements if value == 4) * 100 / games, 1),
    }


def build_seat_stats(entries: list[sqlite3.Row]) -> dict:
    """按起家座位汇总 1-4 位率与平均终局点数。

    只统计 seat 已记录的场次；并列顺位（1.5/2.5/3.5）不计入任何单一位次，
    因此四档比率之和可能低于 100%。没有样本的座位仍返回一行，供页面占位。
    """
    buckets = {
        seat: {"games": 0, "first": 0, "second": 0, "third": 0, "fourth": 0, "score_total": 0}
        for seat in SEAT_ORDER
    }
    for entry in entries:
        seat = entry["seat"]
        bucket = buckets.get(seat)
        if bucket is None:
            continue
        bucket["games"] += 1
        bucket["score_total"] += int(entry["final_score"])
        placement = float(entry["placement"])
        if placement == 1:
            bucket["first"] += 1
        elif placement == 2:
            bucket["second"] += 1
        elif placement == 3:
            bucket["third"] += 1
        elif placement == 4:
            bucket["fourth"] += 1

    rows = []
    total = 0
    for seat in SEAT_ORDER:
        bucket = buckets[seat]
        games = bucket["games"]
        total += games
        if not games:
            rows.append(
                {
                    "seat": seat,
                    "games": 0,
                    "first_rate": None,
                    "second_rate": None,
                    "third_rate": None,
                    "fourth_rate": None,
                    "avg_score": None,
                }
            )
            continue
        rows.append(
            {
                "seat": seat,
                "games": games,
                "first_rate": round(bucket["first"] * 100 / games, 1),
                "second_rate": round(bucket["second"] * 100 / games, 1),
                "third_rate": round(bucket["third"] * 100 / games, 1),
                "fourth_rate": round(bucket["fourth"] * 100 / games, 1),
                "avg_score": round(bucket["score_total"] / games),
            }
        )
    return {"has_data": total > 0, "games": total, "rows": rows}
