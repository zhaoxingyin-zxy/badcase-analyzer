"""
cli.py — Command-line entry point for badcase-analyzer.

Usage:
    badcase-analyzer --gt <gt_json> --pred <pred_dir> --output report.html
    badcase-analyzer --gt <gt_json> --pred <pred_dir> --no-llm
"""
from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from typing import Optional

from tqdm import tqdm

from badcase_analyzer.config import load_config
from badcase_analyzer.detector import BadcaseDetector
from badcase_analyzer.llm_analyzer import LLMAnalyzer
from badcase_analyzer.loader import DataLoader
from badcase_analyzer.matcher import ElementMatcher
from badcase_analyzer.models import AnalysisReport, BadcaseType, PageResult
from badcase_analyzer.report_generator import ReportGenerator
from badcase_analyzer.scorer import Scorer


def build_argument_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="badcase-analyzer",
        description="Analyze document parsing badcases against OmniDocBench ground truth.",
    )
    p.add_argument("--gt", required=True, metavar="PATH",
                   help="Path to OmniDocBench GT JSON file")
    p.add_argument("--pred", required=True, metavar="DIR",
                   help="Directory containing prediction Markdown (.md) files")
    p.add_argument("--output", "-o", default="badcase_report.html", metavar="PATH",
                   help="Output HTML report path (default: badcase_report.html)")
    p.add_argument("--config", "-c", default=None, metavar="PATH",
                   help="Path to custom config.yaml (optional)")
    p.add_argument("--images", default=None, metavar="DIR",
                   help="Directory containing page images for thumbnail embedding")
    p.add_argument("--no-llm", action="store_true",
                   help="Skip LLM analysis (generate report without AI insights)")
    p.add_argument("--include-text", action="store_true",
                   help="Include text badcases in addition to tables and formulas")
    return p


def build_analysis_report(
    page_results: list[PageResult],
    config,
) -> AnalysisReport:
    """Aggregate PageResult list into a top-level AnalysisReport."""
    all_badcases = [bc for pr in page_results for bc in pr.badcases]
    badcases_by_type: dict[BadcaseType, list] = defaultdict(list)
    for bc in all_badcases:
        badcases_by_type[bc.badcase_type].append(bc)

    badcase_counts = {bt: len(lst) for bt, lst in badcases_by_type.items()}

    total_elements = sum(pr.gt_element_count for pr in page_results)

    return AnalysisReport(
        total_pages=len(page_results),
        total_elements=total_elements,
        total_badcases=len(all_badcases),
        badcase_counts=badcase_counts,
        page_results=page_results,
        badcases_by_type=dict(badcases_by_type),
        llm_category_analysis={},
        config=config,
    )


def main(argv: Optional[list[str]] = None) -> None:
    parser = build_argument_parser()
    args = parser.parse_args(argv)

    # Build config with CLI overrides
    overrides = {
        "gt_json_path": args.gt,
        "pred_md_dir": args.pred,
        "output_html": args.output,
        "llm.enabled": not args.no_llm,
        "report.include_text_badcases": args.include_text,
    }
    if args.images:
        overrides["image_dir"] = args.images

    config = load_config(args.config, overrides=overrides)

    # Validate required inputs
    if not config.gt_json_path:
        parser.error("--gt is required")
    if not config.pred_md_dir:
        parser.error("--pred is required")

    print(f"[badcase-analyzer] Loading GT from: {config.gt_json_path}")
    print(f"[badcase-analyzer] Loading predictions from: {config.pred_md_dir}")

    # -- Pipeline --
    loader = DataLoader(config)
    matcher = ElementMatcher(config)
    scorer = Scorer(config)
    detector = BadcaseDetector(config)

    gt_pages, pred_map = loader.load()
    print(f"[badcase-analyzer] {len(gt_pages)} GT pages, {len(pred_map)} prediction files")

    page_results: list[PageResult] = []

    for page in tqdm(gt_pages, desc="Analyzing pages"):
        page_id = loader.derive_page_id(page["page_info"]["image_path"])
        pred_md = pred_map.get(page_id, "")

        gt_elements = loader.build_gt_elements(page)
        if not gt_elements:
            continue

        pairs = matcher.match_page(page_id, gt_elements, pred_md)
        scored_pairs = [scorer.score_pair(p) for p in pairs]
        badcases = detector.detect(scored_pairs)

        pred_count = len(matcher.extract_pred_elements(pred_md)) if pred_md else 0

        page_results.append(PageResult(
            page_id=page_id,
            gt_element_count=len(gt_elements),
            pred_element_count=pred_count,
            matched_pairs=scored_pairs,
            badcases=badcases,
        ))

    report = build_analysis_report(page_results, config)
    print(f"[badcase-analyzer] Found {report.total_badcases} badcases across {report.total_pages} pages")

    # -- LLM Analysis --
    if config.llm.enabled:
        print("[badcase-analyzer] Running LLM analysis...")
        try:
            analyzer = LLMAnalyzer(config)
            llm_results = analyzer.analyze(report.badcases_by_type)
            report.llm_category_analysis = llm_results

            # Per-item annotations for CRITICAL badcases
            all_badcases = [bc for pr in page_results for bc in pr.badcases]
            analyzer.annotate_critical_badcases(all_badcases)
            print(f"[badcase-analyzer] LLM analyzed {len(llm_results)} categories")
        except Exception as e:
            print(f"[badcase-analyzer] WARNING: LLM analysis failed: {e}", file=sys.stderr)
            print("[badcase-analyzer] Generating report without LLM insights.")

    # -- Report Generation --
    reporter = ReportGenerator(config)
    reporter.generate(report, config.output_html)
    print(f"[badcase-analyzer] Report written to: {config.output_html}")


if __name__ == "__main__":
    main()
