"""
detector.py — Classify scored MatchedPairs as badcases with type and severity.
"""
from __future__ import annotations

from typing import Optional

from badcase_analyzer.config import AnalyzerConfig
from badcase_analyzer.models import (
    Badcase, BadcaseType, ElementType, MatchedPair, Severity,
)
from badcase_analyzer.pattern_detector import detect_patterns


class BadcaseDetector:
    """
    Examine each scored MatchedPair and decide whether it is a badcase.
    Returns only pairs that ARE badcases.
    """

    def __init__(self, config: AnalyzerConfig) -> None:
        self._t = config.thresholds
        self._s = config.severity
        self._include_text = config.report.include_text_badcases

    def detect(self, pairs: list[MatchedPair]) -> list[Badcase]:
        badcases: list[Badcase] = []
        for pair in pairs:
            bc = self._classify(pair)
            if bc is not None:
                badcases.append(bc)
        return badcases

    # ------------------------------------------------------------------

    def _classify(self, pair: MatchedPair) -> Optional[Badcase]:
        et = pair.gt.element_type
        if et == ElementType.TABLE:
            return self._classify_table(pair)
        if et == ElementType.FORMULA:
            return self._classify_formula(pair)
        if et in (ElementType.TEXT, ElementType.TITLE) and self._include_text:
            return self._classify_text(pair)
        return None

    def _classify_table(self, pair: MatchedPair) -> Optional[Badcase]:
        if pair.pred is None:
            bc = Badcase(
                pair=pair,
                badcase_type=BadcaseType.TABLE_MISSING,
                severity=Severity.CRITICAL,
                score=0.0,
                score_label="TEDS=0.00 (missing)",
            )
            bc.detected_patterns = detect_patterns(pair, BadcaseType.TABLE_MISSING)
            return bc

        teds = pair.raw_score
        if teds >= self._t.table_teds:
            return None  # Good enough

        score_label = f"TEDS={teds:.2f}"
        severity = self._table_severity(teds)

        # Distinguish structure vs content error:
        # TEDS == 0 almost always means structure is completely wrong
        if teds <= 0.01:
            btype = BadcaseType.TABLE_STRUCTURE_ERROR
        elif teds < self._s.critical_teds:
            btype = BadcaseType.TABLE_STRUCTURE_ERROR
        else:
            # TEDS between critical_teds and table_teds — likely content issue
            btype = BadcaseType.TABLE_CONTENT_ERROR

        bc = Badcase(pair=pair, badcase_type=btype, severity=severity,
                     score=teds, score_label=score_label)
        bc.detected_patterns = detect_patterns(pair, btype)
        return bc

    def _classify_formula(self, pair: MatchedPair) -> Optional[Badcase]:
        if pair.pred is None:
            bc = Badcase(
                pair=pair,
                badcase_type=BadcaseType.FORMULA_MISSING,
                severity=Severity.CRITICAL,
                score=0.0,
                score_label="EditDist=1.00 (missing)",
            )
            bc.detected_patterns = detect_patterns(pair, BadcaseType.FORMULA_MISSING)
            return bc

        edit = pair.edit_distance
        if edit <= self._t.formula_edit_dist:
            return None  # Good enough

        score_label = f"EditDist={edit:.2f}"
        severity = self._formula_severity(edit)
        bc = Badcase(pair=pair, badcase_type=BadcaseType.FORMULA_RECOGNITION_ERROR,
                     severity=severity, score=edit, score_label=score_label)
        bc.detected_patterns = detect_patterns(pair, BadcaseType.FORMULA_RECOGNITION_ERROR)
        return bc

    def _classify_text(self, pair: MatchedPair) -> Optional[Badcase]:
        if pair.pred is None:
            return Badcase(
                pair=pair,
                badcase_type=BadcaseType.TEXT_MISSING,
                severity=Severity.CRITICAL,
                score=0.0,
                score_label="EditDist=1.00 (missing)",
            )

        edit = pair.edit_distance
        if edit <= self._t.text_edit_dist:
            return None

        score_label = f"EditDist={edit:.2f}"
        severity = Severity.CRITICAL if edit > self._s.critical_edit_dist else (
            Severity.MAJOR if edit > (self._t.text_edit_dist + self._s.critical_edit_dist) / 2 else Severity.MINOR
        )
        return Badcase(pair=pair, badcase_type=BadcaseType.TEXT_ERROR,
                       severity=severity, score=edit, score_label=score_label)

    # ------------------------------------------------------------------
    # Severity helpers
    # ------------------------------------------------------------------

    def _table_severity(self, teds: float) -> Severity:
        if teds < self._s.critical_teds:
            return Severity.CRITICAL
        midpoint = (self._s.critical_teds + self._t.table_teds) / 2
        if teds < midpoint:
            return Severity.MAJOR
        return Severity.MINOR

    def _formula_severity(self, edit: float) -> Severity:
        if edit > self._s.critical_edit_dist:
            return Severity.CRITICAL
        midpoint = (self._t.formula_edit_dist + self._s.critical_edit_dist) / 2
        if edit > midpoint:
            return Severity.MAJOR
        return Severity.MINOR
