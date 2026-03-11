"""
pattern_detector.py — Detect specific error sub-patterns within table / formula badcases.

Each function inspects the GT content and prediction content and returns a list of
pattern keys. Pattern keys are short identifiers (no spaces) used for aggregation
and synthesis guidance.
"""
from __future__ import annotations

import re
from typing import Optional

from badcase_analyzer.models import BadcaseType, ElementType, MatchedPair

# ---------------------------------------------------------------------------
# Human-readable labels for each pattern key
# ---------------------------------------------------------------------------
PATTERN_LABELS: dict[str, str] = {
    # Table — structural characteristics of GT
    "merged_cells":           "Merged cells (colspan / rowspan)",
    "formula_in_table":       "Math / formula inside table cell",
    "complex_header":         "Complex multi-column or multi-row header (>3 <th>)",
    "nested_table":           "Nested <table> inside a cell",
    "large_table":            "Large table (> 8 rows)",
    "wide_table":             "Wide table (> 6 columns)",
    "borderless_table":       "Borderless table (no border attribute in GT HTML)",
    "number_heavy_table":     "Number-heavy table (>50 % cells are numeric)",
    "chinese_content":        "Table with Chinese / CJK text content",
    # Table — prediction failure mode
    "pred_lost_structure":    "Prediction lost table structure entirely (no <table> or |)",
    "pred_markdown_table":    "Prediction used Markdown pipe table instead of HTML",
    "pred_missing_rows":      "Prediction has fewer rows than GT",
    "pred_extra_rows":        "Prediction has more rows than GT",
    # Formula — structural characteristics of GT
    "fraction":               "Fraction (\\frac{}{})",
    "integral":               "Integral (\\int / \\oint / \\iint)",
    "summation":              "Summation / product (\\sum / \\prod)",
    "matrix":                 "Matrix / array environment",
    "greek_letters":          "Greek letters (\\alpha, \\beta, …)",
    "subscript_superscript":  "Subscript or superscript (^ / _)",
    "square_root":            "Square root (\\sqrt)",
    "math_function":          "Named math function (\\lim, \\sin, \\log, …)",
    "multi_line_formula":     "Multi-line formula (align / cases / split)",
    "chemical_formula":       "Chemical formula (elements like C, H, O with bonds)",
    # Formula — prediction failure mode
    "pred_plain_text":        "Prediction is plain text — LaTeX not recognized",
    "pred_missing_fraction":  "Prediction missing fraction notation",
    "pred_missing_subscript": "Prediction missing subscript / superscript",
    "pred_wrong_env":         "Prediction uses wrong LaTeX environment",
    "pred_truncated":         "Prediction appears truncated (< 50 % length of GT)",
}

# ---------------------------------------------------------------------------
# TABLE pattern detection
# ---------------------------------------------------------------------------
_RE_MERGED      = re.compile(r'colspan=["\']?[2-9]|rowspan=["\']?[2-9]', re.I)
_RE_MATH_IN_TD  = re.compile(r'\\\w+|\$[^$]+\$|\\frac|\\sum|\\int')
_RE_NESTED_TBL  = re.compile(r'<table', re.I)
_RE_BORDER      = re.compile(r'border', re.I)
_RE_NUM_CELL    = re.compile(r'^[\d\s.,+\-×÷%()]+$')
_RE_CJK         = re.compile(r'[\u4e00-\u9fff\u3400-\u4dbf]')
_RE_TR          = re.compile(r'<tr[\s>]', re.I)
_RE_TH          = re.compile(r'<th[\s>]', re.I)
_RE_TD          = re.compile(r'<td[\s>]', re.I)
_RE_PIPE_ROW    = re.compile(r'^\s*\|', re.M)


def _count_rows(html: str) -> int:
    return len(_RE_TR.findall(html))


def _count_cols(html: str) -> int:
    """Estimate columns from first <tr>."""
    m = re.search(r'<tr[^>]*>(.*?)</tr>', html, re.I | re.S)
    if not m:
        return 0
    return len(re.findall(r'<t[dh][\s>]', m.group(1), re.I))


def _numeric_cell_ratio(html: str) -> float:
    cells = re.findall(r'<td[^>]*>(.*?)</td>', html, re.I | re.S)
    if not cells:
        return 0.0
    stripped = [re.sub(r'<[^>]+>', '', c).strip() for c in cells]
    numeric = sum(1 for c in stripped if c and _RE_NUM_CELL.match(c))
    return numeric / len(stripped)


