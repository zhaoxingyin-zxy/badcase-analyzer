"""Shared test fixtures for badcase_analyzer."""
import pytest
from badcase_analyzer.config import AnalyzerConfig, LLMConfig, ReportConfig, SeverityConfig, ThresholdConfig


@pytest.fixture
def default_config(tmp_path) -> AnalyzerConfig:
    return AnalyzerConfig(
        gt_json_path=str(tmp_path / "gt.json"),
        pred_md_dir=str(tmp_path / "pred"),
        output_html=str(tmp_path / "report.html"),
        thresholds=ThresholdConfig(),
        severity=SeverityConfig(),
        llm=LLMConfig(enabled=False),
        report=ReportConfig(),
    )
