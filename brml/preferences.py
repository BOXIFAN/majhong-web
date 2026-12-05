"""玩家个人偏好：签名、称号展示方式等轻配置，统一存在 users.preferences_json。"""

from __future__ import annotations

import json

from brml.db import execute, query_all, query_one

BIO_MAX_LENGTH = 60
TITLE_VISIBILITY_OPTIONS: tuple[str, ...] = ("all", "profile_only", "hidden")
DEFAULT_TITLE_VISIBILITY = "all"


def normalize_bio(raw: str | None) -> str:
    """折叠多行与多余空白，保持签名在玩家档案页紧凑单段展示。"""
    return " ".join((raw or "").split())


def parse_preferences(raw: str | None) -> dict:
    """安全解析 JSON 偏好并补齐默认值；遇到脏数据自动回退默认。"""
    data: dict = {}
    if raw:
        try:
            loaded = json.loads(raw)
            if isinstance(loaded, dict):
                data = loaded
        except (TypeError, ValueError):
            data = {}
    bio = normalize_bio(data.get("bio"))[:BIO_MAX_LENGTH]
    visibility = data.get("title_visibility")
    if visibility not in TITLE_VISIBILITY_OPTIONS:
        visibility = DEFAULT_TITLE_VISIBILITY
    return {
        "bio": bio,
        "title_visibility": visibility,
    }


def get_user_preferences(user) -> dict:
    """从 sqlite3.Row / dict 读取规范化后的用户偏好。"""
    if not user:
        return parse_preferences(None)
    raw = user["preferences_json"] if "preferences_json" in user.keys() else None
    return parse_preferences(raw)


def save_user_preferences(
    user_id: int,
    *,
    bio: str | None = None,
    title_visibility: str | None = None,
) -> tuple[dict | None, str | None]:
    """校验并保存用户偏好，返回 ``(新偏好, 错误码)``。"""
    row = query_one("select preferences_json from users where id = ? and is_deleted = 0", (user_id,))
    if not row:
        return None, "user_missing"
    prefs = parse_preferences(row["preferences_json"])

    if bio is not None:
        cleaned_bio = normalize_bio(bio)
        if len(cleaned_bio) > BIO_MAX_LENGTH:
            return None, "bio_too_long"
        prefs["bio"] = cleaned_bio

    if title_visibility is not None:
        normalized_vis = title_visibility.strip()
        if normalized_vis not in TITLE_VISIBILITY_OPTIONS:
            return None, "title_visibility_invalid"
        prefs["title_visibility"] = normalized_vis

    execute(
        "update users set preferences_json = ? where id = ?",
        (json.dumps(prefs, ensure_ascii=False), user_id),
    )
    return prefs, None


def get_title_visibility_map(user_ids: list[int]) -> dict[int, str]:
    """批量读取一批用户的称号展示策略，避免排行榜逐行查库。"""
    if not user_ids:
        return {}
    placeholders = ",".join("?" for _ in user_ids)
    rows = query_all(
        f"select id, preferences_json from users where id in ({placeholders})",
        tuple(user_ids),
    )
    return {
        row["id"]: parse_preferences(row["preferences_json"])["title_visibility"]
        for row in rows
    }
