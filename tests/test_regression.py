"""重构期间保护核心行为的回归测试。"""

from __future__ import annotations

import html
import io
import json
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path

import app as application
from PIL import Image
from werkzeug.security import generate_password_hash

from brml.analytics import build_finals_status
from brml.config import ADMIN_PASSWORD_MIGRATION
from brml.db import get_db
from brml.rules import DEFAULT_RULES
from brml.scoring import calculate_placements, calculate_rank_points, get_uma_points


class PublicPageSmokeTests(unittest.TestCase):
    """确认全新数据库可以启动并渲染所有公开入口。"""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = Path(self.temp_dir.name) / "test.db"
        self.original_database = application.app.config["DATABASE_PATH"]
        self.original_seed_setting = application.app.config["SEED_DEMO_DATA"]
        application.app.config.update(DATABASE_PATH=self.database, SEED_DEMO_DATA=False)
        with application.app.app_context():
            application.init_db()
        application.app.config.update(TESTING=True, SECRET_KEY="test-secret")
        self.client = application.app.test_client()

    def tearDown(self) -> None:
        application.app.config.update(
            DATABASE_PATH=self.original_database,
            SEED_DEMO_DATA=self.original_seed_setting,
        )
        self.temp_dir.cleanup()

    def test_public_pages_render_from_empty_database(self) -> None:
        for path in ("/", "/about", "/matches", "/seasons", "/leaderboard", "/honours", "/login", "/register"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)

    def test_protected_page_redirects_to_login(self) -> None:
        response = self.client.get("/finance")
        self.assertEqual(response.status_code, 302)
        location = response.headers["Location"]
        # 调研报告 A-3：登录跳转必须带回跳地址，登录后回到原页面。
        self.assertTrue(location.startswith("/login"))
        self.assertIn("next=/finance", location)

    def test_guest_can_view_meetups_and_is_redirected_to_login_on_signup(self) -> None:
        application.app.config["SEED_DEMO_DATA"] = True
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

        self.client.post(
            "/login",
            data={"email": "admin@example.com", "password": "test-admin-password"},
        )
        self.assertEqual(
            self.client.post(
                "/admin/meetups/new",
                data={
                    "meetup_at": "2026-12-01T19:00",
                    "signup_deadline": "2026-11-30T19:00",
                    "venue": "Guest test venue",
                },
            ).status_code,
            302,
        )
        with sqlite3.connect(self.database) as db:
            meetup_id = db.execute("select id from meetups order by id desc limit 1").fetchone()[0]

        anonymous = application.app.test_client()
        self.assertEqual(anonymous.get("/meetups").status_code, 200)
        self.assertIn('href="/meetups"', anonymous.get("/").get_data(as_text=True))
        self.assertEqual(anonymous.get(f"/meetups/{meetup_id}").status_code, 200)

        signup = anonymous.post(f"/meetups/{meetup_id}/signup")
        self.assertEqual(signup.status_code, 302)
        self.assertTrue(signup.headers["Location"].startswith("/login"))
        self.assertIn("next=", signup.headers["Location"])

    def test_finance_page_shows_summary_and_exports_ledger(self) -> None:
        application.app.config["SEED_DEMO_DATA"] = True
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
        self.client.post(
            "/login",
            data={"email": "admin@example.com", "password": "test-admin-password"},
        )
        self.assertEqual(
            self.client.post(
                "/admin/finance/create",
                data={
                    "kind": "income",
                    "category": "membership",
                    "description": "Export summary test",
                    "amount": "12.50",
                    "occurred_at": "2026-09-02",
                },
            ).status_code,
            302,
        )

        page = self.client.get("/finance")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Export summary test", page.get_data(as_text=True))

        export = self.client.get("/finance/export")
        self.assertEqual(export.status_code, 200)
        self.assertIn("attachment", export.headers.get("Content-Disposition", ""))
        self.assertIn("text/csv", export.headers.get("Content-Type", ""))
        self.assertIn("Export summary test", export.get_data(as_text=True))

    def test_avatar_picker_updates_profile_and_leaderboard_renders_avatar(self) -> None:
        application.app.config["SEED_DEMO_DATA"] = True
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
            admin_id = db.execute("select id from users where email = 'admin@example.com'").fetchone()[0]
            db.commit()
        self.client.post(
            "/login",
            data={"email": "admin@example.com", "password": "test-admin-password"},
        )

        avatar_page = self.client.get("/account/avatar")
        self.assertEqual(avatar_page.status_code, 200)
        self.assertIn("avatar-crop", avatar_page.get_data(as_text=True))

        self.assertEqual(self.client.post("/account/avatar", data={"avatar": "cat"}).status_code, 302)
        with sqlite3.connect(self.database) as db:
            self.assertEqual(db.execute("select avatar from users where id = ?", (admin_id,)).fetchone()[0], "cat")

        profile = self.client.get(f"/players/{admin_id}")
        self.assertEqual(profile.status_code, 200)
        self.assertIn("🐱", profile.get_data(as_text=True))

        board = self.client.get("/leaderboard")
        self.assertEqual(board.status_code, 200)
        body = board.get_data(as_text=True)
        self.assertIn("rank-player", body)
        self.assertIn("rank-avatar", body)

    def test_uploaded_avatar_is_compressed_and_served(self) -> None:
        application.app.config["SEED_DEMO_DATA"] = True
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
            admin_id = db.execute("select id from users where email = 'admin@example.com'").fetchone()[0]
            db.commit()
        self.client.post(
            "/login",
            data={"email": "admin@example.com", "password": "test-admin-password"},
        )

        image = Image.new("RGB", (1200, 1200), (200, 40, 40))
        buffer = io.BytesIO()
        image.save(buffer, "PNG")
        buffer.seek(0)
        response = self.client.post(
            "/account/avatar/upload",
            data={"avatar_file": (buffer, "avatar.png")},
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 302)

        filename = f"{admin_id}.jpg"
        with sqlite3.connect(self.database) as db:
            avatar, avatar_upload = db.execute(
                "select avatar, avatar_upload from users where id = ?", (admin_id,)
            ).fetchone()
            self.assertEqual(avatar, "upload")
            self.assertEqual(avatar_upload, filename)

        with self.client.get(f"/avatars/{filename}") as served:
            self.assertEqual(served.status_code, 200)
            self.assertLess(len(served.data), 1024 * 1024)
            self.assertIn("image/jpeg", served.headers.get("Content-Type", ""))

    def test_matches_page_filters_by_season(self) -> None:
        application.app.config["SEED_DEMO_DATA"] = True
        with application.app.app_context():
            application.init_db(force=True)
        with sqlite3.connect(self.database) as db:
            season_id = db.execute("select id from seasons order by id desc limit 1").fetchone()[0]
            expected = db.execute(
                "select count(*) from matches where season_id = ?", (season_id,)
            ).fetchone()[0]

        body = self.client.get(f"/matches?season_id={season_id}").get_data(as_text=True)
        self.assertIn("selected", body)
        self.assertEqual(body.count('class="match-row"'), expected)

        with sqlite3.connect(self.database) as db:
            active_row = db.execute(
                "select id from seasons where status = 'active' order by id desc limit 1"
            ).fetchone()
        if active_row:
            active_id = active_row[0]
            with sqlite3.connect(self.database) as db:
                expected_default = db.execute(
                    "select count(*) from matches where season_id = ?", (active_id,)
                ).fetchone()[0]
            default_body = self.client.get("/matches").get_data(as_text=True)
            self.assertEqual(default_body.count('class="match-row"'), min(expected_default, 20))

    def test_match_detail_back_link_targets_matches_list(self) -> None:
        """「返回最近对局」必须回到列表本身，而不是浏览器的上一页。"""
        application.app.config["SEED_DEMO_DATA"] = True
        with application.app.app_context():
            application.init_db(force=True)

        list_body = self.client.get("/matches").get_data(as_text=True)
        row_link = re.search(r'class="match-row" href="([^"]+)"', list_body)
        self.assertIsNotNone(row_link)
        self.assertIn("back=", row_link.group(1), "列表行需要把当前列表地址传给详情页")

        detail_body = self.client.get(row_link.group(1)).get_data(as_text=True)
        self.assertIn("data-back-exact", detail_body)
        back_href = re.search(r'class="match-back"[^>]*href="([^"]+)"', detail_body).group(1)
        self.assertEqual(back_href, "/matches")

        # 带赛季筛选时，返回目标要保留筛选条件。
        with sqlite3.connect(self.database) as db:
            season_id = db.execute("select season_id from matches order by id limit 1").fetchone()[0]
        filtered_list = self.client.get(f"/matches?season_id={season_id}").get_data(as_text=True)
        filtered_row = re.search(r'class="match-row" href="([^"]+)"', filtered_list).group(1)
        filtered_detail = self.client.get(filtered_row).get_data(as_text=True)
        filtered_back = html.unescape(
            re.search(r'class="match-back"[^>]*href="([^"]+)"', filtered_detail).group(1)
        )
        self.assertEqual(filtered_back, f"/matches?season_id={season_id}")

        # 没有合法来源（直接访问、外部地址、其它站内路径）时回退到该对局所属赛季的列表。
        match_id = re.search(r"/matches/(\d+)", row_link.group(1)).group(1)
        for bad_back in ("//evil.example/matches", "https://evil.example/matches", "/about", "/leaderboard"):
            with self.subTest(back=bad_back):
                response = self.client.get(f"/matches/{match_id}?back={bad_back}")
                self.assertEqual(response.status_code, 200)
                body = response.get_data(as_text=True)
                back = html.unescape(
                    re.search(r'class="match-back"[^>]*href="([^"]+)"', body).group(1)
                )
                self.assertTrue(back.startswith("/matches"), back)
                self.assertNotIn("evil", back)

    def test_language_switch_is_stored_in_session(self) -> None:
        response = self.client.get("/language/en")
        self.assertEqual(response.status_code, 302)
        with self.client.session_transaction() as session:
            self.assertEqual(session["locale"], "en")

    def test_demo_seed_populates_users_seasons_and_matches(self) -> None:
        application.app.config["SEED_DEMO_DATA"] = True
        with application.app.app_context():
            application.init_db(force=True)
        with sqlite3.connect(self.database) as db:
            self.assertGreater(db.execute("select count(*) from users").fetchone()[0], 1)
            self.assertGreater(db.execute("select count(*) from seasons").fetchone()[0], 0)
            self.assertGreater(db.execute("select count(*) from matches").fetchone()[0], 0)
            season_id = db.execute("select id from seasons order by id desc limit 1").fetchone()[0]
            archived_season_id = db.execute("select id from seasons where status = 'archived' order by id limit 1").fetchone()[0]
            match_id = db.execute("select id from matches order by id desc limit 1").fetchone()[0]
            player_id = db.execute("select id from users where role = 'user' order by id limit 1").fetchone()[0]
            db.execute(
                "update users set password_hash = ? where email = 'admin@example.com'",
                (generate_password_hash("test-admin-password", method="pbkdf2:sha256"),),
            )
            db.execute(
                "insert or replace into app_migrations (name, applied_at) values (?, 'test')",
                (ADMIN_PASSWORD_MIGRATION,),
            )
            db.commit()
        self.assertEqual(self.client.get("/leaderboard").status_code, 200)
        for path in (
            f"/seasons/{season_id}",
            f"/matches/{match_id}",
            f"/players/{player_id}",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)

        login = self.client.post(
            "/login",
            data={"email": "admin@example.com", "password": "test-admin-password"},
        )
        self.assertEqual(login.status_code, 302)
        for path in (
            "/admin/announcements",
            "/admin/users",
            "/admin/users?tab=finance",
            "/admin/users?tab=invites",
            "/seasons/new",
            f"/seasons/{season_id}/edit",
            "/matches/new",
            f"/matches/{match_id}/edit",
            f"/export/season/{season_id}.csv",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)
        for path in ("/admin/invites", "/admin/finance"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 302)

        meetup_create = self.client.post(
            "/admin/meetups/new",
            data={
                "meetup_at": "2026-12-01T19:00",
                "signup_deadline": "2026-11-30T19:00",
                "venue": "Delete-flow test venue",
            },
        )
        self.assertEqual(meetup_create.status_code, 302)
        with sqlite3.connect(self.database) as db:
            meetup_id = db.execute("select id from meetups where venue = 'Delete-flow test venue'").fetchone()[0]
        self.assertEqual(
            self.client.post(
                f"/meetups/{meetup_id}/signup", data={"arrival": "before_start"}
            ).status_code,
            302,
        )
        self.assertEqual(self.client.post(f"/admin/meetups/{meetup_id}/delete").status_code, 302)
        self.assertEqual(self.client.post(f"/matches/{match_id}/delete").status_code, 302)
        self.assertEqual(
            self.client.post(
                f"/seasons/{archived_season_id}/delete",
                data={"password": "test-admin-password"},
            ).status_code,
            302,
        )
        with sqlite3.connect(self.database) as db:
            self.assertEqual(db.execute("select count(*) from meetups where id = ?", (meetup_id,)).fetchone()[0], 0)
            self.assertEqual(db.execute("select count(*) from matches where id = ?", (match_id,)).fetchone()[0], 0)
            self.assertEqual(db.execute("select count(*) from seasons where id = ?", (archived_season_id,)).fetchone()[0], 0)
            self.assertEqual(db.execute("pragma foreign_key_check").fetchall(), [])

    def test_deleted_user_can_be_reactivated(self) -> None:
        application.app.config["SEED_DEMO_DATA"] = True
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
            user_id = db.execute("select id from users where role = 'user' order by id limit 1").fetchone()[0]
            db.commit()

        self.client.post(
            "/login",
            data={"email": "admin@example.com", "password": "test-admin-password"},
        )

        self.assertEqual(self.client.post(f"/admin/users/{user_id}/delete").status_code, 302)
        with sqlite3.connect(self.database) as db:
            self.assertEqual(db.execute("select is_deleted from users where id = ?", (user_id,)).fetchone()[0], 1)

        self.assertEqual(self.client.post(f"/admin/users/{user_id}/reactivate").status_code, 302)
        with sqlite3.connect(self.database) as db:
            row = db.execute("select is_deleted, deleted_at from users where id = ?", (user_id,)).fetchone()
            self.assertEqual(row[0], 0)
            self.assertIsNone(row[1])

    def test_route_endpoint_names_are_preserved(self) -> None:
        expected = {
            "index", "about", "meetups", "meetup_detail", "meetup_new", "meetup_edit",
            "meetup_signup", "meetup_archive", "meetup_delete", "meetup_attendee_add",
            "meetup_attendee_remove", "matches", "announcements", "announcement_edit",
            "announcement_delete", "favicon", "set_language", "register", "login", "logout",
            "account_password_update", "dashboard", "invites", "admin_users", "admin_user_update",
            "admin_user_delete", "admin_user_reactivate", "admin_user_reset_password", "seasons", "season_new", "season_detail",
            "season_edit", "season_delete", "match_new", "match_detail", "match_edit", "match_delete",
            "leaderboard", "player_profile", "export_season",
        }
        actual = {rule.endpoint for rule in application.app.url_map.iter_rules()}
        self.assertTrue(expected.issubset(actual))

    def test_player_profile_shows_all_placement_rates_without_style_match_entry(self) -> None:
        application.app.config["SEED_DEMO_DATA"] = True
        with application.app.app_context():
            application.init_db(force=True)
        with sqlite3.connect(self.database) as db:
            user_id = db.execute(
                "select user_id from match_entries order by user_id limit 1"
            ).fetchone()[0]
            placements = db.execute(
                "select placement from match_entries me join matches m on m.id = me.match_id "
                "where me.user_id = ? and m.season_id = ("
                "select id from seasons where status = 'active' order by id desc limit 1)",
                (user_id,),
            ).fetchall()

        total = len(placements)
        second_rate = round(sum(row[0] == 2 for row in placements) / total * 100, 1)
        third_rate = round(sum(row[0] == 3 for row in placements) / total * 100, 1)
        html = self.client.get(f"/players/{user_id}").get_data(as_text=True)

        # 调研报告 P1-11：指标卡改成「标签在上、值 24px、细竖线分隔」的结构，
        # 移动端默认只露 3 个核心数字，其余收在「赛季数据」details 里。
        self.assertIn('class="player-metrics"', html)
        self.assertIn("一位率 / 四位率", html)
        self.assertIn("二位率 / 三位率", html)
        self.assertIn(f"{second_rate}%", html)
        self.assertIn(f"{third_rate}%", html)
        self.assertIn("返回排行榜", html)
        self.assertIn("赛季数据", html)
        self.assertNotIn("牌风匹配", html)
        # 雷达下方的重复 3×2 数值表已删除（P1-11），保留 details 容器与雷达说明
        self.assertIn('class="player-more"', html)
        self.assertNotIn('class="radar-details"', html)

    def test_existing_database_is_not_overwritten_without_force(self) -> None:
        with application.app.app_context():
            with self.assertRaises(FileExistsError):
                application.init_db()
            user_count = get_db().execute("select count(*) from users").fetchone()[0]
        self.assertEqual(user_count, 1)

    def test_foreign_keys_are_enabled_for_request_connections(self) -> None:
        with application.app.app_context():
            enabled = get_db().execute("pragma foreign_keys").fetchone()[0]
        self.assertEqual(enabled, 1)

    def test_long_penalty_policy_uses_full_width_layout_without_field_label(self) -> None:
        application.app.config["SEED_DEMO_DATA"] = True
        with application.app.app_context():
            application.init_db(force=True)
        long_policy = "超长罚则" + ("continuous-policy-text" * 40)
        rules = json.loads(json.dumps(DEFAULT_RULES))
        rules["penalties"]["penalty_policy"] = long_policy
        with sqlite3.connect(self.database) as db:
            season_id = db.execute("select id from seasons where status = 'active'").fetchone()[0]
            db.execute(
                "update seasons set rules_json = ? where id = ?",
                (json.dumps(rules, ensure_ascii=False), season_id),
            )
            db.commit()

        for path in ("/seasons", f"/seasons/{season_id}"):
            with self.subTest(path=path):
                response = self.client.get(path)
                html = response.get_data(as_text=True)
                self.assertEqual(response.status_code, 200)
                self.assertIn('class="rules-penalties"', html)
                self.assertIn(long_policy, html)
                self.assertNotIn("罚则内容 / Penalty Policy", html)

    def test_experimental_routes_disabled_by_default_and_opt_in(self) -> None:
        self.assertEqual(self.client.get("/style-match").status_code, 404)
        exp_app = application.create_app(enable_experiments=True)
        exp_app.config.update(TESTING=True, DATABASE_PATH=self.database)
        with exp_app.test_client() as client:
            # 未登录访问实验路由时应跳转登录页，而非 404。
            response = client.get("/style-match")
            self.assertEqual(response.status_code, 302)
            self.assertIn("/login", response.headers["Location"])

    def test_admin_can_edit_finance_transaction(self) -> None:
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
        self.client.post(
            "/login",
            data={"email": "admin@example.com", "password": "test-admin-password"},
        )
        create = self.client.post(
            "/admin/finance/create",
            data={
                "kind": "expense",
                "category": "venue",
                "description": "Initial venue fee",
                "amount": "120.50",
                "occurred_at": "2026-09-01",
            },
        )
        self.assertEqual(create.status_code, 302)
        with sqlite3.connect(self.database) as db:
            tx_id = db.execute("select id from transactions order by id desc limit 1").fetchone()[0]

        edit = self.client.post(
            f"/admin/finance/{tx_id}/edit",
            data={
                "kind": "expense",
                "category": "equipment",
                "description": "Updated mat set",
                "amount": "180.00",
                "occurred_at": "2026-09-02",
            },
        )
        self.assertEqual(edit.status_code, 302)
        with sqlite3.connect(self.database) as db:
            row = db.execute(
                "select category, description, amount, occurred_at from transactions where id = ?",
                (tx_id,),
            ).fetchone()
        self.assertEqual(row, ("equipment", "Updated mat set", 180.0, "2026-09-02"))