def detect_table_patterns(pair: MatchedPair) -> list[str]:
    patterns: list[str] = []
    gt = pair.gt.content or ""
    pred = pair.pred.content if pair.pred else ""

    # --- GT structural patterns ---
    if _RE_MERGED.search(gt):
        patterns.append("merged_cells")

    if _RE_MATH_IN_TD.search(gt):
        patterns.append("formula_in_table")

    th_count = len(_RE_TH.findall(gt))
    if th_count > 3:
        patterns.append("complex_header")

    # nested table: more than one <table opening tag
    if len(_RE_NESTED_TBL.findall(gt)) > 1:
        patterns.append("nested_table")

    rows = _count_rows(gt)
    if rows > 8:
        patterns.append("large_table")

    cols = _count_cols(gt)
    if cols > 6:
        patterns.append("wide_table")

    if gt and not _RE_BORDER.search(gt):
        patterns.append("borderless_table")

    if _numeric_cell_ratio(gt) > 0.5:
        patterns.append("number_heavy_table")

    if _RE_CJK.search(gt):
        patterns.append("chinese_content")

    # --- Prediction failure patterns ---
    if pred:
        has_table_tag = "<table" in pred.lower()
        has_pipe = bool(_RE_PIPE_ROW.search(pred))
        if not has_table_tag and not has_pipe:
            patterns.append("pred_lost_structure")
        elif has_pipe and not has_table_tag:
            patterns.append("pred_markdown_table")

        if has_table_tag or has_pipe:
            pred_rows = _count_rows(pred) if has_table_tag else len(_RE_PIPE_ROW.findall(pred))
            if rows > 0 and pred_rows < rows * 0.8:
                patterns.append("pred_missing_rows")
            elif rows > 0 and pred_rows > rows * 1.3:
                patterns.append("pred_extra_rows")

    return patterns


# ---------------------------------------------------------------------------
# FORMULA pattern detection
# ---------------------------------------------------------------------------
_RE_FRAC        = re.compile(r'\\frac\b')
_RE_INTEGRAL    = re.compile(r'\\i?oint|\\iint|\\iiint|\\int\b')
_RE_SUM_PROD    = re.compile(r'\\sum\b|\\prod\b')
_RE_MATRIX      = re.compile(r'\\begin\{(?:p?b?[Bb]?matrix|array|cases|align)')
_RE_GREEK       = re.compile(r'\\(?:alpha|beta|gamma|delta|epsilon|zeta|eta|theta|iota|kappa'
                              r'|lambda|mu|nu|xi|pi|rho|sigma|tau|upsilon|phi|chi|psi|omega'
                              r'|Alpha|Beta|Gamma|Delta|Theta|Lambda|Pi|Sigma|Phi|Psi|Omega)\b')
_RE_SUB_SUP     = re.compile(r'[_^]')
_RE_SQRT        = re.compile(r'\\sqrt\b')
_RE_MATHFN      = re.compile(r'\\(?:lim|max|min|sup|inf|log|ln|exp|sin|cos|tan|cot|sec|csc|arcsin|arccos|arctan)\b')
_RE_MULTILINE   = re.compile(r'\\begin\{(?:align|split|gather|multline)')
_RE_CHEM        = re.compile(r'\b(?:C|H|O|N|S|P|Na|K|Ca|Fe|Mg|Cl|Br|I)[\d_]')
_RE_LATEX_CMD   = re.compile(r'\\[a-zA-Z]+|\^|_|\{|\}')


def detect_formula_patterns(pair: MatchedPair) -> list[str]:
    patterns: list[str] = []
    gt = pair.gt.content or ""
    pred = pair.pred.content if pair.pred else ""

    # --- GT structural patterns ---
    if _RE_FRAC.search(gt):
        patterns.append("fraction")
    if _RE_INTEGRAL.search(gt):
        patterns.append("integral")
    if _RE_SUM_PROD.search(gt):
        patterns.append("summation")
    if _RE_MATRIX.search(gt):
        patterns.append("matrix")
    if _RE_GREEK.search(gt):
        patterns.append("greek_letters")
    if _RE_SUB_SUP.search(gt):
        patterns.append("subscript_superscript")
    if _RE_SQRT.search(gt):
        patterns.append("square_root")
    if _RE_MATHFN.search(gt):
        patterns.append("math_function")
    if _RE_MULTILINE.search(gt):
        patterns.append("multi_line_formula")
    if _RE_CHEM.search(gt):
        patterns.append("chemical_formula")

    # --- Prediction failure patterns ---
    if pred:
        if not _RE_LATEX_CMD.search(pred):
            patterns.append("pred_plain_text")
        else:
            if _RE_FRAC.search(gt) and not _RE_FRAC.search(pred):
                patterns.append("pred_missing_fraction")
            if _RE_SUB_SUP.search(gt) and not _RE_SUB_SUP.search(pred):
                patterns.append("pred_missing_subscript")
            if _RE_MATRIX.search(gt) and not re.search(r'\\begin\{', pred):
                patterns.append("pred_wrong_env")
        if gt and len(pred) < len(gt) * 0.5:
            patterns.append("pred_truncated")

    return patterns


# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------
def detect_patterns(pair: MatchedPair, badcase_type: BadcaseType) -> list[str]:
    """Return pattern list for a matched pair based on its element type."""
    if badcase_type in (
        BadcaseType.TABLE_STRUCTURE_ERROR,
        BadcaseType.TABLE_CONTENT_ERROR,
        BadcaseType.TABLE_MISSING,
        BadcaseType.TABLE_SPURIOUS,
    ):
        return detect_table_patterns(pair)
    if badcase_type in (
        BadcaseType.FORMULA_RECOGNITION_ERROR,
        BadcaseType.FORMULA_MISSING,
        BadcaseType.FORMULA_SPURIOUS,
    ):
        return detect_formula_patterns(pair)
    return []
