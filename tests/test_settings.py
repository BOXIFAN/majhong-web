"""玩家个人设置页测试：个人签名、称号展示控制、账号改密与 CSV 导出。"""

from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from werkzeug.security import generate_password_hash

import app as application
from brml.db import init_db
from brml.migrations import ensure_schema
from brml.titles import save_user_title


class PlayerSettingsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = Path(self.temp_dir.name) / "settings.db"
        application.app.config.update(
            TESTING=True,
            DATABASE_PATH=self.database,
            SEED_DEMO_DATA=True,
        )
        with application.app.app_context():
            init_db(force=True)
            ensure_schema()
            self.player_id = self._pick_player()
        self.client = application.app.test_client()

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def _pick_player(self) -> int:
        with sqlite3.connect(self.database) as db:
            db.row_factory = sqlite3.Row
            row = db.execute(
                "select id from users where role = 'user' and is_deleted = 0 order by id asc limit 1"
            ).fetchone()
            db.execute(
                "update users set password_hash = ? where id = ?",
                (generate_password_hash("old-password-123", method="pbkdf2:sha256"), row["id"]),
            )
            db.commit()
            return int(row["id"])

    def _login_as(self, user_id: int) -> None:
        with self.client.session_transaction() as sess:
            sess["user_id"] = user_id

    def test_guest_redirected_from_settings_and_export(self) -> None:
        for path in ("/account/settings", "/account/export"):
            res = self.client.get(path)
            self.assertEqual(res.status_code, 302)
            self.assertIn("/login", res.headers["Location"])

    def test_update_bio_renders_on_profile_and_rejects_overflow(self) -> None:
        self._login_as(self.player_id)
        res = self.client.post(
            "/account/settings",
            data={"section": "profile", "bio": "  门清立直派\n周六常驻东家  "},
            follow_redirects=True,
        )
        self.assertEqual(res.status_code, 200)
        profile_html = self.client.get(f"/players/{self.player_id}").get_data(as_text=True)
        self.assertIn("门清立直派 周六常驻东家", profile_html)

        # 超长签名被拒绝且不覆盖原签名。
        res_long = self.client.post(
            "/account/settings",
            data={"section": "profile", "bio": "雀" * 65},
            follow_redirects=True,
        )
        self.assertEqual(res_long.status_code, 200)
        profile_html_after = self.client.get(f"/players/{self.player_id}").get_data(as_text=True)
        self.assertIn("门清立直派 周六常驻东家", profile_html_after)

    def test_title_visibility_controls_leaderboard_and_profile(self) -> None:
        with application.app.app_context():
            season_id = application.query_one("select id from seasons where status = 'active'")["id"]
            save_user_title(season_id, self.player_id, "demon_mode", None, 1)

        self._login_as(self.player_id)

        # 默认全站展示：排行榜与个人页都出现称号。
        self.assertIn("鬼神境", self.client.get("/leaderboard").get_data(as_text=True))
        self.assertIn("鬼神境", self.client.get(f"/players/{self.player_id}").get_data(as_text=True))

        # 仅个人页展示：排行榜隐藏，个人页保留。
        self.client.post(
            "/account/settings",
            data={"section": "title", "title_visibility": "profile_only"},
            follow_redirects=True,
        )
        self.assertNotIn("鬼神境", self.client.get("/leaderboard").get_data(as_text=True))
        self.assertIn("鬼神境", self.client.get(f"/players/{self.player_id}").get_data(as_text=True))

        # 暂时隐藏：排行榜与个人页都不展示。
        self.client.post(
            "/account/settings",
            data={"section": "title", "title_visibility": "hidden"},
            follow_redirects=True,
        )
        self.assertNotIn("鬼神境", self.client.get("/leaderboard").get_data(as_text=True))
        self.assertNotIn("鬼神境", self.client.get(f"/players/{self.player_id}").get_data(as_text=True))

    def test_settings_password_requires_current_password(self) -> None:
        self._login_as(self.player_id)
        # 当前密码错误时拒绝更新。
        res_bad = self.client.post(
            "/account/password",
            data={
                "verify_current": "1",
                "next": "/account/settings#account",
                "current_password": "wrong-password",
                "new_password": "new-password-456",
                "confirm_password": "new-password-456",
            },
            follow_redirects=True,
        )
        self.assertEqual(res_bad.status_code, 200)
        self.assertIn("当前密码不正确", res_bad.get_data(as_text=True))

        # 当前密码正确时成功更新并回跳设置页。
        res_ok = self.client.post(
            "/account/password",
            data={
                "verify_current": "1",
                "next": "/account/settings#account",
                "current_password": "old-password-123",
                "new_password": "new-password-456",
                "confirm_password": "new-password-456",
            },
        )
        self.assertEqual(res_ok.status_code, 302)
        self.assertEqual(res_ok.headers["Location"], "/account/settings#account")

    def test_personal_csv_export_returns_utf8_bom_csv(self) -> None:
        self._login_as(self.player_id)
        res = self.client.get("/account/export")
        self.assertEqual(res.status_code, 200)
        self.assertIn("text/csv", res.content_type)
        self.assertIn("brml-my-matches-all.csv", res.headers["Content-Disposition"])
        raw = res.get_data()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        text = raw.decode("utf-8-sig")
        self.assertIn("赛季,比赛时间,对局类型,初始座次,终局点数,顺位,赛季积分,罚分,备注", text)
        lines = [line for line in text.splitlines() if line.strip()]
        self.assertGreater(len(lines), 1)


if __name__ == "__main__":
    unittest.main()