class ScoringRegressionTests(unittest.TestCase):
    """锁定顺位、UMA 和罚分的既有计算方式。"""

    def test_tied_scores_share_placement(self) -> None:
        scores = [35000, 30000, 30000, 5000]
        self.assertEqual(calculate_placements(scores), [1.0, 2.5, 2.5, 4.0])

    def test_standard_uma_and_penalty(self) -> None:
        rules = {
            "points": {
                "default_starting_points": 25000,
                "return_points": 30000,
                "use_a_rules": False,
                "uma_1st": 15,
                "uma_2nd": 5,
                "uma_3rd": -5,
                "uma_4th": -15,
            }
        }
        scores = [40000, 30000, 20000, 10000]
        placements = calculate_placements(scores)
        points = calculate_rank_points(scores, placements, rules, [2, 0, 0, 0])
        self.assertEqual(points, [23.0, 5.0, -15.0, -35.0])

    def test_a_rules_select_uma_by_positive_player_count(self) -> None:
        point_rules = {
            "use_a_rules": True,
            "a_uma_2_positive_1st": 12,
            "a_uma_2_positive_2nd": 4,
            "a_uma_2_positive_3rd": -4,
            "a_uma_2_positive_4th": -12,
        }
        self.assertEqual(
            get_uma_points([42000, 30000, 18000, 10000], 30000, point_rules),
            {1: 12, 2: 4, 3: -4, 4: -12},
        )


class AnalyticsRegressionTests(unittest.TestCase):
    """锁定决赛资格判定等排行榜衍生逻辑。"""

    def test_top_four_player_qualifies_for_championship(self) -> None:
        season = {"rules_json": json.dumps(DEFAULT_RULES)}
        rows = [
            {"user_id": index, "display_name": f"Player {index}", "matches": 8, "total_points": 100 - index}
            for index in range(1, 9)
        ]
        user = {"id": 2, "display_name": "Player 2"}
        with application.app.test_request_context("/", headers={"Accept-Language": "zh"}):
            status = build_finals_status(season, rows, user)
        self.assertTrue(status["matches_met"])
        self.assertEqual(status["championship_gap"], 0)
        self.assertIsNone(status["yakitori_gap"])


if __name__ == "__main__":
    unittest.main()
