"""Tests for DataLoader."""
import json
import pytest
from badcase_analyzer.loader import DataLoader
from badcase_analyzer.models import ElementType


SAMPLE_GT = [
    {
        "layout_dets": [
            {
                "category_type": "table",
                "anno_id": 1,
                "order": 0,
                "ignore": False,
                "poly": [0, 0, 100, 0, 100, 100, 0, 100],
                "html": "<table><tr><td>A</td></tr></table>",
                "attribute": {},
            },
            {
                "category_type": "equation_isolated",
                "anno_id": 2,
                "order": 1,
                "ignore": False,
                "poly": [],
                "latex": r"\sum_{i=1}^{n} x_i",
                "attribute": {},
            },
            {
                "category_type": "abandon",   # should be skipped
                "anno_id": 3,
                "order": 2,
                "ignore": False,
                "poly": [],
                "text": "ignored",
                "attribute": {},
            },
        ],
        "page_info": {
            "image_path": "images/test_page_001.jpg",
            "page_attribute": {"data_source": "academic_literature"},
        },
    }
]


@pytest.fixture
def loader_with_data(default_config, tmp_path):
    gt_path = tmp_path / "gt.json"
    gt_path.write_text(json.dumps(SAMPLE_GT), encoding="utf-8")
    pred_dir = tmp_path / "pred"
    pred_dir.mkdir()
    (pred_dir / "test_page_001.md").write_text("# Sample\n\nSome text.", encoding="utf-8")
    default_config.gt_json_path = str(gt_path)
    default_config.pred_md_dir = str(pred_dir)
    return DataLoader(default_config)


def test_derive_page_id(loader_with_data):
    assert loader_with_data.derive_page_id("images/test_page_001.jpg") == "test_page_001"
    assert loader_with_data.derive_page_id("test_page_001.jpg") == "test_page_001"


def test_load_returns_pages_and_pred_map(loader_with_data):
    pages, pred_map = loader_with_data.load()
    assert len(pages) == 1
    assert "test_page_001" in pred_map


def test_build_gt_elements_skips_abandon(loader_with_data, tmp_path):
    pages, _ = loader_with_data.load()
    elements = loader_with_data.build_gt_elements(pages[0])
    categories = [e.category_type for e in elements]
    assert "abandon" not in categories
    assert len(elements) == 2


def test_build_gt_elements_maps_types(loader_with_data, tmp_path):
    pages, _ = loader_with_data.load()
    elements = loader_with_data.build_gt_elements(pages[0])
    types = {e.category_type: e.element_type for e in elements}
    assert types["table"] == ElementType.TABLE
    assert types["equation_isolated"] == ElementType.FORMULA


def test_build_gt_elements_table_content(loader_with_data, tmp_path):
    pages, _ = loader_with_data.load()
    elements = loader_with_data.build_gt_elements(pages[0])
    table_el = next(e for e in elements if e.category_type == "table")
    assert "<table>" in table_el.content


def test_build_gt_elements_ignores_ignore_flag(loader_with_data, default_config, tmp_path):
    # Add an ignored element
    gt = json.loads((tmp_path / "gt.json").read_text())
    gt[0]["layout_dets"].append({
        "category_type": "text_block",
        "anno_id": 99,
        "order": 5,
        "ignore": True,
        "poly": [],
        "text": "ignored text",
        "attribute": {},
    })
    (tmp_path / "gt.json").write_text(json.dumps(gt))
    loader = DataLoader(default_config)
    pages, _ = loader.load()
    elements = loader.build_gt_elements(pages[0])
    assert all(e.anno_id != 99 for e in elements)
