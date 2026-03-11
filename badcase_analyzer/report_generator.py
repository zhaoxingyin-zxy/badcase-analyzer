"""
report_generator.py — Render a self-contained HTML badcase report using Jinja2.
"""
from __future__ import annotations

import base64
import os
from collections import Counter
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from badcase_analyzer.config import AnalyzerConfig
from badcase_analyzer.models import AnalysisReport, BadcaseType, Severity
from badcase_analyzer.pattern_detector import PATTERN_LABELS


# Human-readable labels for the report
_TYPE_LABELS = {
    BadcaseType.TABLE_STRUCTURE_ERROR: "Table Structure Error",
    BadcaseType.TABLE_CONTENT_ERROR: "Table Content Error",
    BadcaseType.TABLE_MISSING: "Table Missing",
    BadcaseType.TABLE_SPURIOUS: "Table Spurious",
    BadcaseType.FORMULA_RECOGNITION_ERROR: "Formula Recognition Error",
    BadcaseType.FORMULA_MISSING: "Formula Missing",
    BadcaseType.FORMULA_SPURIOUS: "Formula Spurious",
    BadcaseType.TEXT_ERROR: "Text Error",
    BadcaseType.TEXT_MISSING: "Text Missing",
}

_SEVERITY_COLORS = {
    Severity.CRITICAL: "#c0392b",
    Severity.MAJOR: "#e67e22",
    Severity.MINOR: "#f1c40f",
}


class ReportGenerator:
    def __init__(self, config: AnalyzerConfig) -> None:
        self._config = config
        template_dir = Path(__file__).parent / "templates"
        self._env = Environment(
            loader=FileSystemLoader(str(template_dir)),
            autoescape=True,
        )
        # Make helpers available in templates
        self._env.globals["BadcaseType"] = BadcaseType
        self._env.globals["Severity"] = Severity
        self._env.globals["type_label"] = _TYPE_LABELS
        self._env.globals["severity_color"] = _SEVERITY_COLORS

    def generate(self, report: AnalysisReport, output_path: str) -> None:
        """Render the HTML report and write to output_path."""
        template = self._env.get_template("report.html.jinja2")

        # Build severity summary
        severity_counts = {s: 0 for s in Severity}
        for bc_list in report.badcases_by_type.values():
            for bc in bc_list:
                severity_counts[bc.severity] += 1

        # Score distribution data for bar chart
        table_scores = [
            bc.score
            for bcs in report.badcases_by_type.values()
            for bc in bcs
            if bc.badcase_type in (
                BadcaseType.TABLE_STRUCTURE_ERROR,
                BadcaseType.TABLE_CONTENT_ERROR,
                BadcaseType.TABLE_MISSING,
            )
        ]
        formula_scores = [
            bc.score
            for bcs in report.badcases_by_type.values()
            for bc in bcs
            if bc.badcase_type in (
                BadcaseType.FORMULA_RECOGNITION_ERROR,
                BadcaseType.FORMULA_MISSING,
            )
        ]

        max_examples = self._config.report.max_examples_per_section

        # Synthesis priority stats — sorted by priority score (critical*3 + major*2 + minor)
        synthesis_stats = []
        for bt, cases in report.badcases_by_type.items():
            if not cases:
                continue
            n_critical = sum(1 for bc in cases if bc.severity == Severity.CRITICAL)
            n_major = sum(1 for bc in cases if bc.severity == Severity.MAJOR)
            n_minor = len(cases) - n_critical - n_major
            priority = n_critical * 3 + n_major * 2 + n_minor
            # Rough synthesis volume estimate: critical→×10, major→×5, minor→×2
            est_samples = n_critical * 10 + n_major * 5 + n_minor * 2

            # Pattern frequency breakdown for this category
            pattern_counter: Counter = Counter()
            for bc in cases:
                for p in bc.detected_patterns:
                    pattern_counter[p] += 1
            pattern_freq = [
                {"key": p, "label": PATTERN_LABELS.get(p, p), "count": cnt,
                 "pct": round(cnt / len(cases) * 100)}
                for p, cnt in pattern_counter.most_common()
            ]

            synthesis_stats.append({
                "type": bt,
                "label": _TYPE_LABELS.get(bt, bt.value),
                "total": len(cases),
                "critical": n_critical,
                "major": n_major,
                "minor": n_minor,
                "priority": priority,
                "est_samples": est_samples,
                "pattern_freq": pattern_freq,
                "llm": report.llm_category_analysis.get(bt),
            })
        synthesis_stats.sort(key=lambda x: x["priority"], reverse=True)

        # Pre-compute score distribution buckets for bar charts
        _teds_buckets = [(0.0, 0.2), (0.2, 0.4), (0.4, 0.6), (0.6, 0.8)]
        table_score_buckets = [
            {"label": f"{lo:.1f}–{hi:.1f}",
             "count": sum(1 for s in table_scores if lo <= s < hi)}
            for lo, hi in _teds_buckets
        ]

        html = template.render(
            report=report,
            config=report.config,
            severity_counts=severity_counts,
            table_scores=table_scores,
            table_score_buckets=table_score_buckets,
            formula_scores=formula_scores,
            max_examples=max_examples,
            synthesis_stats=synthesis_stats,
            type_label=_TYPE_LABELS,
            severity_color=_SEVERITY_COLORS,
        )

        with open(output_path, "w", encoding="utf-8") as f:
            f.write(html)

    def embed_image(self, image_path: str) -> str:
        """Return a base64 data URI for inline embedding."""
        try:
            ext = Path(image_path).suffix.lower().lstrip(".")
            mime = {"jpg": "jpeg", "jpeg": "jpeg", "png": "png",
                    "gif": "gif", "webp": "webp"}.get(ext, "png")
            with open(image_path, "rb") as f:
                data = base64.b64encode(f.read()).decode("utf-8")
            return f"data:image/{mime};base64,{data}"
        except Exception:
            return ""
