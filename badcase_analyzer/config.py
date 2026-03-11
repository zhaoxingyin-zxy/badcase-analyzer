"""
config.py — Configuration dataclasses and YAML loader for badcase_analyzer.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass
class ThresholdConfig:
    table_teds: float = 0.8
    formula_edit_dist: float = 0.3
    text_edit_dist: float = 0.5


@dataclass
class SeverityConfig:
    critical_teds: float = 0.5
    critical_edit_dist: float = 0.6


@dataclass
class LLMConfig:
    enabled: bool = True
    model: str = "claude-haiku-4-5-20251001"
    max_tokens: int = 1024
    temperature: float = 0.2
    batch_size: int = 10
    max_examples_per_category: int = 5
    api_key_env: str = "ANTHROPIC_API_KEY"


@dataclass
class ReportConfig:
    max_examples_per_section: int = 20
    include_text_badcases: bool = False
    embed_page_images: bool = True


@dataclass
class AnalyzerConfig:
    gt_json_path: str = ""
    pred_md_dir: str = ""
    output_html: str = "badcase_report.html"
    image_dir: str = ""
    thresholds: ThresholdConfig = field(default_factory=ThresholdConfig)
    severity: SeverityConfig = field(default_factory=SeverityConfig)
    llm: LLMConfig = field(default_factory=LLMConfig)
    report: ReportConfig = field(default_factory=ReportConfig)


def _deep_merge(base: dict, override: dict) -> dict:
    """Recursively merge override into base (override wins)."""
    result = dict(base)
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def _apply_dot_overrides(data: dict, overrides: dict) -> dict:
    """Apply flat dot-notation overrides like {'llm.enabled': False}."""
    for key, value in overrides.items():
        if '.' in key:
            parts = key.split('.', 1)
            if parts[0] not in data:
                data[parts[0]] = {}
            data[parts[0]] = _apply_dot_overrides(
                data[parts[0]] if isinstance(data.get(parts[0]), dict) else {},
                {parts[1]: value}
            )
        else:
            data[key] = value
    return data


def load_config(yaml_path: str | None = None, overrides: dict | None = None) -> AnalyzerConfig:
    """
    Load configuration from YAML file and apply optional overrides.

    Priority (lowest → highest):
      1. Built-in defaults (dataclass defaults)
      2. Default config.yaml in package directory
      3. User-supplied yaml_path
      4. overrides dict (supports dot-notation keys like 'llm.enabled')
    """
    # Start with package default config.yaml
    default_yaml = Path(__file__).parent.parent / "config.yaml"
    raw: dict[str, Any] = {}

    if default_yaml.exists():
        with open(default_yaml, encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}

    # Layer user config on top
    if yaml_path:
        with open(yaml_path, encoding="utf-8") as f:
            user_raw = yaml.safe_load(f) or {}
        raw = _deep_merge(raw, user_raw)

    # Apply CLI/programmatic overrides
    if overrides:
        raw = _apply_dot_overrides(raw, overrides)

    # Build nested dataclasses
    thresholds = ThresholdConfig(**{
        k: raw.get("thresholds", {}).get(k, getattr(ThresholdConfig, "__dataclass_fields__")[k].default)
        for k in ThresholdConfig.__dataclass_fields__
    })

    severity_raw = raw.get("severity", {})
    severity = SeverityConfig(
        critical_teds=severity_raw.get("critical_teds", 0.5),
        critical_edit_dist=severity_raw.get("critical_edit_dist", 0.6),
    )

    llm_raw = raw.get("llm", {})
    llm = LLMConfig(
        enabled=llm_raw.get("enabled", True),
        model=llm_raw.get("model", "claude-haiku-4-5-20251001"),
        max_tokens=llm_raw.get("max_tokens", 1024),
        temperature=llm_raw.get("temperature", 0.2),
        batch_size=llm_raw.get("batch_size", 10),
        max_examples_per_category=llm_raw.get("max_examples_per_category", 5),
        api_key_env=llm_raw.get("api_key_env", "ANTHROPIC_API_KEY"),
    )

    report_raw = raw.get("report", {})
    report = ReportConfig(
        max_examples_per_section=report_raw.get("max_examples_per_section", 20),
        include_text_badcases=report_raw.get("include_text_badcases", False),
        embed_page_images=report_raw.get("embed_page_images", True),
    )

    return AnalyzerConfig(
        gt_json_path=raw.get("gt_json_path", ""),
        pred_md_dir=raw.get("pred_md_dir", ""),
        output_html=raw.get("output_html", "badcase_report.html"),
        image_dir=raw.get("image_dir", ""),
        thresholds=thresholds,
        severity=severity,
        llm=llm,
        report=report,
    )
