"""赛季总刊（Season Almanac）与个人赛季回顾（Personal Recap）测试套件。"""

from __future__ import annotations

import json
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app as application
from werkzeug.security import generate_password_hash

from brml.honours import save_season_honours
from brml.i18n import translate
from brml.i18n_report.recap import T as RECAP_I18N
from brml.recap import (
    _RECAP_CACHE,
    build_personal_recap,
    build_season_almanac,
    build_season_race,
    clear_recap_cache,
)
from brml.rules import DEFAULT_RULES
from brml.scoring import calculate_placements, calculate_rank_points
from brml.titles import save_user_title


def _insert_user(db: sqlite3.Connection, name: str, email: str, role: str = "user") -> int:
    cur = db.execute(
        """
        insert into users (display_name, email, password_hash, role, created_at, avatar)
        values (?, ?, ?, ?, '2026-01-01 00:00:00', 'cat')
        """,
        (name, email, generate_password_hash("password123", method="pbkdf2:sha256"), role),
    )
    return int(cur.lastrowid)


def _insert_season(
    db: sqlite3.Connection,
    name: str,
    status: str = "active",
    start_date: str = "2026-04-01",
    required_matches: int = 8,
) -> int:
    rules = json.loads(json.dumps(DEFAULT_RULES))
    rules["points"]["final_required_matches"] = required_matches
    cur = db.execute(
        """
        insert into seasons (name, status, start_date, rules_json, version, created_at, updated_at)
        values (?, ?, ?, ?, 1, '2026-04-01 00:00:00', '2026-04-01 00:00:00')
        """,
        (name, status, start_date, json.dumps(rules)),
    )
    return int(cur.lastrowid)


