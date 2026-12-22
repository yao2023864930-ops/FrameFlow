"""Synthetic comparisons. No model API, photo files or hardware required."""
import json
from types import SimpleNamespace

import pytest

from frameflow.ai.learning import BASE, MIN_GROUPS, fit, personalize
from frameflow.ai.qwen import VERSION, parse_result, valid_scores
from frameflow.ui.dialogs.learning_page import percentages


A = [91, 83, 95, 65, 45, 88, 76]
B = [87, 83, 68, 90, 95, 81, 86]
DIFF = [b-a for a, b in zip(A, B)]


def trained(n=32, reverse=False):
    delta = [-d for d in DIFF] if reverse else DIFF
    return fit([("project", [(delta, 2)])] * n, n * 2)


def photos():
    return [SimpleNamespace(id=i, rating=0, pick=dict(
        grade="好", version=VERSION, rank=rank, mixed=False, review=False,
        batch="batch", members=[1, 2], scores=scores.copy(), reason="合成测试"
    )) for i, rank, scores in ((1, 1, A), (2, 0, B))]


def test_less_than_eight_groups_stays_neutral_and_confidence_grows():
    assert trained(MIN_GROUPS-1).weights(100) == BASE
    assert BASE[4] < trained(MIN_GROUPS).weights(65)[4] < trained().weights(65)[4]
    assert trained().weights(0) == BASE
    assert trained().weights(65)[4] < trained().weights(100)[4]
    assert sum(trained().weights(65)) == pytest.approx(1)
    assert sum(percentages(trained().weights(65))) == 100
    assert trained().weights(100)[2] < BASE[2] < trained(reverse=True).weights(100)[2]


def test_long_burst_has_no_extra_vote_and_conflicting_signals_cancel():
    examples = [("short", [(DIFF, 1)]), ("long", [([-v for v in DIFF], 2)] * 40)] * 6
    short = [("short", [(DIFF, 1)]), ("long", [([-v for v in DIFF], 2)])] * 6
    result = fit(examples, 80)
    assert result.groups == 12 and result.projects == 2
    assert result.weights(65) == pytest.approx(fit(short, 24).weights(65))
    assert result.weights(65) == pytest.approx(BASE)
    assert not personalize(photos(), result, 65)


def test_personalized_overlay_is_reversible_and_does_not_touch_stars_or_verdicts():
    rows = photos()
    rows[0].rating = 5
    original = [p.pick.copy() for p in rows]
    for _ in range(2):
        assert personalize(rows, trained(), 65) == 1
        assert [p.pick["rank"] for p in rows] == [0, 1]
        assert [p.pick["original_rank"] for p in rows] == [1, 0]
        assert [p.pick["grade"] for p in rows] == ["好", "好"]
        assert [p.rating for p in rows] == [5, 0]
    assert personalize(rows, trained(reverse=True), 65) == 0
    assert [p.pick for p in rows] == original
    personalize(rows, trained(), 65)
    assert personalize(rows, trained(), 0) == 0
    assert [p.pick for p in rows] == original


@pytest.mark.parametrize("override", [
    dict(grade="差"), dict(mixed=True), dict(review=True), dict(version="qwen-pick-v1"),
    dict(scores=None), dict(scores=[1, *B[1:]]), dict(scores=[85, 10, *B[2:]]),
    dict(members=[1, 2, 3]), dict(batch="other")
])
def test_safety_guards_never_promote_a_risky_or_incomplete_comparison(override):
    rows = photos()
    rows[1].pick.update(override)
    assert not personalize(rows, trained(), 100)
    assert [p.pick["rank"] for p in rows] == [1, 0]


@pytest.mark.parametrize("scores", [[], None, [45]*6, [True]*7, ["90"]*7, [101]*7, [-1]*7,
                                    [None]*7, {"untrusted": 1}, "malformed"])
def test_bad_scores_do_not_destroy_a_valid_ordinary_result(scores):
    text = json.dumps(dict(mixed=False, photos=[dict(id=1, grade="好", reason="合成", rank=1, scores=scores)]))
    result = parse_result(text, 1, True).photos[0]
    assert result.grade == "好" and result.scores is None and not result.rank
    assert valid_scores([66, 77, 88, None, None, 99, 33])
