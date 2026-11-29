"""荣誉墙：按赛季汇总打点、击飞记录，并保存管理员录入的杯赛胜者。"""

from __future__ import annotations

from brml.db import execute, query_all, query_one
from brml.timeutils import now


def _winner_from_row(row, prefix: str) -> dict | None:
    """把左连接得到的胜者字段整理成模板直接使用的字典。"""
    if row is None or not row[f"{prefix}_user_id"]:
        return None
    return {
        "user_id": row[f"{prefix}_user_id"],
        "display_name": row[f"{prefix}_display_name"],
        "avatar": row[f"{prefix}_avatar"],
        "avatar_upload": row[f"{prefix}_avatar_upload"],
    }


def _manual_winners(season_id: int) -> tuple[dict | None, dict | None]:
    """读取超级管理员为赛季录入的两座杯赛胜者。"""
    row = query_one(
        """
        select h.season_id,
               h.champion_user_id, h.yakitori_user_id, h.updated_at,
               c.display_name as champion_display_name,
               c.avatar as champion_avatar,
               c.avatar_upload as champion_avatar_upload,
               y.display_name as yakitori_display_name,
               y.avatar as yakitori_avatar,
               y.avatar_upload as yakitori_avatar_upload
        from season_honours h
        left join users c on c.id = h.champion_user_id
        left join users y on y.id = h.yakitori_user_id
        where h.season_id = ?
        """,
        (season_id,),
    )
    return _winner_from_row(row, "champion"), _winner_from_row(row, "yakitori")


def get_season_honours(season) -> dict:
    """汇总一个赛季的公开荣誉数据。

    - 最高打点：单局终局点数最高值，同分时取更早完成的一局。
    - 被击飞：终局点数为负的场次；没有负分记录时返回 None。
    - 冠军杯 / 烧鸡杯：只读取 season_honours 的人工录入，不从排名推导。
    """
    season = dict(season)
    season_id = season["id"]

    top_scores = [
        dict(row)
        for row in query_all(
            """
            select me.final_score, me.id as entry_id,
                   m.played_at, m.table_name,
                   u.id as user_id, u.display_name, u.avatar, u.avatar_upload
            from match_entries me
            join matches m on m.id = me.match_id
            join users u on u.id = me.user_id
            where m.season_id = ?
            order by me.final_score desc, m.played_at asc, me.id asc
            limit 3
            """,
            (season_id,),
        )
    ]

    lowest_row = query_one(
        """
        select me.final_score, me.id as entry_id,
               m.played_at, m.table_name,
               u.id as user_id, u.display_name, u.avatar, u.avatar_upload
        from match_entries me
        join matches m on m.id = me.match_id
        join users u on u.id = me.user_id
        where m.season_id = ?
        order by me.final_score asc, m.played_at asc, me.id asc
        limit 1
        """,
        (season_id,),
    )

    bust = query_one(
        """
        select u.id as user_id, u.display_name, u.avatar, u.avatar_upload,
               count(*) as busts
        from match_entries me
        join matches m on m.id = me.match_id
        join users u on u.id = me.user_id
        where m.season_id = ? and me.final_score < 0
        group by u.id
        order by busts desc, u.display_name asc
        limit 1
        """,
        (season_id,),
    )

    counts = query_one(
        """
        select count(distinct m.id) as matches,
               count(distinct me.user_id) as players
        from matches m
        left join match_entries me on me.match_id = m.id
        where m.season_id = ?
        """,
        (season_id,),
    )

    champion, yakitori = _manual_winners(season_id)
    return {
        "season": season,
        "matches": int(counts["matches"] or 0),
        "players": int(counts["players"] or 0),
        "highest": top_scores[0] if top_scores else None,
        "top_scores": top_scores,
        "lowest": dict(lowest_row) if lowest_row else None,
        "bust": dict(bust) if bust else None,
        "champion": champion,
        "yakitori": yakitori,
    }


def get_all_time_high() -> int | None:
    """返回全站所有赛季的单局最高终局点数。"""
    row = query_one("select max(final_score) as score from match_entries")
    return int(row["score"]) if row and row["score"] is not None else None


def get_season_rows() -> list[dict]:
    """按开始日期倒序返回所有赛季，供荣誉墙与后台共用。"""
    return [dict(row) for row in query_all("select * from seasons order by start_date desc, id desc")]


def get_honours_admin_rows() -> list[dict]:
    """后台列表：每个赛季附上当前胜者。"""
    rows = []
    for season in get_season_rows():
        data = get_season_honours(season)
        data["champion_user_id"] = data["champion"]["user_id"] if data["champion"] else None
        data["yakitori_user_id"] = data["yakitori"]["user_id"] if data["yakitori"] else None
        rows.append(data)
    return rows


def save_season_honours(
    season_id: int,
    champion_user_id: int | None,
    yakitori_user_id: int | None,
    actor_id: int,
) -> str | None:
    """保存一座或两座杯赛胜者；返回错误代码，成功时返回 None。"""
    if not query_one("select id from seasons where id = ?", (season_id,)):
        return "season_missing"

    for user_id in (champion_user_id, yakitori_user_id):
        if user_id is None:
            continue
        if not query_one(
            "select id from users where id = ? and is_deleted = 0",
            (user_id,),
        ):
            return "player_invalid"

    if champion_user_id is not None and champion_user_id == yakitori_user_id:
        return "same_player"

    timestamp = now()
    execute(
        """
        insert into season_honours (
          season_id, champion_user_id, yakitori_user_id, updated_by, updated_at
        ) values (?, ?, ?, ?, ?)
        on conflict(season_id) do update set
          champion_user_id = excluded.champion_user_id,
          yakitori_user_id = excluded.yakitori_user_id,
          updated_by = excluded.updated_by,
          updated_at = excluded.updated_at
        """,
        (season_id, champion_user_id, yakitori_user_id, actor_id, timestamp),
    )
    return None
