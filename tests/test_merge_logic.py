"""
Tests the dual-team merge logic (_merge_hitting_lines / _merge_pitching_lines)
directly against realistic Dom-Longo-shaped data: two teams, two different
weekly/season lines, checking that the combined AVG/ERA/WHIP are calculated
from SUMMED counts rather than either team's number being silently used.
"""

import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from reports.weekly_aggregator import _merge_hitting_lines, _merge_pitching_lines


def test_merge_hitting_avg_is_recalculated_not_copied():
    trenton = {
        "this_week": {"G": 3, "AB": 10, "H": 4, "2B": 1, "3B": 0, "HR": 1, "RBI": 3, "BB": 2, "SO": 1, "AVG": 0.400},
        "season": {"G": 12, "AB": 40, "H": 16, "2B": 4, "3B": 1, "HR": 2, "RBI": 10, "BB": 6, "SO": 8, "AVG": 0.400},
    }
    west_virginia = {
        "this_week": {"G": 2, "AB": 6, "H": 1, "2B": 0, "3B": 0, "HR": 0, "RBI": 0, "BB": 1, "SO": 3, "AVG": 0.167},
        "season": {"G": 8, "AB": 25, "H": 5, "2B": 1, "3B": 0, "HR": 0, "RBI": 2, "BB": 4, "SO": 9, "AVG": 0.200},
    }

    merged = _merge_hitting_lines(trenton, west_virginia)

    # Season: 16+5 H / 40+25 AB = 21/65 = .323 -- must NOT be .400 (Trenton's own number)
    # and must NOT be a naive average of .400 and .200 (=.300, which is also wrong).
    assert merged["season"]["AB"] == 65, f"FAIL: expected combined AB=65, got {merged['season']['AB']}"
    assert merged["season"]["H"] == 21, f"FAIL: expected combined H=21, got {merged['season']['H']}"
    expected_avg = round(21 / 65, 3)
    assert merged["season"]["AVG"] == expected_avg, \
        f"FAIL: expected combined season AVG {expected_avg}, got {merged['season']['AVG']}"
    assert merged["season"]["AVG"] != 0.400, "FAIL: season AVG incorrectly used only Trenton's number"
    assert merged["season"]["AVG"] != 0.300, "FAIL: season AVG incorrectly used a naive average of the two AVGs"

    # This week: 4+1 H / 10+6 AB = 5/16 = .313
    assert merged["this_week"]["AB"] == 16
    assert merged["this_week"]["H"] == 5
    assert merged["this_week"]["AVG"] == round(5 / 16, 3)

    print(f"PASS: merged season AVG correctly calculated as {merged['season']['AVG']} "
          f"(21 H / 65 AB) -- not Trenton's .400 or a naive .300 average")


def test_merge_pitching_era_uses_combined_innings():
    team_a = {
        "this_week": {"W": 1, "L": 0, "IP": "6.0", "H": 4, "R": 2, "ER": 2, "HR": 1, "BB": 1, "SO": 6, "ERA": 3.00, "WHIP": 0.83},
        "season": {"W": 3, "L": 1, "IP": "40.0", "H": 30, "R": 15, "ER": 12, "HR": 4, "BB": 10, "SO": 45, "ERA": 2.70, "WHIP": 1.00},
    }
    team_b = {
        "this_week": {"W": 0, "L": 1, "IP": "4.1", "H": 6, "R": 5, "ER": 5, "HR": 2, "BB": 3, "SO": 3, "ERA": 10.38, "WHIP": 2.08},
        "season": {"W": 1, "L": 2, "IP": "20.0", "H": 22, "R": 14, "ER": 13, "HR": 3, "BB": 8, "SO": 18, "ERA": 5.85, "WHIP": 1.50},
    }

    merged = _merge_pitching_lines(team_a, team_b)

    # Season combined: ER = 12+13 = 25, innings = 40 + 20 = 60 -> ERA = 25*9/60 = 3.75
    assert merged["season"]["IP"] == "60.0", f"FAIL: expected combined IP '60.0', got {merged['season']['IP']}"
    expected_era = round((25 * 9) / 60.0, 2)
    assert merged["season"]["ERA"] == expected_era, \
        f"FAIL: expected combined ERA {expected_era}, got {merged['season']['ERA']}"
    assert merged["season"]["ERA"] not in (2.70, 5.85), "FAIL: combined ERA incorrectly matches one team's own ERA"

    print(f"PASS: merged season ERA correctly calculated as {merged['season']['ERA']} "
          f"from combined ER/innings -- not either team's own {team_a['season']['ERA']} or {team_b['season']['ERA']}")


if __name__ == "__main__":
    test_merge_hitting_avg_is_recalculated_not_copied()
    test_merge_pitching_era_uses_combined_innings()
    print("\nAll dual-team merge tests passed.")
