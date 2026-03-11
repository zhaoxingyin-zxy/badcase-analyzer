"""
matcher.py — Match GT elements to prediction elements using OmniDocBench algorithms.
"""
from __future__ import annotations

from typing import Optional

from badcase_analyzer.config import AnalyzerConfig
from badcase_analyzer.models import ElementType, GTElement, MatchedPair, PredElement
from badcase_analyzer.vendor.data_preprocess import (
    clean_string, normalized_formula, textblock2unicode,
)
from badcase_analyzer.vendor.extract import md_tex_filter
from badcase_analyzer.vendor.match import match_gt2pred_simple


# Map from ElementType to the line_type expected by match_gt2pred_simple
_LINE_TYPE = {
    ElementType.TABLE: "html_table",
    ElementType.FORMULA: "formula",
    ElementType.TEXT: "text",
    ElementType.TITLE: "text",
}

# Map from ElementType to the pred_dataset keys produced by md_tex_filter
_PRED_KEYS = {
    ElementType.TABLE: ["html_table", "latex_table"],
    ElementType.FORMULA: ["equation_isolated"],
    ElementType.TEXT: ["text_all"],
    ElementType.TITLE: ["text_all"],
}


def _normalize(content: str, element_type: ElementType) -> str:
    if element_type == ElementType.FORMULA:
        return normalized_formula(content)
    if element_type in (ElementType.TEXT, ElementType.TITLE):
        return clean_string(textblock2unicode(content))
    return content  # table: no normalization for matching


def _gt_element_to_match_dict(el: GTElement) -> dict:
    """Convert GTElement to the dict shape expected by match_gt2pred_simple."""
    return {
        "category_type": el.element_type.value,
        "content": el.content,
        "order": el.order,
        "attribute": el.attribute,
        "anno_id": el.anno_id,
        # Fields used by get_gt_pred_lines for specific line_types:
        "html": el.raw.get("html", ""),
        "latex": el.raw.get("latex", ""),
        "text": el.raw.get("text", ""),
    }


def _pred_item_to_pred_element(item: dict) -> PredElement:
    return PredElement(
        category_type=item.get("category_type", ""),
        content=item.get("content", ""),
        position=item.get("position", [0, 0]),
        fine_category_type=item.get("fine_category_type"),
    )


class ElementMatcher:
    """
    Match GT elements to prediction elements per page, per element type.
    Wraps match_gt2pred_simple from OmniDocBench.
    """

    def __init__(self, config: AnalyzerConfig) -> None:
        self._config = config

    def extract_pred_elements(self, pred_md: str) -> dict[str, list[dict]]:
        """Parse prediction markdown into categorized element dicts."""
        if not pred_md.strip():
            return {}
        return dict(md_tex_filter(pred_md))

    def match_page(
        self,
        page_id: str,
        gt_elements: list[GTElement],
        pred_md: str,
    ) -> list[MatchedPair]:
        """
        Match all GT elements on a page to their prediction counterparts.
        Returns a list of MatchedPair (one per GT element, plus spurious preds).
        """
        pred_dataset = self.extract_pred_elements(pred_md)

        # If no prediction at all, every GT element is MISSING
        if not pred_dataset:
            return [self._make_missing_pair(page_id, el) for el in gt_elements]

        all_pairs: list[MatchedPair] = []

        # Group GT elements by ElementType and process each bucket
        for element_type in (ElementType.TABLE, ElementType.FORMULA, ElementType.TEXT, ElementType.TITLE):
            bucket_gt = [el for el in gt_elements if el.element_type == element_type]
            if not bucket_gt:
                continue

            line_type = _LINE_TYPE[element_type]
            pred_keys = _PRED_KEYS[element_type]

            # Collect pred items for this bucket
            bucket_pred: list[dict] = []
            for key in pred_keys:
                bucket_pred.extend(pred_dataset.get(key, []))

            gt_dicts = [_gt_element_to_match_dict(el) for el in bucket_gt]

            if not bucket_pred:
                # All GT in this bucket are missing
                all_pairs.extend(self._make_missing_pair(page_id, el) for el in bucket_gt)
                continue

            match_list, unmatch_table_pred = match_gt2pred_simple(
                gt_dicts, bucket_pred, line_type, page_id
            )

            # Convert match_list entries to MatchedPair objects
            for m in match_list:
                gt_idx_list = m.get("gt_idx", [""])
                if not gt_idx_list or gt_idx_list[0] == "":
                    # Spurious prediction (no GT match) — skip for now, handled separately
                    continue

                gt_idx = gt_idx_list[0]
                if gt_idx == "" or gt_idx >= len(bucket_gt):
                    continue

                gt_el = bucket_gt[gt_idx]
                pred_content = m.get("pred", "")
                pred_el: Optional[PredElement] = None
                if pred_content:
                    pred_el = PredElement(
                        category_type=m.get("pred_category_type", ""),
                        content=pred_content,
                        position=[m.get("pred_position", 0), 0],
                    )

                norm_gt = m.get("norm_gt", _normalize(gt_el.content, element_type))
                norm_pred = m.get("norm_pred", _normalize(pred_content, element_type) if pred_content else "")
                edit = float(m.get("edit", 1.0))

                all_pairs.append(MatchedPair(
                    page_id=page_id,
                    gt=gt_el,
                    pred=pred_el,
                    norm_gt=norm_gt,
                    norm_pred=norm_pred,
                    raw_score=0.0,      # filled in by Scorer
                    edit_distance=edit,
                ))

        return all_pairs

    def _make_missing_pair(self, page_id: str, el: GTElement) -> MatchedPair:
        return MatchedPair(
            page_id=page_id,
            gt=el,
            pred=None,
            norm_gt=_normalize(el.content, el.element_type),
            norm_pred="",
            raw_score=0.0,
            edit_distance=1.0,
        )
