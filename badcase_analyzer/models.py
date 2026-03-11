"""
models.py — Core dataclasses for badcase_analyzer.
All data structures used across the pipeline are defined here.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from badcase_analyzer.config import AnalyzerConfig


class ElementType(str, Enum):
    TABLE = "table"
    FORMULA = "equation_isolated"
    TEXT = "text_block"
    TITLE = "title"


class BadcaseType(str, Enum):
    # Table
    TABLE_STRUCTURE_ERROR = "table_structure_error"
    TABLE_CONTENT_ERROR = "table_content_error"
    TABLE_MISSING = "table_missing"
    TABLE_SPURIOUS = "table_spurious"
    # Formula
    FORMULA_RECOGNITION_ERROR = "formula_recognition_error"
    FORMULA_MISSING = "formula_missing"
    FORMULA_SPURIOUS = "formula_spurious"
    # Text (secondary)
    TEXT_ERROR = "text_error"
    TEXT_MISSING = "text_missing"


class Severity(str, Enum):
    CRITICAL = "critical"
    MAJOR = "major"
    MINOR = "minor"


@dataclass
class GTElement:
    """One element extracted from layout_dets."""
    anno_id: int
    order: Optional[int]
    category_type: str          # raw from JSON, e.g. "table", "equation_isolated"
    element_type: ElementType
    content: str                # primary content: html/latex/text depending on type
    raw: dict                   # full original dict for traceability
    poly: list
    attribute: dict


@dataclass
class PredElement:
    """One extracted element from prediction markdown via md_tex_filter."""
    category_type: str          # e.g. "html_table", "equation_isolated", "text_all"
    content: str
    position: list              # char offset [start, end] in MD
    fine_category_type: Optional[str] = None


@dataclass
class MatchedPair:
    """One GT element matched (or unmatched) to a prediction element."""
    page_id: str
    gt: GTElement
    pred: Optional[PredElement]  # None → GT element missing from prediction
    norm_gt: str                  # normalized content used for scoring
    norm_pred: str
    raw_score: float              # primary metric (TEDS for tables, edit_dist for formula/text)
    edit_distance: float          # always normalized Levenshtein 0→1 (1=total failure)


@dataclass
class Badcase:
    """A MatchedPair that failed quality threshold — with classification and optional LLM annotations."""
    pair: MatchedPair
    badcase_type: BadcaseType
    severity: Severity
    score: float
    score_label: str              # e.g. "TEDS=0.42" or "EditDist=0.71"
    llm_root_cause: Optional[str] = None    # per-item LLM annotation (CRITICAL only)
    llm_suggestion: Optional[str] = None
    detected_patterns: list[str] = field(default_factory=list)  # specific error sub-patterns


@dataclass
class PageResult:
    """All analysis results for one page."""
    page_id: str
    gt_element_count: int
    pred_element_count: int
    matched_pairs: list[MatchedPair] = field(default_factory=list)
    badcases: list[Badcase] = field(default_factory=list)

    @property
    def badcase_count(self) -> int:
        return len(self.badcases)

    @property
    def worst_score(self) -> float:
        """Lowest raw_score among badcases (0 = worst)."""
        if not self.badcases:
            return 1.0
        return min(b.score for b in self.badcases)


@dataclass
class LLMCategoryAnalysis:
    """LLM-generated analysis for one badcase category."""
    category: BadcaseType
    root_causes: list[str]
    suggestions: list[str]
    data_synthesis_plan: list[str] = field(default_factory=list)  # concrete synthesis tasks
    representative_examples: list[Badcase] = field(default_factory=list)


@dataclass
class AnalysisReport:
    """Top-level container passed to the report generator."""
    total_pages: int
    total_elements: int
    total_badcases: int
    badcase_counts: dict           # BadcaseType → int
    page_results: list[PageResult]
    badcases_by_type: dict         # BadcaseType → list[Badcase]
    llm_category_analysis: dict    # BadcaseType → LLMCategoryAnalysis
    config: "AnalyzerConfig"
