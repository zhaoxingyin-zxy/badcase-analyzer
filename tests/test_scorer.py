"""Tests for Scorer."""
import pytest
from badcase_analyzer.models import ElementType, GTElement, MatchedPair, PredElement
from badcase_analyzer.scorer import Scorer


def make_gt(content: str, element_type: ElementType) -> GTElement:
    return GTElement(
        anno_id=1, order=0,
        category_type=element_type.value,
        element_type=element_type,
        content=content,
        raw={},
        poly=[],
        attribute={},
    )


def make_pred(content: str) -> PredElement:
    return PredElement(category_type="test", content=content, position=[0, 0])


def make_pair(gt_content, pred_content, element_type) -> MatchedPair:
    gt = make_gt(gt_content, element_type)
    pred = make_pred(pred_content) if pred_content is not None else None
    return MatchedPair(
        page_id="test",
        gt=gt,
        pred=pred,
        norm_gt="",
        norm_pred="",
        raw_score=0.0,
        edit_distance=0.0,
    )


@pytest.fixture
def scorer(default_config):
    return Scorer(default_config)


def test_missing_pred_gives_zero_teds(scorer):
    pair = make_pair("<table><tr><td>A</td></tr></table>", None, ElementType.TABLE)
    result = scorer.score_pair(pair)
    assert result.raw_score == 0.0
    assert result.edit_distance == 1.0


def test_perfect_formula_match(scorer):
    pair = make_pair(r"\sum x", r"\sum x", ElementType.FORMULA)
    result = scorer.score_pair(pair)
    assert result.edit_distance == pytest.approx(0.0, abs=0.1)


def test_completely_different_formula(scorer):
    pair = make_pair("abc", "xyz", ElementType.FORMULA)
    result = scorer.score_pair(pair)
    assert result.edit_distance > 0.5


def test_perfect_text_match(scorer):
    pair = make_pair("hello world", "hello world", ElementType.TEXT)
    result = scorer.score_pair(pair)
    assert result.edit_distance == pytest.approx(0.0, abs=0.01)


def test_levenshtein_normalized():
    assert Scorer._levenshtein_normalized("", "") == 0.0
    assert Scorer._levenshtein_normalized("abc", "") == 1.0
    assert Scorer._levenshtein_normalized("", "abc") == 1.0
    assert Scorer._levenshtein_normalized("abc", "abc") == 0.0


def test_table_no_html_tag_returns_zero(scorer):
    pair = make_pair("some content", "other content", ElementType.TABLE)
    result = scorer.score_pair(pair)
    assert result.raw_score == 0.0
