"""荣誉墙公开页与超级管理员录入的回归测试。"""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

import app as application
from werkzeug.security import generate_password_hash

from brml.config import ADMIN_PASSWORD_MIGRATION
from brml.honours import get_season_honours


class HonoursTests(unittest.TestCase):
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

    def _login_admin(self) -> None:
        response = self.client.post(
            "/login",
            data={"email": "admin@example.com", "password": "test-admin-password"},
        )
        self.assertEqual(response.status_code, 302)

    def _demo_ids(self) -> tuple[int, int, int]:
        with sqlite3.connect(self.database) as db:
            season_id = db.execute(
                "select id from seasons where status = 'active' order by id desc limit 1"
            ).fetchone()[0]
            users = db.execute(
                "select id from users where email != 'admin@example.com' and is_deleted = 0 order by id limit 2"
            ).fetchall()
        return season_id, users[0][0], users[1][0]

    def test_public_page_shows_computed_records_and_nav(self) -> None:
        season_id, _, _ = self._demo_ids()
        response = self.client.get(f"/honours?season_id={season_id}")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("最高打点记录", body)
        self.assertIn("50,100", body)
        self.assertIn("被击飞之最", body)
        self.assertIn("本赛季最低分", body)
        self.assertIn("冠军杯", body)
        self.assertIn("烧鸡杯", body)
        self.assertNotIn("管理荣誉墙", body)
        self.assertIn('href="/honours"', self.client.get("/").get_data(as_text=True))

    def test_admin_requires_super_admin(self) -> None:
        anonymous = self.client.get("/honours/admin")
        self.assertEqual(anonymous.status_code, 302)
        self.assertTrue(anonymous.headers["Location"].startswith("/login"))
        self.assertIn("next=/honours/admin", anonymous.headers["Location"])

    def test_non_admin_cannot_open_admin_page(self) -> None:
        response = self.client.post(
            "/login",
            data={"email": "emma@example.com", "password": "demo1234"},
        )
        self.assertEqual(response.status_code, 302)
        admin_page = self.client.get("/honours/admin")
        self.assertEqual(admin_page.status_code, 302)
        self.assertEqual(admin_page.headers["Location"], "/")

    def test_bust_leader_uses_negative_final_scores(self) -> None:
        season_id, target_id, other_id = self._demo_ids()
        with sqlite3.connect(self.database) as db:
            db.execute(
                "delete from match_entries where match_id in (select id from matches where season_id = ?) and final_score < 0",
                (season_id,),
            )
            for index, played_at in enumerate(("2026-09-01 19:00:00", "2026-09-02 19:00:00")):
                match_id = db.execute(
                    "insert into matches (season_id, played_at, table_name, created_at) values (?, ?, 'casual', ?)",
                    (season_id, played_at, played_at),
                ).lastrowid
                db.execute(
                    "insert into match_entries (match_id, user_id, final_score, placement, rank_points) values (?, ?, -1200, 4, -20)",
                    (match_id, target_id),
                )
                if index == 0:
                    db.execute(
                        "insert into match_entries (match_id, user_id, final_score, placement, rank_points) values (?, ?, -400, 3, -10)",
                        (match_id, other_id),
                    )
            db.commit()
        with application.app.app_context():
            data = get_season_honours({"id": season_id, "name": "test"})
        self.assertIsNotNone(data["bust"])
        self.assertEqual(data["bust"]["user_id"], target_id)
        self.assertEqual(data["bust"]["busts"], 2)
        self.assertIsNotNone(data["lowest"])
        self.assertEqual(data["lowest"]["user_id"], target_id)
        self.assertEqual(data["lowest"]["final_score"], -1200)

    def test_super_admin_can_set_cup_winners_and_public_page_reads_them(self) -> None:
        self._login_admin()
        season_id, champion_id, yakitori_id = self._demo_ids()

        admin_page = self.client.get("/honours/admin")
        self.assertEqual(admin_page.status_code, 200)
        self.assertIn("管理荣誉墙", admin_page.get_data(as_text=True))
        self.assertIn("管理荣誉墙", self.client.get("/honours").get_data(as_text=True))

        response = self.client.post(
            "/honours/admin",
            data={
                "season_id": season_id,
                "champion_user_id": champion_id,
                "yakitori_user_id": yakitori_id,
            },
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("杯赛胜者已保存", response.get_data(as_text=True))

        with sqlite3.connect(self.database) as db:
            row = db.execute(
                "select champion_user_id, yakitori_user_id from season_honours where season_id = ?",
                (season_id,),
            ).fetchone()
            self.assertEqual(row[0], champion_id)
            self.assertEqual(row[1], yakitori_id)
            champion_name = db.execute(
                "select display_name from users where id = ?", (champion_id,)
            ).fetchone()[0]
            yakitori_name = db.execute(
                "select display_name from users where id = ?", (yakitori_id,)
            ).fetchone()[0]

        public_page = self.client.get(f"/honours?season_id={season_id}").get_data(as_text=True)
        self.assertIn(champion_name, public_page)
        self.assertIn(yakitori_name, public_page)

    def test_admin_rejects_same_player_for_both_cups(self) -> None:
        self._login_admin()
        season_id, champion_id, _ = self._demo_ids()
        response = self.client.post(
            "/honours/admin",
            data={
                "season_id": season_id,
                "champion_user_id": champion_id,
                "yakitori_user_id": champion_id,
            },
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("不能是同一位玩家", response.get_data(as_text=True))
        with sqlite3.connect(self.database) as db:
            row = db.execute(
                "select 1 from season_honours where season_id = ?",
                (season_id,),
            ).fetchone()
        self.assertIsNone(row)

    def test_unset_winners_are_not_derived_from_standings(self) -> None:
        season_id, _, _ = self._demo_ids()
        public_page = self.client.get(f"/honours?season_id={season_id}").get_data(as_text=True)
        self.assertIn("待录入", public_page)
        with sqlite3.connect(self.database) as db:
            row = db.execute(
                "select 1 from season_honours where season_id = ?",
                (season_id,),
            ).fetchone()
        self.assertIsNone(row)


if __name__ == "__main__":
    unittest.main()
