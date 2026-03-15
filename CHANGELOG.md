# Changelog

## [Unreleased] — Next Steps

### P1 高优先级
- [ ] **LLM 实测验证** — 配置 `.env` 后跑完整 LLM 模式，验证新 prompt 的 `data_synthesis_plan` 是否包含 5 要素（类型/结构/扫描场景/数量/难度），`root_causes` 是否引用 pattern 频率
- [ ] **文本 badcase 支持** — 当前 TEXT_ERROR / TEXT_MISSING 无专项 pattern 检测，添加 `detect_text_patterns()`（版式混乱、段落合并、表格误识别为文本等），报告第 2 节扩展为三类
- [ ] **多模型对比** — 支持多个 `--pred` 目录，生成并排对比报告（多模型同一 GT 的得分差异）

### P2 中优先级
- [ ] **合成任务导出** — 一键将 `data_synthesis_plan` 导出为 JSON/CSV，直接交标注团队使用
- [ ] **增量分析** — 缓存已分析页面，只处理新增页面
- [ ] **per-category 阈值** — YAML 配置支持为表格/公式/文本分别设置阈值

---

## [0.2.0] — 2026-03-15

### 新增
- **Carousel 导航**（`report.html.jinja2`）
  - 第 2 节（表格 badcase）、第 3 节（公式 badcase）、第 4 节（缺失元素）均改为 Prev/Next 轮播
  - 每个轮播显示 "1/N" 计数器，Prev/Next 按钮边界自动禁用
  - 公式轮播切换时调用 `MathJax.typesetPromise()` 保证公式重新渲染

### 优化
- **LLM Prompt 大幅升级**（`llm_analyzer.py`）
  - System prompt 注入领域背景（OCR/文档解析、TEDS/Levenshtein 语义）
  - 要求 4 步推理链：Observe → Root Causes → Suggestions → Data Synthesis Plan
  - Root cause 必须引用 pattern 频率为证据，禁止泛化表述
  - 合成任务强制 5 要素：(a) 文档类型+视觉外观 (b) 具体结构特征 (c) 扫描/渲染场景 (d) 精确样本数量 (e) 难度标签
  - Example formatter 新增结构 diff hints：表格（行数差/单元格数差/colspan 丢失）+ 公式（关键 token 丢失检测）
  - Individual annotation prompt 要求先陈述具体 diff，再给出失败原因（≤8 词，总计 ≤30 词）

---

## [0.1.0] — 2026-03-14

### 初始发布
- 完整 pipeline：DataLoader → ElementMatcher → Scorer → BadcaseDetector → LLMAnalyzer → ReportGenerator
- TEDS（表格）+ 归一化 Levenshtein（公式/文本）评分
- 25+ 细粒度错误子模式检测（`pattern_detector.py`）
- 7 节 HTML 报告，含 Data Synthesis Plan（第 6 节）
- Claude API 两层调用：类别分析 + CRITICAL 条目逐条批注
- GitHub 仓库：`zhaoxingyin-zxy/badcase-analyzer`
