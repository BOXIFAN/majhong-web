"""立直麻将顺位与赛季积分计算。"""

from __future__ import annotations

def calculate_placements(scores: list[int]) -> list[float]:
    """按平均名次处理同点，例如并列第一返回 1.5、1.5、3、4。"""
    placements = []
    sorted_scores = sorted(scores, reverse=True)
    for score in scores:
        indexes = [idx + 1 for idx, item in enumerate(sorted_scores) if item == score]
        placements.append(sum(indexes) / len(indexes))
    return placements


def calculate_score_breakdown(scores: list[int], point_rules: dict | None) -> tuple[int, list[tuple[float, float, float]]]:
    """返回 ``(返还点, [(顺位, 素点分, 均分后 UMA), ...])``；供计分与详情拆解共用。"""
    rules = point_rules or {}
    return_points = int(rules.get("return_points", rules.get("default_starting_points", 30000)))
    placements = calculate_placements(scores)
    uma = get_uma_points(scores, return_points, rules) if rules else {}
    sorted_scores = sorted(scores, reverse=True)
    breakdown: list[tuple[float, float, float]] = []
    for score, placement in zip(scores, placements):
        tied_places = [idx + 1 for idx, item in enumerate(sorted_scores) if item == score]
        avg_uma = (
            sum(uma.get(place, 0) for place in tied_places) / len(tied_places)
            if uma and tied_places
            else 0.0
        )
        base = (score - return_points) / 1000
        breakdown.append((placement, base, avg_uma))
    return return_points, breakdown


def calculate_rank_points(scores: list[int], placements: list[float], rules: dict, penalties: list[int]) -> list[float]:
    """计算 ``(终局点-返还点)/1000 + UMA - 罚分``，同点均分对应 UMA。"""
    _, breakdown = calculate_score_breakdown(scores, rules["points"])
    return [
        round(base + avg_uma - penalty, 1)
        for (_, base, avg_uma), penalty in zip(breakdown, penalties)
    ]


def get_uma_points(scores: list[int], return_points: int, point_rules: dict) -> dict[int, int]:
    """返回各顺位 UMA；A 规则按达到返还点的人数选择一组配置。"""
    if point_rules.get("use_a_rules"):
        positive_count = max(1, min(3, sum(1 for score in scores if score >= return_points)))
        return {
            place: int(point_rules[f"a_uma_{positive_count}_positive_{place}st"])
            if place == 1
            else int(point_rules[f"a_uma_{positive_count}_positive_{place}nd"])
            if place == 2
            else int(point_rules[f"a_uma_{positive_count}_positive_{place}rd"])
            if place == 3
            else int(point_rules[f"a_uma_{positive_count}_positive_{place}th"])
            for place in range(1, 5)
        }
    return {
        1: int(point_rules["uma_1st"]),
        2: int(point_rules["uma_2nd"]),
        3: int(point_rules["uma_3rd"]),
        4: int(point_rules["uma_4th"]),
    }


