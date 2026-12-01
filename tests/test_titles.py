"""赛季称号的后台授予、展示与换季刷新的回归测试。"""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

import app as application
from werkzeug.security import generate_password_hash

from brml.config import ADMIN_PASSWORD_MIGRATION
from brml.migrations import ensure_season_titles_table, ensure_title_catalog


class SeasonTitleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = Path(self.temp_dir.name) / "test.db"
        self.original_database = application.app.config["DATABASE_PATH"]
        self.original_seed_setting = application.app.config["SEED_DEMO_DATA"]
        application.app.config.update(DATABASE_PATH=self.database, SEED_DEMO_DATA=True)
        with application.app.app_context():
            application.init_db(force=True)
        with sqlite3.connect(self.database) as db:
            db.execute(
                "update users set password_hash = ? where email = 'admin@example.com'",
                (generate_password_hash("test-admin-password", method="pbkdf2:sha256"),),
            )
            db.execute(
                "insert or replace into app_migrations (name, applied_at) values (?, 'test')",
                (ADMIN_PASSWORD_MIGRATION,),
            )
            db.commit()
        application.app.config.update(TESTING=True, SECRET_KEY="test-secret")
        self.client = application.app.test_client()

    def tearDown(self) -> None:
        application.app.config.update(
            DATABASE_PATH=self.original_database,
            SEED_DEMO_DATA=self.original_seed_setting,
        )
        self.temp_dir.cleanup()

    # ----- 测试辅助 -----

    def _login_admin(self) -> None:
        response = self.client.post(
            "/login",
            data={"email": "admin@example.com", "password": "test-admin-password"},
        )
        self.assertEqual(response.status_code, 302)

    def _active_season_id(self) -> int:
        with sqlite3.connect(self.database) as db:
            return db.execute(
                "select id from seasons where status = 'active' order by id desc limit 1"
            ).fetchone()[0]

    def _season_player(self, season_id: int) -> tuple[int, str]:
        """挑一位在该赛季有成绩的玩家：只有上榜的人才会出现在排行榜。"""
        with sqlite3.connect(self.database) as db:
            row = db.execute(
                """
                select u.id, u.display_name
                from users u
                join match_entries me on me.user_id = u.id
                join matches m on m.id = me.match_id
                where m.season_id = ? and u.is_deleted = 0
                order by u.id
                limit 1
                """,
                (season_id,),
            ).fetchone()
        return row[0], row[1]

    def _assign(self, season_id: int, user_id: int, title_key: str, custom_label: str = "") -> None:
        response = self.client.post(
            f"/admin/users/{user_id}/title",
            data={"season_id": season_id, "title_key": title_key, "custom_label": custom_label},
        )
        self.assertEqual(response.status_code, 302)

    def _titles_in_db(self, season_id: int) -> list[tuple]:
        with sqlite3.connect(self.database) as db:
            return db.execute(
                "select user_id, title_key, custom_label from season_titles where season_id = ?",
                (season_id,),
            ).fetchall()

    def _create_active_season(self, name: str = "S12") -> int:
        """把现有 active 赛季归档并插入一个新的 active 赛季，模拟换季。"""
        with sqlite3.connect(self.database) as db:
            rules = db.execute(
                "select rules_json from seasons where status = 'active' order by id desc limit 1"
            ).fetchone()[0]
            db.execute("update seasons set status = 'archived' where status = 'active'")
            cursor = db.execute(
                """
                insert into seasons (name, status, start_date, rules_json, version, created_at, updated_at)
                values (?, 'active', '2026-11-01', ?, 1, '2026-11-01 00:00:00', '2026-11-01 00:00:00')
                """,
                (name, rules),
            )
            db.commit()
            return cursor.lastrowid

    # ----- 后台 -----

    def test_admin_titles_tab_defaults_to_active_season(self) -> None:
        season_id = self._active_season_id()
        self._login_admin()
        response = self.client.get("/admin/users?tab=titles")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("赛季称号", body)
        self.assertIn(f'name="season_id" value="{season_id}"', body)
        # 12 个固定称号 + 自定义都出现在下拉框里。
        for label in (
            "鬼神境", "野猪冲撞", "铁壁", "宝牌龙王", "南四逆袭", "国士追梦人",
            "断幺急先锋", "连庄不下班", "绝张猎手", "岭上常客", "阳寿之手",
            "烧鸟幸存者", "自定义",
        ):
            self.assertIn(label, body)
        self.assertIn("未授予", body)

    def test_admin_assigns_preset_title_shown_on_leaderboard_and_profile(self) -> None:
        season_id = self._active_season_id()
        user_id, name = self._season_player(season_id)
        self._login_admin()

        self._assign(season_id, user_id, "demon_mode")

        self.assertEqual(self._titles_in_db(season_id), [(user_id, "demon_mode", None)])
        leaderboard = self.client.get("/leaderboard").get_data(as_text=True)
        self.assertIn('data-title-key="demon_mode"', leaderboard)
        self.assertIn("鬼神境", leaderboard)
        profile = self.client.get(f"/players/{user_id}").get_data(as_text=True)
        self.assertIn('data-title-key="demon_mode"', profile)
        # 后台卡片上也能看到当前称号，并回显到下拉框。
        admin = self.client.get(f"/admin/users?tab=titles&season_id={season_id}").get_data(as_text=True)
        self.assertIn('data-title-key="demon_mode"', admin)
        self.assertIn("已授予 1 /", admin)

    def test_custom_title_requires_text_and_renders_verbatim(self) -> None:
        season_id = self._active_season_id()
        user_id, _ = self._season_player(season_id)
        self._login_admin()

        self._assign(season_id, user_id, "custom", "")
        self.assertEqual(self._titles_in_db(season_id), [])
        rejected = self.client.get(f"/admin/users?tab=titles&season_id={season_id}").get_data(as_text=True)
        self.assertIn("请填写称号内容", rejected)

        self._assign(season_id, user_id, "custom", "牌桌诗人")
        self.assertEqual(self._titles_in_db(season_id), [(user_id, "custom", "牌桌诗人")])
        leaderboard = self.client.get("/leaderboard").get_data(as_text=True)
        self.assertIn('data-title-key="custom"', leaderboard)
        self.assertIn("牌桌诗人", leaderboard)

        # 超过 10 字被拒绝，原有称号保持不变。
        self._assign(season_id, user_id, "custom", "十二个字的自定义称号啦")
        self.assertEqual(self._titles_in_db(season_id), [(user_id, "custom", "牌桌诗人")])
        rejected = self.client.get(f"/admin/users?tab=titles&season_id={season_id}").get_data(as_text=True)
        self.assertIn("最多 10 个字", rejected)

    def test_invalid_key_and_clear(self) -> None:
        season_id = self._active_season_id()
        user_id, _ = self._season_player(season_id)
        self._login_admin()

        self._assign(season_id, user_id, "not_a_title")
        self.assertEqual(self._titles_in_db(season_id), [])

        self._assign(season_id, user_id, "boar_rush")
        self.assertEqual(self._titles_in_db(season_id), [(user_id, "boar_rush", None)])

        # 选择「未授予」即清除。
        self._assign(season_id, user_id, "")
        self.assertEqual(self._titles_in_db(season_id), [])
        self.assertNotIn('data-title-key="boar_rush"', self.client.get("/leaderboard").get_data(as_text=True))

    def test_season_rollover_hides_old_title_but_keeps_history(self) -> None:
        season_a = self._active_season_id()
        user_id, _ = self._season_player(season_a)
        self._login_admin()
        self._assign(season_a, user_id, "demon_mode")

        season_b = self._create_active_season()

        # 新赛季的排行榜、玩家主页都不再显示上一季称号。
        self.assertNotIn('data-title-key="demon_mode"', self.client.get("/leaderboard").get_data(as_text=True))
        self.assertNotIn(
            'data-title-key="demon_mode"',
            self.client.get(f"/players/{user_id}").get_data(as_text=True),
        )
        self.assertNotIn(
            'data-title-key="demon_mode"',
            self.client.get(f"/admin/users?tab=titles&season_id={season_b}").get_data(as_text=True),
        )

        # 回看上一季仍然显示，历史记录没有丢。
        self.assertIn(
            'data-title-key="demon_mode"',
            self.client.get(f"/leaderboard?season_id={season_a}").get_data(as_text=True),
        )
        self.assertIn(
            'data-title-key="demon_mode"',
            self.client.get(f"/players/{user_id}?season={season_a}").get_data(as_text=True),
        )
        self.assertIn(
            'data-title-key="demon_mode"',
            self.client.get(f"/admin/users?tab=titles&season_id={season_a}").get_data(as_text=True),
        )
        self.assertEqual(self._titles_in_db(season_a), [(user_id, "demon_mode", None)])

    def test_only_super_admin_can_manage_titles(self) -> None:
        season_id = self._active_season_id()
        user_id, _ = self._season_player(season_id)

        anonymous = self.client.post(
            f"/admin/users/{user_id}/title",
            data={"season_id": season_id, "title_key": "boar_rush"},
        )
        self.assertEqual(anonymous.status_code, 302)
        self.assertTrue(anonymous.headers["Location"].startswith("/login"))

        with sqlite3.connect(self.database) as db:
            referee_id = db.execute(
                "select id from users where role = 'referee' and is_deleted = 0 limit 1"
            ).fetchone()[0]
        with self.client.session_transaction() as session:
            session["user_id"] = referee_id

        forbidden = self.client.post(
            f"/admin/users/{user_id}/title",
            data={"season_id": season_id, "title_key": "boar_rush"},
        )
        self.assertEqual(forbidden.status_code, 302)
        self.assertEqual(forbidden.headers["Location"], "/")
        self.assertEqual(self._titles_in_db(season_id), [])

    def test_profile_title_dialog_shows_meaning(self) -> None:
        season_id = self._active_season_id()
        user_id, _ = self._season_player(season_id)
        self._login_admin()
        self._assign(season_id, user_id, "demon_mode")

        body = self.client.get(f"/players/{user_id}").get_data(as_text=True)
        self.assertIn('data-title-dialog', body)
        self.assertIn('aria-haspopup="dialog"', body)
        self.assertIn('<dialog class="title-dialog"', body)
        self.assertIn("读牌和攻防判断准得离谱", body)
        self.assertIn("点击查看称号含义", body)

        # 英文界面同样显示对应的英文含义。
        self.client.get("/language/en")
        body = self.client.get(f"/players/{user_id}").get_data(as_text=True)
        self.assertIn("Demon Mode", body)
        self.assertIn("Reads the table and every attack-or-fold call", body)

    def test_legacy_title_still_renders_and_can_be_kept(self) -> None:
        season_id = self._active_season_id()
        user_id, _ = self._season_player(season_id)
        with sqlite3.connect(self.database) as db:
            db.execute(
                "insert or replace into season_titles"
                " (season_id, user_id, title_key, custom_label, awarded_by, awarded_at)"
                " values (?, ?, 'chicken_dog', null, 1, '2026-12-01 00:00:00')",
                (season_id, user_id),
            )
            db.commit()
        self._login_admin()

        leaderboard = self.client.get("/leaderboard").get_data(as_text=True)
        self.assertIn('data-title-key="chicken_dog"', leaderboard)
        self.assertIn("鸡打狗摸", leaderboard)
        profile = self.client.get(f"/players/{user_id}").get_data(as_text=True)
        self.assertIn("打牌全凭手感", profile)

        admin = self.client.get(f"/admin/users?tab=titles&season_id={season_id}").get_data(as_text=True)
        self.assertIn("鸡打狗摸 · 历史", admin)
        self.assertIn("旧目录的称号", admin)

        # 原样保存历史 key 不会被拒绝，记录保持不变。
        self._assign(season_id, user_id, "chicken_dog")
        self.assertEqual(self._titles_in_db(season_id), [(user_id, "chicken_dog", None)])

    def test_title_catalog_migration_moves_god_realm(self) -> None:
        season_id = self._active_season_id()
        user_id, _ = self._season_player(season_id)
        with sqlite3.connect(self.database) as db:
            db.execute(
                "insert or replace into season_titles"
                " (season_id, user_id, title_key, custom_label, awarded_by, awarded_at)"
                " values (?, ?, 'god_realm', null, 1, '2026-12-01 00:00:00')",
                (season_id, user_id),
            )
            db.commit()
        with application.app.app_context():
            ensure_title_catalog()
            ensure_title_catalog()
        self.assertEqual(self._titles_in_db(season_id), [(user_id, "demon_mode", None)])
        with sqlite3.connect(self.database) as db:
            applied = db.execute(
                "select count(*) from app_migrations where name = 'title-catalog-2026-12'"
            ).fetchone()[0]
        self.assertEqual(applied, 1)

    def test_titles_tab_handles_no_season(self) -> None:
        with sqlite3.connect(self.database) as db:
            db.execute("delete from match_entries")
            db.execute("delete from matches")
            db.execute("delete from season_titles")
            db.execute("delete from seasons")
            db.commit()
        self._login_admin()
        response = self.client.get("/admin/users?tab=titles")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("还没有赛季", body)
        self.assertNotIn('name="season_id"', body)

    def test_titles_table_migration_is_idempotent(self) -> None:
        with application.app.app_context():
            ensure_season_titles_table()
            ensure_season_titles_table()
        with sqlite3.connect(self.database) as db:
            columns = [row[1] for row in db.execute("pragma table_info(season_titles)")]
        self.assertEqual(
            columns,
            ["season_id", "user_id", "title_key", "custom_label", "awarded_by", "awarded_at"],
        )


if __name__ == "__main__":
    unittest.main()
