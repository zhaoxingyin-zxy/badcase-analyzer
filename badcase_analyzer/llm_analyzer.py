"""
llm_analyzer.py — Call Claude API to analyze badcase root causes and generate optimization suggestions.

Two-tier strategy:
  Tier 1: One call per badcase category → root causes + suggestions (JSON)
  Tier 2: One batched call per batch_size CRITICAL items → per-item annotation
"""
from __future__ import annotations

import json
import os
import re
from typing import Optional

import anthropic
from dotenv import load_dotenv

from collections import Counter

from badcase_analyzer.config import AnalyzerConfig
from badcase_analyzer.models import Badcase, BadcaseType, LLMCategoryAnalysis, Severity
from badcase_analyzer.pattern_detector import PATTERN_LABELS

load_dotenv()

_CATEGORY_LABELS = {
    BadcaseType.TABLE_STRUCTURE_ERROR: "Table Structure Error (incorrect row/column layout, missing spans)",
    BadcaseType.TABLE_CONTENT_ERROR: "Table Content Error (structure OK, cell text wrong)",
    BadcaseType.TABLE_MISSING: "Table Missing (model did not output a table present in GT)",
    BadcaseType.TABLE_SPURIOUS: "Table Spurious (model output a table not in GT)",
    BadcaseType.FORMULA_RECOGNITION_ERROR: "Formula Recognition Error (LaTeX output differs from GT)",
    BadcaseType.FORMULA_MISSING: "Formula Missing (model did not output a formula present in GT)",
    BadcaseType.FORMULA_SPURIOUS: "Formula Spurious (model output a formula not in GT)",
    BadcaseType.TEXT_ERROR: "Text Recognition Error",
    BadcaseType.TEXT_MISSING: "Text Missing",
}

_SYSTEM_CATEGORY = """\
You are an expert document parsing quality analyst. You will be given a set of \
ground-truth (GT) and model-predicted (PRED) document element examples where the \
model performed poorly. Your task is to:
1. Identify the 3-5 most common root causes of the errors.
2. Provide 3-5 concrete optimization suggestions for the model developer.
3. Provide 3-5 concrete data synthesis tasks to fix these errors — each task must \
   specify: what to generate, how many samples (rough estimate), and key visual/structural \
   characteristics to include (e.g. "Generate 200 financial tables with 2–4 merged header \
   cells and multi-line cell text in Chinese").

Respond ONLY with valid JSON matching this exact schema (no extra keys, no markdown):
{
  "root_causes": ["cause 1", "cause 2"],
  "suggestions": ["suggestion 1", "suggestion 2"],
  "data_synthesis_plan": ["task 1 with quantity and style", "task 2 with quantity and style"]
}"""

_SYSTEM_INDIVIDUAL = """\
You are a document parsing error analyst. For each GT/PRED pair below, write ONE \
concise sentence (max 25 words) describing what specifically went wrong.

Respond ONLY with valid JSON matching this exact schema:
{"annotations": ["item 0 annotation", "item 1 annotation"]}"""


def _strip_json_fences(text: str) -> str:
    """Remove markdown code fences that Claude sometimes wraps JSON in."""
    text = text.strip()
    text = re.sub(r'^```(?:json)?\n?', '', text)
    text = re.sub(r'\n?```$', '', text)
    return text.strip()


def _format_table_example(bc: Badcase, idx: int) -> str:
    gt_html = (bc.pair.gt.content or "")[:500]
    pred_html = (bc.pair.pred.content if bc.pair.pred else "(missing)")[:500]
    return (
        f"--- Example {idx + 1} ({bc.score_label}, severity={bc.severity.value}) ---\n"
        f"GT HTML:\n{gt_html}\n\n"
        f"PRED HTML:\n{pred_html}\n"
    )


def _format_formula_example(bc: Badcase, idx: int) -> str:
    gt_latex = (bc.pair.gt.content or "")[:300]
    pred_latex = (bc.pair.pred.content if bc.pair.pred else "(missing)")[:300]
    return (
        f"--- Example {idx + 1} ({bc.score_label}, severity={bc.severity.value}) ---\n"
        f"GT LaTeX: {gt_latex}\n"
        f"PRED LaTeX: {pred_latex}\n"
    )


def _format_example(bc: Badcase, idx: int) -> str:
    if bc.badcase_type in (
        BadcaseType.TABLE_STRUCTURE_ERROR,
        BadcaseType.TABLE_CONTENT_ERROR,
        BadcaseType.TABLE_MISSING,
        BadcaseType.TABLE_SPURIOUS,
    ):
        return _format_table_example(bc, idx)
    return _format_formula_example(bc, idx)


