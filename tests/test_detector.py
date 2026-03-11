"""Tests for BadcaseDetector."""
import pytest
from badcase_analyzer.detector import BadcaseDetector
from badcase_analyzer.models import (
    BadcaseType, ElementType, GTElement, MatchedPair, PredElement, Severity,
)


def make_pair(element_type, raw_score, edit_distance, has_pred=True) -> MatchedPair:
    gt = GTElement(
        anno_id=1, order=0,
        category_type=element_type.value,
        element_type=element_type,
        content="content",
        raw={}, poly=[], attribute={},
    )
    pred = PredElement("test", "pred_content", [0, 0]) if has_pred else None
    return MatchedPair(
        page_id="test", gt=gt, pred=pred,
        norm_gt="", norm_pred="",
        raw_score=raw_score, edit_distance=edit_distance,
    )


@pytest.fixture
def detector(default_config):
    return BadcaseDetector(default_config)


# ---- Table tests ----

def test_table_good_score_not_flagged(detector):
    pair = make_pair(ElementType.TABLE, raw_score=0.9, edit_distance=0.1)
    assert detector.detect([pair]) == []


def test_table_below_threshold_is_badcase(detector):
    # raw_score=0.6 is between critical_teds(0.5) and table_teds(0.8) → CONTENT_ERROR
    pair = make_pair(ElementType.TABLE, raw_score=0.6, edit_distance=0.4)
    cases = detector.detect([pair])
    assert len(cases) == 1
    assert cases[0].badcase_type == BadcaseType.TABLE_CONTENT_ERROR


def test_table_missing_pred_is_critical(detector):
    pair = make_pair(ElementType.TABLE, raw_score=0.0, edit_distance=1.0, has_pred=False)
    cases = detector.detect([pair])
    assert len(cases) == 1
    assert cases[0].badcase_type == BadcaseType.TABLE_MISSING
    assert cases[0].severity == Severity.CRITICAL


def test_table_critical_threshold(detector):
    pair = make_pair(ElementType.TABLE, raw_score=0.3, edit_distance=0.7)
    cases = detector.detect([pair])
    assert cases[0].severity == Severity.CRITICAL


def test_table_content_error_between_thresholds(detector):
    # TEDS between critical_teds (0.5) and table_teds (0.8)
    pair = make_pair(ElementType.TABLE, raw_score=0.65, edit_distance=0.35)
    cases = detector.detect([pair])
    assert len(cases) == 1
    assert cases[0].badcase_type == BadcaseType.TABLE_CONTENT_ERROR


# ---- Formula tests ----

def test_formula_good_score_not_flagged(detector):
    pair = make_pair(ElementType.FORMULA, raw_score=0.1, edit_distance=0.1)
    assert detector.detect([pair]) == []


def test_formula_above_threshold_is_badcase(detector):
    pair = make_pair(ElementType.FORMULA, raw_score=0.5, edit_distance=0.5)
    cases = detector.detect([pair])
    assert len(cases) == 1
    assert cases[0].badcase_type == BadcaseType.FORMULA_RECOGNITION_ERROR


def test_formula_missing_pred(detector):
    pair = make_pair(ElementType.FORMULA, raw_score=0.0, edit_distance=1.0, has_pred=False)
    cases = detector.detect([pair])
    assert cases[0].badcase_type == BadcaseType.FORMULA_MISSING
    assert cases[0].severity == Severity.CRITICAL


def test_formula_critical_severity(detector):
    pair = make_pair(ElementType.FORMULA, raw_score=0.8, edit_distance=0.8)
    cases = detector.detect([pair])
    assert cases[0].severity == Severity.CRITICAL


# ---- Text tests ----

def test_text_not_flagged_by_default(detector):
    # include_text_badcases=False by default
    pair = make_pair(ElementType.TEXT, raw_score=0.9, edit_distance=0.9)
    assert detector.detect([pair]) == []
