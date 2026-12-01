"""赛季称号：固定称号目录、按赛季授予与读取。

称号以 ``(season_id, user_id)`` 为唯一键，即一个玩家在一个赛季里最多一个称号。
主页与排行榜只读取「所选赛季」的记录，新赛季启用后不会继承上一季的称号，
因此「每个赛季自动刷新」不需要定时任务，换季本身就是刷新。

固定目录在 2026-12 扩展为 12 个牌桌梗称号；更早授予的 5 个称号保留为
``LEGACY_TITLE_KEYS``，只用于继续显示历史记录，后台不再提供新授予。
"""

from __future__ import annotations

from brml.db import execute, query_all, query_one
from brml.i18n import translate
from brml.timeutils import now

# 固定称号目录；顺序即后台下拉框与图片对照表的顺序。
# 前 12 个是 2026-12 的新目录，外加一个由管理员自由填写的「自定义」。
TITLE_KEYS: tuple[str, ...] = (
    "demon_mode",
    "boar_rush",
    "iron_wall",
    "dora_dragon",
    "last_to_first",
    "kokushi_dreamer",
    "tanyao_express",
    "dealer_overtime",
    "last_tile_hunter",
    "rinshan_regular",
    "lifetime_of_luck",
    "yakitori_survivor",
)
# 旧目录：新赛季已改授新称号，这些 key 只负责历史记录还能显示原文案。
LEGACY_TITLE_KEYS: tuple[str, ...] = (
    "god_realm",
    "chicken_dog",
    "old_turtle",
    "bad_luck_king",
    "wild_boar",
)
ALL_TITLE_KEYS: tuple[str, ...] = TITLE_KEYS + LEGACY_TITLE_KEYS
CUSTOM_TITLE_KEY = "custom"

# 自定义称号的字数上限：徽标要和名字同处一行，超过 10 字在手机上会把名字挤掉。
MAX_CUSTOM_LENGTH = 10


def normalize_title_key(raw: str | None) -> str:
    """归一化后台提交的称号 key；空字符串表示「未授予」。"""
    return (raw or "").strip()


def normalize_custom_label(raw: str | None) -> str:
    """折叠自定义称号里的多余空白，避免徽标被拉开。"""
    return " ".join((raw or "").split())


def _entry(title_key: str, custom_label: str | None) -> dict | None:
    """把数据库行整理成模板可用的字典；未知 key 或空自定义视为无称号。"""
    if title_key == CUSTOM_TITLE_KEY:
        label = normalize_custom_label(custom_label)
        if not label:
            return None
        return {"key": CUSTOM_TITLE_KEY, "custom_label": label, "custom": True, "legacy": False}
    if title_key not in ALL_TITLE_KEYS:
        return None
    return {
        "key": title_key,
        "custom_label": None,
        "custom": False,
        "legacy": title_key in LEGACY_TITLE_KEYS,
    }


def title_text(entry: dict | None) -> str:
    """称号展示文案：固定称号取当前语言文案，自定义取管理员填写的原文。"""
    if not entry:
        return ""
    if entry.get("custom"):
        return entry.get("custom_label") or ""
    return translate(f"titles.option.{entry['key']}")


def title_description(entry: dict | None) -> str:
    """称号说明，用于徽标的 title 提示与后台下拉框旁的释义。"""
    if not entry:
        return ""
    return translate(f"titles.desc.{entry['key']}")


def title_options() -> list[dict]:
    """后台下拉框用的称号目录，自定义排在固定称号之后。

    历史称号不进入下拉框；后台模板会为当前记录单独补一项回显。
    """
    options = [
        {
            "key": key,
            "label": translate(f"titles.option.{key}"),
            "description": translate(f"titles.desc.{key}"),
            "custom": False,
        }
        for key in TITLE_KEYS
    ]
    options.append(
        {
            "key": CUSTOM_TITLE_KEY,
            "label": translate("titles.option.custom"),
            "description": translate("titles.desc.custom"),
            "custom": True,
        }
    )
    return options


def get_season_title_map(season_id: int) -> dict[int, dict]:
    """返回一个赛季全部已授予称号，键为用户 id，供排行榜一次取完。"""
    rows = query_all(
        "select user_id, title_key, custom_label from season_titles where season_id = ?",
        (season_id,),
    )
    titles: dict[int, dict] = {}
    for row in rows:
        entry = _entry(row["title_key"], row["custom_label"])
        if entry:
            titles[row["user_id"]] = entry
    return titles


def get_user_title(season_id: int | None, user_id: int) -> dict | None:
    """读取某玩家在指定赛季的称号；没有赛季或未授予时返回 None。"""
    if season_id is None:
        return None
    row = query_one(
        "select title_key, custom_label from season_titles where season_id = ? and user_id = ?",
        (season_id, user_id),
    )
    return _entry(row["title_key"], row["custom_label"]) if row else None


def save_user_title(
    season_id: int,
    user_id: int,
    title_key: str | None,
    custom_label: str | None,
    actor_id: int,
) -> str | None:
    """授予或清除称号；返回错误代码，成功时返回 None。

    ``title_key`` 为空即清除该赛季的称号，用一个表单同时承担授予与撤销，
    后台不需要单独的删除按钮。
    """
    if not query_one("select id from seasons where id = ?", (season_id,)):
        return "season_missing"
    if not query_one("select id from users where id = ? and is_deleted = 0", (user_id,)):
        return "user_missing"

    key = normalize_title_key(title_key)
    if not key:
        execute(
            "delete from season_titles where season_id = ? and user_id = ?",
            (season_id, user_id),
        )
        return None

    if key == CUSTOM_TITLE_KEY:
        label = normalize_custom_label(custom_label)
        if not label:
            return "custom_required"
        if len(label) > MAX_CUSTOM_LENGTH:
            return "custom_too_long"
    elif key in ALL_TITLE_KEYS:
        # 历史 key 也允许原样保存：后台对历史称号回显同一选项，管理员不
        # 改动直接保存时不会被拒绝；下拉框本身只提供新目录。
        label = None
    else:
        return "title_invalid"

    execute(
        """
        insert into season_titles (season_id, user_id, title_key, custom_label, awarded_by, awarded_at)
        values (?, ?, ?, ?, ?, ?)
        on conflict(season_id, user_id) do update set
          title_key = excluded.title_key,
          custom_label = excluded.custom_label,
          awarded_by = excluded.awarded_by,
          awarded_at = excluded.awarded_at
        """,
        (season_id, user_id, key, label, actor_id, now()),
    )
    return None