class LLMAnalyzer:
    """
    Uses Claude to generate root cause analysis and optimization suggestions for badcases.
    """

    def __init__(self, config: AnalyzerConfig) -> None:
        self._config = config
        api_key = os.environ.get(config.llm.api_key_env, "")
        self._client = anthropic.Anthropic(api_key=api_key)

    def analyze(
        self,
        badcases_by_type: dict[BadcaseType, list[Badcase]],
    ) -> dict[BadcaseType, LLMCategoryAnalysis]:
        """
        Tier 1: one call per category to get root causes + suggestions.
        Returns dict of LLMCategoryAnalysis keyed by BadcaseType.
        """
        results: dict[BadcaseType, LLMCategoryAnalysis] = {}
        n = self._config.llm.max_examples_per_category

        for category, cases in badcases_by_type.items():
            if not cases:
                continue
            sample = cases[:n]
            analysis = self._analyze_category(category, sample)
            if analysis:
                results[category] = analysis

        return results

    def annotate_critical_badcases(self, badcases: list[Badcase]) -> None:
        """
        Tier 2: annotate CRITICAL badcases with per-item root cause note.
        Mutates badcases in-place (sets llm_root_cause).
        """
        critical = [b for b in badcases if b.severity == Severity.CRITICAL and b.pair.pred is not None]
        batch_size = self._config.llm.batch_size

        for i in range(0, len(critical), batch_size):
            batch = critical[i: i + batch_size]
            self._annotate_batch(batch)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _analyze_category(
        self,
        category: BadcaseType,
        examples: list[Badcase],
    ) -> Optional[LLMCategoryAnalysis]:
        label = _CATEGORY_LABELS.get(category, category.value)
        examples_text = "\n\n".join(_format_example(bc, idx) for idx, bc in enumerate(examples))

        # Aggregate detected patterns across all cases in this category
        all_cases_in_category = examples  # already the sampled subset
        pattern_counter: Counter = Counter()
        for bc in all_cases_in_category:
            for p in bc.detected_patterns:
                pattern_counter[p] += 1
        pattern_summary = ""
        if pattern_counter:
            lines = [
                f"  - {PATTERN_LABELS.get(p, p)}: {cnt} occurrence(s)"
                for p, cnt in pattern_counter.most_common()
            ]
            pattern_summary = "Detected error sub-patterns (from static analysis):\n" + "\n".join(lines) + "\n\n"

        user_msg = (
            f"Category: {label}\n\n"
            f"{pattern_summary}"
            f"Examples (showing GT vs PRED with score):\n\n"
            f"{examples_text}\n\n"
            "Using the pattern frequency data above as primary evidence, identify root causes, "
            "provide optimization suggestions, and write targeted data synthesis tasks."
        )

        try:
            response = self._client.messages.create(
                model=self._config.llm.model,
                max_tokens=self._config.llm.max_tokens,
                system=_SYSTEM_CATEGORY,
                messages=[{"role": "user", "content": user_msg}],
            )
            raw = response.content[0].text if response.content else "{}"
            raw = _strip_json_fences(raw)
            data = json.loads(raw)
            root_causes = data.get("root_causes", [])
            suggestions = data.get("suggestions", [])
            synthesis_plan = data.get("data_synthesis_plan", [])
        except json.JSONDecodeError:
            # Fallback: split on newlines
            lines = [l.strip("- •") for l in raw.splitlines() if l.strip()]
            third = max(1, len(lines) // 3)
            root_causes = lines[:third] or ["Unable to parse LLM response"]
            suggestions = lines[third:third * 2] or []
            synthesis_plan = lines[third * 2:] or []
        except Exception as e:
            root_causes = [f"LLM call failed: {e}"]
            suggestions = []
            synthesis_plan = []

        return LLMCategoryAnalysis(
            category=category,
            root_causes=root_causes,
            suggestions=suggestions,
            data_synthesis_plan=synthesis_plan,
            representative_examples=examples,
        )

    def _annotate_batch(self, batch: list[Badcase]) -> None:
        items_text = "\n\n".join(
            f"[{i}] GT: {(bc.pair.gt.content or '')[:200]}\n"
            f"    PRED: {(bc.pair.pred.content if bc.pair.pred else 'missing')[:200]}\n"
            f"    Score: {bc.score_label}"
            for i, bc in enumerate(batch)
        )
        user_msg = items_text

        try:
            response = self._client.messages.create(
                model=self._config.llm.model,
                max_tokens=self._config.llm.max_tokens,
                system=_SYSTEM_INDIVIDUAL,
                messages=[{"role": "user", "content": user_msg}],
            )
            raw = response.content[0].text if response.content else "{}"
            raw = _strip_json_fences(raw)
            data = json.loads(raw)
            annotations: list[str] = data.get("annotations", [])
        except Exception:
            annotations = []

        for i, bc in enumerate(batch):
            if i < len(annotations):
                bc.llm_root_cause = annotations[i]
