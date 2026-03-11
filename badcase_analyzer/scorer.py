"""
scorer.py — Score matched GT/prediction pairs.
Tables use TEDS; formulas and text use normalized Levenshtein distance.
"""
from __future__ import annotations

import Levenshtein

from badcase_analyzer.config import AnalyzerConfig
from badcase_analyzer.models import ElementType, MatchedPair
from badcase_analyzer.vendor.data_preprocess import (
    clean_string, normalized_formula, normalized_html_table, textblock2unicode,
)
from badcase_analyzer.vendor.table_metric import TEDS


class Scorer:
    """
    Score each MatchedPair in-place (populates raw_score and edit_distance).
    """

    def __init__(self, config: AnalyzerConfig) -> None:
        self._config = config
        self._teds = TEDS(structure_only=False, n_jobs=1)

    def score_pair(self, pair: MatchedPair) -> MatchedPair:
        """Dispatch to the correct scoring method and return the pair."""
        if pair.pred is None:
            pair.raw_score = 0.0
            pair.edit_distance = 1.0
            return pair

        et = pair.gt.element_type
        if et == ElementType.TABLE:
            teds, edit = self._score_table(pair)
            pair.raw_score = teds
            pair.edit_distance = edit
        elif et == ElementType.FORMULA:
            edit = self._score_formula(pair)
            pair.raw_score = edit          # for formulas raw_score = edit_dist (lower=better)
            pair.edit_distance = edit
        else:  # TEXT / TITLE
            edit = self._score_text(pair)
            pair.raw_score = edit
            pair.edit_distance = edit

        return pair

    # ------------------------------------------------------------------
    # Private scoring methods
    # ------------------------------------------------------------------

    def _score_table(self, pair: MatchedPair) -> tuple[float, float]:
        """Return (TEDS, edit_distance). TEDS is higher=better."""
        gt_html = normalized_html_table(pair.gt.content) if pair.gt.content else ""
        pred_html = normalized_html_table(pair.pred.content) if pair.pred and pair.pred.content else ""

        # Safety check: TEDS requires <table> in both strings
        if "<table" not in gt_html.lower() or "<table" not in pred_html.lower():
            teds = 0.0
        else:
            try:
                teds = self._teds.evaluate(pred_html, gt_html)
                teds = max(0.0, min(1.0, float(teds)))
            except Exception:
                teds = 0.0

        # Also compute plain edit distance for secondary use
        norm_gt = pair.norm_gt or gt_html
        norm_pred = pair.norm_pred or pred_html
        edit = self._levenshtein_normalized(norm_gt, norm_pred)
        return teds, edit

    def _score_formula(self, pair: MatchedPair) -> float:
        """Return normalized edit distance (0=perfect, 1=total failure)."""
        norm_gt = normalized_formula(pair.gt.content) if pair.gt.content else ""
        norm_pred = normalized_formula(pair.pred.content) if pair.pred and pair.pred.content else ""
        return self._levenshtein_normalized(norm_gt, norm_pred)

    def _score_text(self, pair: MatchedPair) -> float:
        norm_gt = clean_string(textblock2unicode(pair.gt.content)) if pair.gt.content else ""
        norm_pred = clean_string(textblock2unicode(pair.pred.content)) if pair.pred and pair.pred.content else ""
        return self._levenshtein_normalized(norm_gt, norm_pred)

    @staticmethod
    def _levenshtein_normalized(a: str, b: str) -> float:
        if not a and not b:
            return 0.0
        if not a or not b:
            return 1.0
        return Levenshtein.distance(a, b) / max(len(a), len(b))
