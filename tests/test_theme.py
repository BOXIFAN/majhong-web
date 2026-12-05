"""主题开关（第二套主题 02 赛场印刷）的行为测试。

覆盖：默认主题不受影响、`?theme=` 一次性预览、`/theme/<name>` 写 cookie 并安全跳回、
未知主题回退、切换链接出现在侧栏与移动抽屉、PWA 壳不加载主题样式。
"""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

import app as application
from brml import finance as finance_module

PRESS_SHEETS = (
    "press/00-press-tokens.css",
    "press/10-press-shell.css",
    "press/20-press-home.css",
    "press/30-press-leaderboard.css",
    "press/40-press-matches.css",
    "press/50-press-account.css",
    "press/60-press-community.css",
    "press/70-press-admin.css",
)


class ThemeSwitchTests(unittest.TestCase):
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

    def test_default_theme_loads_no_theme_stylesheets(self) -> None:
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn('data-theme="default"', html)
        self.assertIn('name="theme-color" content="#f4f6f2"', html)
        for sheet in PRESS_SHEETS:
            self.assertNotIn(sheet, html)
        self.assertNotIn('class="theme-switch"', html)

    def test_query_parameter_previews_press_without_touching_cookie(self) -> None:
        response = self.client.get("/?theme=press")
        html = response.get_data(as_text=True)
        self.assertIn('data-theme="press"', html)
        self.assertIn('name="theme-color" content="#f2ecdf"', html)
        for sheet in PRESS_SHEETS:
            self.assertIn(sheet, html)
        self.assertNotIn("brml_theme", response.headers.get("Set-Cookie", ""))

    def test_query_parameter_can_force_default_over_a_press_cookie(self) -> None:
        self.client.set_cookie("brml_theme", "press")
        html = self.client.get("/?theme=default").get_data(as_text=True)
        self.assertIn('data-theme="default"', html)
        self.assertNotIn("press/10-press-shell.css", html)

    def test_switch_route_writes_cookie_and_returns_to_current_page(self) -> None:
        response = self.client.get("/theme/press?next=%2Fleaderboard%3Fseason%3D3")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/leaderboard?season=3")
        cookie = response.headers["Set-Cookie"]
        self.assertIn("brml_theme=press", cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Lax", cookie)
        html = self.client.get("/leaderboard").get_data(as_text=True)
        self.assertIn('data-theme="press"', html)
        self.assertIn("press/30-press-leaderboard.css", html)

    def test_switch_back_to_default_clears_press(self) -> None:
        self.client.get("/theme/press")
        response = self.client.get("/theme/default?next=%2F")
        self.assertIn("brml_theme=default", response.headers["Set-Cookie"])
        self.assertIn('data-theme="default"', self.client.get("/").get_data(as_text=True))

    def test_unknown_theme_falls_back_to_default(self) -> None:
        for path in ("/?theme=neon", "/"):
            with self.subTest(path=path):
                self.client.set_cookie("brml_theme", "neon")
                html = self.client.get(path).get_data(as_text=True)
                self.assertIn('data-theme="default"', html)
                self.assertNotIn("press/00-press-tokens.css", html)
        response = self.client.get("/theme/neon?next=%2F")
        self.assertIn("brml_theme=default", response.headers["Set-Cookie"])

    def test_switch_link_drops_one_off_theme_parameter_from_next(self) -> None:
        with self.client.session_transaction() as sess:
            sess["user_id"] = 1
        html = self.client.get("/players/1?theme=press&season=all").get_data(as_text=True)
        self.assertIn('data-theme="press"', html)
        self.assertIn('href="/theme/default?next=%2Fplayers%2F1%3Fseason%3Dall"', html)

    def test_switch_route_refuses_external_redirect_targets(self) -> None:
        for target in ("https://example.com/evil", "//example.com/evil", "/\\example.com"):
            with self.subTest(target=target):
                response = self.client.get("/theme/press", query_string={"next": target})
                self.assertEqual(response.headers["Location"], "/")

    def test_switch_control_is_in_personal_pages_not_global_nav(self) -> None:
        home_html = self.client.get("/").get_data(as_text=True)
        self.assertNotIn('class="theme-switch"', home_html)

        with self.client.session_transaction() as sess:
            sess["user_id"] = 1
        profile_html = self.client.get("/players/1").get_data(as_text=True)
        settings_html = self.client.get("/account/settings").get_data(as_text=True)
        self.assertIn("player-theme-switch", profile_html)
        self.assertIn("settings-theme-grid", settings_html)
        self.assertIn("切换主题", settings_html)

    def test_theme_switch_is_localized(self) -> None:
        with self.client.session_transaction() as sess:
            sess["user_id"] = 1
        self.client.get("/language/en")
        html = self.client.get("/account/settings").get_data(as_text=True)
        self.assertIn("Switch theme", html)
        self.assertIn(">Press<", html)

    def test_pwa_shell_does_not_load_theme_stylesheets(self) -> None:
        html = self.client.get("/app").get_data(as_text=True)
        for sheet in PRESS_SHEETS:
            self.assertNotIn(sheet, html)
        self.assertNotIn('class="theme-switch"', html)

    def test_finance_pie_colours_follow_the_theme(self) -> None:
        """扇形图颜色由模板内联输出，必须在服务端按主题取色（press 不能出现薄荷绿）。"""
        with sqlite3.connect(self.database) as db:
            db.execute(
                "insert into transactions"
                " (kind, category, description, amount, user_id, recorded_by, occurred_at, recorded_at)"
                " values ('income', 'membership', 'test', 20.0, 1, 1, '2026-12-01', '2026-12-01 00:00:00')"
            )
            db.commit()
        with application.app.app_context():
            press = finance_module.breakdown("income", theme="press")
            default = finance_module.breakdown("income")
        self.assertEqual(press["categories"][0]["color"], "#16130f")
        self.assertIn("#16130f", press["gradient"])
        self.assertNotIn("#0f766e", press["gradient"])
        # 默认主题的配色不能被改动。
        self.assertEqual(default["categories"][0]["color"], "#0f766e")
        self.assertIn("#0f766e", default["gradient"])

    def test_brand_logo_follows_the_theme(self) -> None:
        """品牌标志 SVG 按主题切换：薄荷主题用圆角松石绿，press 主题用直角墨黑朱红。"""
        default_html = self.client.get("/").get_data(as_text=True)
        press_html = self.client.get("/?theme=press").get_data(as_text=True)
        self.assertIn("/static/brml-logo-mint.svg", default_html)
        self.assertNotIn("/static/brml-logo.svg", default_html)
        self.assertIn("/static/brml-logo.svg", press_html)
        self.assertNotIn("/static/brml-logo-mint.svg", press_html)
