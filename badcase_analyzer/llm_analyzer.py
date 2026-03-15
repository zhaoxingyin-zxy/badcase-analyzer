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
You are a senior engineer specializing in OCR and document-parsing model quality.
The model being evaluated converts scanned/digital document pages into structured \
Markdown or HTML. Errors are measured by TEDS (Tree Edit Distance Similarity, 0–1) \
for tables and normalized Levenshtein distance for formulas/text.

You will receive:
  • The error category name and severity breakdown.
  • Static pattern frequencies detected automatically (e.g. merged_cells, \
subscript_superscript) — treat these as confirmed signal, not hypothesis.
  • Up to 10 GT vs. PRED example pairs ranked by severity.

Your job (respond step-by-step internally, then output ONLY valid JSON):

STEP 1 — Observe: for each example, note the exact structural/textual difference \
between GT and PRED (e.g. "merged 3-cell header collapsed to single cell", \
"\\frac{a}{b} rendered as a/b", "row count 8 → 4").

STEP 2 — Root causes: group observations into 3–5 distinct, specific failure modes \
with evidence from pattern frequencies. Be precise — avoid generic phrases like \
"model limitation". Example of good cause: \
"Multi-row header cells (rowspan≥2) are flattened to plain cells because the model \
was not trained on tables with complex header structures."

STEP 3 — Optimization suggestions: 3–5 actionable technical recommendations \
(training data, post-processing rules, attention mechanisms, etc.).

STEP 4 — Data synthesis plan: 4–6 tasks. Each task MUST include:
  (a) Document/table/formula type and visual appearance (layout, border style, \
      font, language, density)
  (b) Specific structural feature to emphasize (e.g. rowspan/colspan, nested \
      sub-scripts, multi-line formula, borderless grid)
  (c) Rendering scenario: scan quality, rotation, compression artifact, font size
  (d) Approximate sample count (be specific: 150–300, not "many")
  (e) Expected difficulty label: easy / medium / hard
  Example of good synthesis task: \
"Generate 200 Chinese financial report tables (A4, 8–15 rows, 4–6 cols) rendered \
 as low-quality scans (JPEG 60–70 quality) with borderless grids and at least one \
 merged header row spanning ≥3 columns; label at cell level with rowspan/colspan. \
 Difficulty: hard."

Output ONLY valid JSON — no markdown fences, no extra keys:
{
  "root_causes": ["<specific cause with evidence>", ...],
  "suggestions": ["<actionable suggestion>", ...],
  "data_synthesis_plan": ["<full task description a–e>", ...]
}"""

_SYSTEM_INDIVIDUAL = """\
You are a document parsing error analyst. Each item below is a GT/PRED pair from \
an OCR/document-parsing model evaluation. For each item:
  1. State the specific structural or textual difference between GT and PRED \
     (e.g. "GT has \\\\frac{3}{4}, PRED outputs 3/4 — fraction lost").
  2. Name the most likely parsing failure reason in ≤8 words \
     (e.g. "fraction detector not triggered for small numerals").

Write both as one sentence, max 30 words. Focus on WHAT is wrong and WHY, \
not just "model failed to recognize".

Respond ONLY with valid JSON:
{"annotations": ["item 0 annotation", "item 1 annotation"]}"""


def _strip_json_fences(text: str) -> str:
    """Remove markdown code fences that Claude sometimes wraps JSON in."""
    text = text.strip()
    text = re.sub(r'^```(?:json)?\n?', '', text)
    text = re.sub(r'\n?```$', '', text)
    return text.strip()


def _table_diff_hint(gt_html: str, pred_html: str) -> str:
    """Quick structural diff hints to help the LLM locate the error faster."""
    import re as _re
    hints = []
    gt_rows = len(_re.findall(r'<tr', gt_html, _re.I))
    pred_rows = len(_re.findall(r'<tr', pred_html, _re.I))
    if gt_rows and pred_rows and gt_rows != pred_rows:
        hints.append(f"row count: GT={gt_rows} PRED={pred_rows}")
    gt_cells = len(_re.findall(r'<t[dh]', gt_html, _re.I))
    pred_cells = len(_re.findall(r'<t[dh]', pred_html, _re.I))
    if gt_cells and pred_cells and gt_cells != pred_cells:
        hints.append(f"cell count: GT={gt_cells} PRED={pred_cells}")
    if _re.search(r'colspan|rowspan', gt_html, _re.I) and not _re.search(r'colspan|rowspan', pred_html, _re.I):
        hints.append("GT has spans but PRED has none")
    return (f"[structural hints: {'; '.join(hints)}]\n") if hints else ""


def _formula_diff_hint(gt: str, pred: str) -> str:
    """Quick LaTeX diff hints."""
    hints = []
    for token in (r'\frac', r'\sum', r'\int', r'\matrix', r'_', r'^', r'\begin'):
        in_gt = token in gt
        in_pred = token in pred
        if in_gt and not in_pred:
            hints.append(f"'{token}' in GT but missing in PRED")
        elif not in_gt and in_pred:
            hints.append(f"'{token}' in PRED but not in GT")
    return (f"[latex hints: {'; '.join(hints[:3])}]\n") if hints else ""


def _format_table_example(bc: Badcase, idx: int) -> str:
    gt_html = (bc.pair.gt.content or "")[:600]
    pred_html = (bc.pair.pred.content if bc.pair.pred else "(missing)")[:600]
    patterns_str = (", ".join(bc.detected_patterns) if bc.detected_patterns else "none")
    diff = _table_diff_hint(gt_html, pred_html)
    return (
        f"--- Example {idx + 1} | score={bc.score_label} | severity={bc.severity.value} "
        f"| detected_patterns=[{patterns_str}] ---\n"
        f"{diff}"
        f"GT HTML:\n{gt_html}\n\n"
        f"PRED HTML:\n{pred_html}\n"
    )


def _format_formula_example(bc: Badcase, idx: int) -> str:
    gt_latex = (bc.pair.gt.content or "")[:400]
    pred_latex = (bc.pair.pred.content if bc.pair.pred else "(missing)")[:400]
    patterns_str = (", ".join(bc.detected_patterns) if bc.detected_patterns else "none")
    diff = _formula_diff_hint(gt_latex, pred_latex)
    return (
        f"--- Example {idx + 1} | score={bc.score_label} | severity={bc.severity.value} "
        f"| detected_patterns=[{patterns_str}] ---\n"
        f"{diff}"
        f"GT LaTeX:   {gt_latex}\n"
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

        severity_counts = Counter(bc.severity.value for bc in examples)
        severity_str = " | ".join(f"{k}={v}" for k, v in severity_counts.items())

        user_msg = (
            f"## Error Category\n{label}\n\n"
            f"## Severity Breakdown ({len(examples)} examples shown)\n{severity_str}\n\n"
            f"## Detected Sub-patterns (static analysis, sorted by frequency)\n"
            f"{pattern_summary or '(no patterns detected)\n'}\n"
            f"## GT vs PRED Examples\n"
            f"(Each example includes detected patterns and structural diff hints. "
            f"Focus on the patterns with highest frequency when writing synthesis tasks.)\n\n"
            f"{examples_text}\n\n"
            "Follow the STEP 1→4 process in the system prompt. "
            "Ground every root cause and synthesis task in the pattern frequencies above."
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
