"""
loader.py — Load OmniDocBench GT JSON and prediction Markdown files.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

from badcase_analyzer.config import AnalyzerConfig
from badcase_analyzer.models import ElementType, GTElement


# Category types that map to each ElementType
_TABLE_CATS = {"table"}
_FORMULA_CATS = {"equation_isolated"}
_TEXT_CATS = {"text_block", "title", "reference", "figure_caption", "table_caption",
              "table_footnote", "figure_footnote", "page_footnote", "header", "footer",
              "page_number", "equation_caption", "code_txt", "code_algorithm"}

# All categories we care about (skip abandon, figure, seal, etc.)
_RELEVANT_CATS = _TABLE_CATS | _FORMULA_CATS | _TEXT_CATS


def _category_to_element_type(category: str) -> Optional[ElementType]:
    if category in _TABLE_CATS:
        return ElementType.TABLE
    if category in _FORMULA_CATS:
        return ElementType.FORMULA
    if category == "title":
        return ElementType.TITLE
    if category in _TEXT_CATS:
        return ElementType.TEXT
    return None


def _get_content(item: dict, element_type: ElementType) -> str:
    """Extract the primary content string based on element type."""
    if element_type == ElementType.TABLE:
        return item.get("html") or item.get("latex") or ""
    if element_type == ElementType.FORMULA:
        return item.get("latex") or ""
    # text / title
    return item.get("text") or ""


class DataLoader:
    """
    Load GT JSON and prediction Markdown files, pairing them by page ID.

    GT JSON format: list of page dicts, each with layout_dets + page_info.
    Prediction: one .md file per page, named <page_id>.md
    Page ID is derived from page_info.image_path basename (no extension).
    """

    def __init__(self, config: AnalyzerConfig) -> None:
        self._config = config

    def load(self) -> tuple[list[dict], dict[str, str]]:
        """
        Returns:
            gt_pages:  list of raw page dicts from GT JSON
            pred_map:  {page_id: markdown_content}
        """
        gt_pages = self._load_gt()
        pred_map = self._load_predictions()
        return gt_pages, pred_map

    def _load_gt(self) -> list[dict]:
        path = self._config.gt_json_path
        if not path:
            raise ValueError("gt_json_path is not configured")
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        # OmniDocBench JSON is a list of page dicts
        if isinstance(data, list):
            return data
        raise ValueError(f"Expected a JSON list in {path}, got {type(data)}")

    def _load_predictions(self) -> dict[str, str]:
        pred_dir = self._config.pred_md_dir
        if not pred_dir:
            raise ValueError("pred_md_dir is not configured")
        pred_map: dict[str, str] = {}
        pred_path = Path(pred_dir)
        for suffix in (".md", ".mmd"):
            for md_file in pred_path.glob(f"*{suffix}"):
                page_id = md_file.stem
                with open(md_file, encoding="utf-8") as f:
                    pred_map[page_id] = f.read()
        return pred_map

    def derive_page_id(self, image_path: str) -> str:
        """
        Derive page_id from image_path stored in page_info.
        e.g. "images/foo_bar.jpg" → "foo_bar"
        """
        return os.path.splitext(os.path.basename(image_path))[0]

    def build_gt_elements(self, page: dict) -> list[GTElement]:
        """
        Parse layout_dets into GTElement list.
        Skips elements with ignore=True and categories not in RELEVANT_CATS.
        """
        elements: list[GTElement] = []
        for item in page.get("layout_dets", []):
            if item.get("ignore", False):
                continue
            category = item.get("category_type", "")
            if category not in _RELEVANT_CATS:
                continue
            element_type = _category_to_element_type(category)
            if element_type is None:
                continue
            content = _get_content(item, element_type)
            elements.append(GTElement(
                anno_id=item.get("anno_id", -1),
                order=item.get("order"),
                category_type=category,
                element_type=element_type,
                content=content,
                raw=item,
                poly=item.get("poly", []),
                attribute=item.get("attribute", {}),
            ))
        return elements