def _insert_match(
    db: sqlite3.Connection,
    season_id: int,
    played_at: str,
    referee_id: int | None,
    players_scores: list[tuple[int, int, str | None]],
    penalties: dict[int, tuple[str, int, str]] | None = None,
) -> int:
    """插入一场 4 人对局与对应成绩/罚则。"""
    penalties = penalties or {}
    cur = db.execute(
        """
        insert into matches (season_id, referee_id, played_at, table_name, memo, created_at)
        values (?, ?, ?, 'meetup', '', ?)
        """,
        (season_id, referee_id, played_at, played_at),
    )
    match_id = int(cur.lastrowid)
    scores = [score for _, score, _ in players_scores]
    pen_vals = [penalties[uid][1] if uid in penalties else 0 for uid, _, _ in players_scores]
    placements = calculate_placements(scores)
    rank_points = calculate_rank_points(scores, placements, DEFAULT_RULES, pen_vals)
    for (uid, score, seat), placement, rp, pen_val in zip(
        players_scores, placements, rank_points, pen_vals
    ):
        db.execute(
            """
            insert into match_entries (
                match_id, user_id, final_score, placement, rank_points, penalty_points, seat
            )
            values (?, ?, ?, ?, ?, ?, ?)
            """,
            (match_id, uid, score, placement, rp, pen_val, seat),
        )
        if uid in penalties:
            p_type, p_pts, p_reason = penalties[uid]
            db.execute(
                """
                insert into penalties (
                    match_id, season_id, user_id, penalty_type, points, reason, created_by, created_at
                )
                values (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (match_id, season_id, uid, p_type, p_pts, p_reason, referee_id or uid, played_at),
            )
    return match_id


class RecapI18nTests(unittest.TestCase):
    """校验赛季总刊中英文文案键名与占位符完全对称。"""

    def test_zh_and_en_keys_and_placeholders_match(self) -> None:
        zh = RECAP_I18N["zh"]
        en = RECAP_I18N["en"]
        self.assertEqual(set(zh.keys()), set(en.keys()))
        self.assertIn("nav.recap", zh)
        self.assertEqual(zh["nav.recap"], "赛季总刊")
        self.assertEqual(en["nav.recap"], "Season Almanac")

        placeholder_re = re.compile(r"\{([a-zA-Z0-9_]+)\}")
        for key in zh:
            zh_vars = set(placeholder_re.findall(zh[key]))
            en_vars = set(placeholder_re.findall(en[key]))
            self.assertEqual(
                zh_vars,
                en_vars,
                f"Placeholder mismatch for i18n key {key}: zh={zh_vars} en={en_vars}",
            )


class RecapEngineAndRouteTests(unittest.TestCase):
    """测试赛季总刊、个人回顾、缓存失效、双语切换与路由/API 契约。"""

    def setUp(self) -> None:
        clear_recap_cache()
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = Path(self.temp_dir.name) / "recap_test.db"
        self.original_database = application.app.config["DATABASE_PATH"]
        self.original_seed = application.app.config["SEED_DEMO_DATA"]
        application.app.config.update(
            DATABASE_PATH=self.database,
            SEED_DEMO_DATA=False,
            TESTING=True,
            SECRET_KEY="recap-test-secret",
        )
        with application.app.app_context():
            application.init_db()
        self.client = application.app.test_client()

    def tearDown(self) -> None:
        clear_recap_cache()
        application.app.config.update(
            DATABASE_PATH=self.original_database,
            SEED_DEMO_DATA=self.original_seed,
        )
        self.temp_dir.cleanup()

    def _seed_rich_season(self) -> dict:
        """构建一个包含 6 位玩家、5 场对局、击飞、罚则、称号、荣誉的测试赛季。"""
        with sqlite3.connect(self.database) as db:
            ref_a = _insert_user(db, "Ref Alpha", "refa@example.com", role="referee")
            ref_b = _insert_user(db, "Ref Beta", "refb@example.com", role="referee")
            p1 = _insert_user(db, "Alice", "alice@example.com")
            p2 = _insert_user(db, "Bob", "bob@example.com")
            p3 = _insert_user(db, "Carol", "carol@example.com")
            p4 = _insert_user(db, "Dave", "dave@example.com")
            p5 = _insert_user(db, "Eve", "eve@example.com")
            p6 = _insert_user(db, "Frank", "frank@example.com")

            archived_id = _insert_season(
                db, "2026 Autumn", status="archived", start_date="2026-04-01", required_matches=3
            )
            active_id = _insert_season(
                db, "2026 Winter", status="active", start_date="2026-07-01", required_matches=3
            )

            # Match 1 (Day 1): Alice wins big, Dave busts (-5000) -> bloodbath_table (spread 60000)
            _insert_match(
                db,
                archived_id,
                "2026-04-05 18:00:00",
                ref_a,
                [(p1, 55000, "east"), (p2, 28000, "south"), (p3, 22000, "west"), (p4, -5000, "north")],
            )
            # Match 2 (Day 1): Tightest table & closest finish (margin 200, spread 1000)
            _insert_match(
                db,
                archived_id,
                "2026-04-05 20:00:00",
                ref_a,
                [(p1, 25500, "south"), (p2, 25300, "west"), (p3, 24700, "north"), (p4, 24500, "east")],
            )
            # Match 3 (Day 2): Bob wins, Alice 4th with penalty (-4pt)
            _insert_match(
                db,
                archived_id,
                "2026-04-12 19:00:00",
                ref_b,
                [(p2, 42000, "east"), (p3, 28000, "south"), (p5, 20000, "west"), (p1, 10000, "north")],
                penalties={p1: ("诈和", 4, "误和扣分")},
            )
            # Match 4 (Day 3): Alice 1st, Carol 2nd, Bob 3rd, Eve 4th
            _insert_match(
                db,
                archived_id,
                "2026-04-19 19:00:00",
                ref_a,
                [(p1, 38000, "west"), (p3, 29000, "north"), (p2, 21000, "east"), (p5, 12000, "south")],
            )
            # Match 5 (Day 4): Carol 1st, Eve 2nd, Bob 3rd, Dave 4th (no seat data to test partial seats)
            _insert_match(
                db,
                archived_id,
                "2026-04-26 19:00:00",
                ref_a,
                [(p3, 40000, None), (p5, 26000, None), (p2, 20000, None), (p4, 14000, None)],
            )
            db.commit()

        with application.app.app_context():
            save_season_honours(archived_id, p1, p4, ref_a)
            save_user_title(archived_id, p1, "demon_mode", None, ref_a)
            save_user_title(archived_id, p2, "custom", "稳如泰山", ref_a)

        return {
            "archived_id": archived_id,
            "active_id": active_id,
            "ref_a": ref_a,
            "ref_b": ref_b,
            "players": {"alice": p1, "bob": p2, "carol": p3, "dave": p4, "eve": p5, "frank": p6},
        }

    def test_empty_season_and_missing_season(self) -> None:
        with sqlite3.connect(self.database) as db:
            empty_sid = _insert_season(db, "Empty Season", status="active")
            uid = _insert_user(db, "Solo", "solo@example.com")
            db.commit()

        with application.app.app_context():
            self.assertIsNone(build_season_almanac(99999))
            self.assertIsNone(build_personal_recap(99999, uid))

            almanac = build_season_almanac(empty_sid)
            self.assertIsNotNone(almanac)
            self.assertEqual(almanac["overview"]["total_matches"], 0)
            self.assertEqual(almanac["overview"]["total_players"], 0)
            self.assertEqual(almanac["podium"], [])
            self.assertEqual(almanac["players"], [])
            self.assertEqual(almanac["race"]["series"], [])
            self.assertIsNone(almanac["season"]["end_date"])
            self.assertIsNone(almanac["club_awards"]["iron_man"])
            self.assertIsNone(almanac["club_awards"]["closest_finish"])
            self.assertIsNone(build_personal_recap(empty_sid, uid))

    def test_almanac_contract_and_metrics(self) -> None:
        data = self._seed_rich_season()
        sid = data["archived_id"]
        players = data["players"]

        with application.app.app_context():
            almanac = build_season_almanac(sid, selected_player_id=players["dave"])
            self.assertIsNotNone(almanac)
            json.dumps(almanac)

            # Season metadata
            self.assertEqual(almanac["season"]["id"], sid)
            self.assertEqual(almanac["season"]["status"], "archived")
            self.assertEqual(almanac["season"]["start_date"], "2026-04-01")
            self.assertEqual(almanac["season"]["end_date"], "2026-04-26")
            self.assertEqual(almanac["season"]["required_matches"], 3)

            # Overview KPIs
            ov = almanac["overview"]
            self.assertEqual(ov["total_matches"], 5)
            self.assertEqual(ov["total_players"], 5)  # Frank played 0 matches
            self.assertEqual(ov["total_play_days"], 4)
            self.assertEqual(ov["bust_count"], 1)
            self.assertEqual(ov["penalty_count"], 1)
            self.assertGreater(ov["total_points_swung"], 0)
            self.assertGreater(ov["total_score_moved"], 0)
            # 1st place scores: 55000, 25500, 42000, 38000, 40000 -> avg 40100
            self.assertEqual(ov["avg_top_score"], 40100)

            # Honours
            self.assertEqual(almanac["honours"]["champion"]["user_id"], players["alice"])
            self.assertEqual(almanac["honours"]["yakitori"]["user_id"], players["dave"])

            # Podium & players
            self.assertEqual(len(almanac["podium"]), 4)
            self.assertEqual(len(almanac["players"]), 5)
            self.assertEqual(almanac["podium"][0]["user_id"], players["alice"])
            self.assertIsNotNone(almanac["podium"][0]["title_text"])
            self.assertIsNotNone(almanac["podium"][0]["title_desc"])

            # Race series: top 4 + Dave (rank 5) appended as color_slot 4
            race = almanac["race"]
            self.assertEqual(race["total_games"], 5)
            self.assertEqual(len(race["series"]), 5)
            fifth = race["series"][4]
            self.assertEqual(fifth["user_id"], players["dave"])
            self.assertFalse(fifth["is_top4"])
            self.assertTrue(fifth["is_selected"])
            self.assertEqual(fifth["color_slot"], 4)
            self.assertEqual(len(fifth["points"]), 6)  # seq 0..5
            self.assertEqual(fifth["points"][0]["seq"], 0)
            self.assertEqual(fifth["points"][0]["value"], 0.0)
            self.assertEqual(fifth["points"][-1]["value"], fifth["final_points"])

            # Club awards (Bob & Carol both played 5 matches; Carol leads on points)
            awards = almanac["club_awards"]
            self.assertEqual(awards["min_games"], 3)
            self.assertEqual(awards["iron_man"]["user_id"], players["carol"])
            self.assertEqual(awards["iron_man"]["matches"], 5)
            self.assertEqual(awards["iron_wall"]["fourth_rate"], 0.0)
            self.assertEqual(awards["closest_finish"]["margin"], 200)
            self.assertEqual(awards["closest_finish"]["winner_id"], players["alice"])
            self.assertEqual(awards["closest_finish"]["runner_up_id"], players["bob"])
            self.assertEqual(awards["tightest_table"]["spread"], 1000)
            self.assertEqual(len(awards["tightest_table"]["players"]), 4)
            self.assertEqual(awards["bloodbath_table"]["spread"], 60000)
            self.assertEqual(awards["bloodbath_table"]["winner_name"], "Alice")
            self.assertEqual(awards["bloodbath_table"]["loser_name"], "Dave")
            self.assertEqual(awards["top_referee"]["user_id"], data["ref_a"])
            self.assertEqual(awards["top_referee"]["matches"], 4)

            # Radar median
            self.assertTrue(almanac["radar_median"]["has_data"])

    def test_personal_recap_contract_and_edge_cases(self) -> None:
        data = self._seed_rich_season()
        sid = data["archived_id"]
        players = data["players"]

        with application.app.app_context():
            # Frank has 0 matches
            self.assertIsNone(build_personal_recap(sid, players["frank"]))

            alice = build_personal_recap(sid, players["alice"])
            self.assertIsNotNone(alice)
            json.dumps(alice)

            # Player header
            self.assertEqual(alice["player"]["rank"], 1)
            self.assertEqual(alice["player"]["total_players"], 5)
            self.assertEqual(alice["player"]["percentile"], 100)
            self.assertTrue(alice["player"]["finals_qualified"])
            self.assertIn(f"/players/{players['alice']}", alice["player"]["profile_url"])

            # Summary: 4 games (1st, 1st, 4th, 1st)
            s = alice["summary"]
            self.assertEqual(s["matches"], 4)
            self.assertEqual(s["first_count"], 3)
            self.assertEqual(s["fourth_count"], 1)
            self.assertEqual(s["first_rate"], 75.0)
            self.assertEqual(s["fourth_rate"], 25.0)
            self.assertEqual(s["max_score"], 55000)
            self.assertEqual(s["min_score"], 10000)
            self.assertEqual(s["tobi_count"], 0)

            # Curve
            self.assertEqual(len(alice["curve"]["points"]), 4)
            self.assertEqual(alice["curve"]["anchors"]["final"]["game_no"], 4)
            self.assertEqual(alice["curve"]["anchors"]["final"]["value"], s["total_points"])

            # Days (played 3 distinct days)
            self.assertEqual(alice["days"]["total_days"], 3)
            self.assertIsNotNone(alice["days"]["best_day"])
            self.assertIsNotNone(alice["days"]["worst_day"])
            self.assertNotEqual(
                alice["days"]["best_day"]["date"],
                alice["days"]["worst_day"]["date"],
            )

            # Streaks: 1st, 1st, 4th, 1st -> win=2, avoid_fourth=2, fourth=1
            self.assertEqual(alice["streaks"]["win_streak"], 2)
            self.assertEqual(alice["streaks"]["avoid_fourth_streak"], 2)
            self.assertEqual(alice["streaks"]["fourth_streak"], 1)

            # Seat fate: Alice played all 4 seats (east, south, north, west)
            self.assertTrue(alice["seat_fate"]["has_data"])
            self.assertEqual(alice["seat_fate"]["recorded_games"], 4)
            self.assertEqual(len(alice["seat_fate"]["rows"]), 4)
            self.assertIsNotNone(alice["seat_fate"]["lucky_seat"])
            self.assertIsNotNone(alice["seat_fate"]["cursed_seat"])
            self.assertEqual(alice["seat_fate"]["lucky_seat"]["seat"], "east")
            self.assertEqual(alice["seat_fate"]["cursed_seat"]["seat"], "north")

            # Volatility
            vol = alice["volatility"]
            self.assertIn(
                vol["archetype_key"],
                {"rollercoaster", "steady_pro", "iron_wall", "aggro_hunter", "survivor"},
            )
            self.assertGreaterEqual(vol["heartbeat_score"], 0)
            self.assertLessEqual(vol["heartbeat_score"], 100)
            self.assertTrue(vol["verdict"])

            # Extremes & Penalty Bill
            ext = alice["extremes"]
            self.assertEqual(ext["narrowest_win"]["margin"], 200)
            self.assertEqual(ext["narrowest_win"]["runner_up_name"], "Bob")
            self.assertEqual(ext["narrowest_escape"]["score"], 25500)
            self.assertEqual(ext["highest_game"]["score"], 55000)
            self.assertEqual(ext["lowest_game"]["score"], 10000)
            self.assertFalse(ext["lowest_game"]["busted"])
            self.assertFalse(ext["penalty_bill"]["clean_record"])
            self.assertEqual(ext["penalty_bill"]["count"], 1)
            self.assertEqual(ext["penalty_bill"]["total_points"], -4)
            self.assertEqual(ext["penalty_bill"]["items"][0]["points"], -4)

            # Relationships: Alice shared 4 matches with Bob, 4 with Carol, 2 with Dave, 2 with Eve -> min_together == 3
            rel = alice["relationships"]
            self.assertEqual(rel["min_together"], 3)
            self.assertTrue(rel["has_data"])
            self.assertIsNotNone(rel["best_partner"])
            self.assertIsNotNone(rel["lucky_charm"])
            self.assertIsNotNone(rel["nemesis"])
            self.assertIsNotNone(rel["best_rival"])

            # Radar & Session Stamina (Alice: Day 1 x2, Day 2 x1, Day 3 x1 -> 3 firsts, 1 follow-up)
            self.assertTrue(alice["radar"]["has_data"])
            st = alice["stamina"]
            self.assertIsNotNone(st)
            self.assertTrue(st["has_followup"])
            self.assertEqual(st["first_games"], 3)
            self.assertEqual(st["later_games"], 1)
            self.assertEqual(st["max_day_games"], 2)
            self.assertIn(
                st["archetype_key"],
                {"slow_burner", "fast_starter", "iron_endurance", "fatigue_fade", "steady_grinder"},
            )
            self.assertGreaterEqual(st["stamina_score"], 10)
            self.assertLessEqual(st["stamina_score"], 99)

            # Eve played 1 game per day across 3 days -> graceful single_sprint fallback
            eve = build_personal_recap(sid, players["eve"])
            self.assertFalse(eve["stamina"]["has_followup"])
            self.assertEqual(eve["stamina"]["archetype_key"], "single_sprint")
            self.assertEqual(eve["stamina"]["first_games"], 3)
            self.assertEqual(eve["stamina"]["later_games"], 0)
            self.assertIsNone(eve["stamina"]["later_avg_points"])

            # Check Dave: busted game + clean penalty record
            dave = build_personal_recap(sid, players["dave"])
            self.assertTrue(dave["extremes"]["lowest_game"]["busted"])
            self.assertEqual(dave["summary"]["tobi_count"], 1)
            self.assertTrue(dave["extremes"]["penalty_bill"]["clean_record"])
            self.assertEqual(dave["extremes"]["penalty_bill"]["total_points"], 0)

            # Check Bob: single-game-per-day vs multi-game-day stamina
            bob = build_personal_recap(sid, players["bob"])
            self.assertTrue(bob["stamina"]["has_followup"])
            self.assertEqual(bob["stamina"]["max_day_games"], 2)

    def test_single_day_player_has_no_worst_day_and_rel_fallback(self) -> None:
        with sqlite3.connect(self.database) as db:
            sid = _insert_season(db, "Mini", status="active")
            u1 = _insert_user(db, "One", "one@example.com")
            u2 = _insert_user(db, "Two", "two@example.com")
            u3 = _insert_user(db, "Three", "three@example.com")
            u4 = _insert_user(db, "Four", "four@example.com")
            # 2 matches on the SAME day -> total_days == 1, shared_games == 2 (fallback to min_together=2)
            _insert_match(
                db, sid, "2026-08-01 14:00:00", None,
                [(u1, 35000, "east"), (u2, 27000, "south"), (u3, 21000, "west"), (u4, 17000, "north")],
            )
            _insert_match(
                db, sid, "2026-08-01 16:00:00", None,
                [(u2, 32000, "east"), (u1, 28000, "south"), (u4, 22000, "west"), (u3, 18000, "north")],
            )
            db.commit()

        with application.app.app_context():
            recap = build_personal_recap(sid, u1)
            self.assertEqual(recap["days"]["total_days"], 1)
            self.assertIsNotNone(recap["days"]["best_day"])
            self.assertIsNone(recap["days"]["worst_day"])
            self.assertEqual(recap["relationships"]["min_together"], 2)
            self.assertTrue(recap["relationships"]["has_data"])

    def test_cache_hits_auto_invalidation_and_locale_switching(self) -> None:
        data = self._seed_rich_season()
        sid = data["archived_id"]
        alice_id = data["players"]["alice"]
        bob_id = data["players"]["bob"]
        carol_id = data["players"]["carol"]
        dave_id = data["players"]["dave"]
        ref_a = data["ref_a"]

        with application.app.test_request_context("/recap"):
            from flask import session

            session["locale"] = "zh"
            alm_zh = build_season_almanac(sid)
            recap_zh = build_personal_recap(sid, alice_id)
            self.assertEqual(len(_RECAP_CACHE), 1)
            cache_keys_before = list(_RECAP_CACHE.keys())

            # Switch locale to English without clearing cache -> cache hit, localized output changes immediately!
            session["locale"] = "en"
            alm_en = build_season_almanac(sid)
            recap_en = build_personal_recap(sid, alice_id)
            self.assertEqual(list(_RECAP_CACHE.keys()), cache_keys_before)
            self.assertNotEqual(alm_zh["podium"][0]["title_text"], alm_en["podium"][0]["title_text"])
            self.assertNotEqual(
                recap_zh["volatility"]["archetype_title"],
                recap_en["volatility"]["archetype_title"],
            )
            self.assertNotEqual(
                recap_zh["seat_fate"]["rows"][0]["label"],
                recap_en["seat_fate"]["rows"][0]["label"],
            )
            self.assertEqual(recap_en["seat_fate"]["rows"][0]["label"], "East")
            self.assertEqual(recap_zh["seat_fate"]["rows"][0]["label"], "东家")

        # Insert a new match -> cache signature changes and auto-invalidates!
        with sqlite3.connect(self.database) as db:
            _insert_match(
                db,
                sid,
                "2026-05-01 19:00:00",
                ref_a,
                [(alice_id, 36000, "east"), (bob_id, 26000, "south"), (carol_id, 21000, "west"), (dave_id, 17000, "north")],
            )
            db.commit()

        with application.app.app_context():
            alm_after = build_season_almanac(sid)
            self.assertEqual(alm_after["overview"]["total_matches"], 6)
            self.assertEqual(len(_RECAP_CACHE), 1)  # stale key replaced

            clear_recap_cache()
            self.assertEqual(len(_RECAP_CACHE), 0)

    def test_api_endpoint_and_season_missing_redirect(self) -> None:
        data = self._seed_rich_season()
        sid = data["archived_id"]
        dave_id = data["players"]["dave"]
        frank_id = data["players"]["frank"]

        # Valid API call for non-top-4 player highlights & appends Dave to race
        resp = self.client.get(f"/api/seasons/{sid}/recap/player/{dave_id}")
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["personal"]["player"]["user_id"], dave_id)
        self.assertEqual(len(payload["race"]["series"]), 5)
        self.assertTrue(payload["race"]["series"][4]["is_selected"])

        # Player with 0 matches in season -> 404 JSON
        resp_zero = self.client.get(f"/api/seasons/{sid}/recap/player/{frank_id}")
        self.assertEqual(resp_zero.status_code, 404)
        self.assertEqual(resp_zero.get_json(), {"ok": False, "error": "not_found"})

        # Missing season -> 404 JSON on API
        resp_missing_api = self.client.get(f"/api/seasons/99999/recap/player/{dave_id}")
        self.assertEqual(resp_missing_api.status_code, 404)
        self.assertEqual(resp_missing_api.get_json(), {"ok": False, "error": "not_found"})

        # Missing season -> 302 redirect to /seasons on HTML route
        resp_missing_page = self.client.get("/seasons/99999/recap")
        self.assertEqual(resp_missing_page.status_code, 302)
        self.assertTrue(resp_missing_page.headers["Location"].endswith("/seasons"))

    def test_recap_route_context_and_player_selection_priority(self) -> None:
        data = self._seed_rich_season()
        archived_id = data["archived_id"]
        active_id = data["active_id"]
        players = data["players"]

        captured = {}

        def fake_render(template_name, **ctx):
            captured["template"] = template_name
            captured["ctx"] = ctx
            return "RENDERED_OK"

        with patch("brml.routes.recap.render_template", side_effect=fake_render):
            # 1. Default /recap selects active season (active_id has 0 matches -> selected_player_id None)
            resp = self.client.get("/recap")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(captured["template"], "recap.html")
            self.assertEqual(captured["ctx"]["selected_season"]["id"], active_id)
            self.assertIsNone(captured["ctx"]["selected_player_id"])
            self.assertIsNone(captured["ctx"]["personal"])

            # 2. Explicit season_id without login -> defaults to #1 leaderboard player (Alice)
            resp = self.client.get(f"/recap?season_id={archived_id}")
            self.assertEqual(resp.status_code, 200)
            ctx = captured["ctx"]
            self.assertEqual(ctx["selected_season"]["id"], archived_id)
            self.assertEqual(ctx["selected_player_id"], players["alice"])
            self.assertEqual(ctx["personal"]["player"]["user_id"], players["alice"])
            for key in ("season", "almanac_race", "personal", "locale", "urls"):
                self.assertIn(key, ctx["bootstrap_json"])
            json.dumps(ctx["bootstrap_json"])

            # 3. Logged-in user (Carol) who played in season -> defaults to Carol
            with self.client.session_transaction() as sess:
                sess["user_id"] = players["carol"]
            resp = self.client.get(f"/seasons/{archived_id}/recap")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(captured["ctx"]["selected_player_id"], players["carol"])

            # 4. Explicit player_id overrides logged-in user
            resp = self.client.get(f"/seasons/{archived_id}/recap?player_id={players['dave']}")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(captured["ctx"]["selected_player_id"], players["dave"])

            # 5. Requested player_id who did NOT play in season falls back to logged-in user (Carol)
            resp = self.client.get(f"/seasons/{archived_id}/recap?player_id={players['frank']}")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(captured["ctx"]["selected_player_id"], players["carol"])

    def test_recap_full_template_render_if_present(self) -> None:
        template_path = Path(application.app.root_path) / "templates" / "recap.html"
        if not template_path.exists():
            self.skipTest("templates/recap.html not yet created by frontend agent")
        data = self._seed_rich_season()
        self.assertEqual(self.client.get("/recap").status_code, 200)
        self.assertEqual(
            self.client.get(f"/seasons/{data['archived_id']}/recap").status_code,
            200,
        )


if __name__ == "__main__":
    unittest.main()
