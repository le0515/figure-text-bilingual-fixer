# Figure Text & Bilingual Fixer (`figure-text-bilingual-fixer` v2.0.2)

面向 **G04 科研绘图·文字修正与中英双语排版**（`challenge-f2630d48`）的双轨工程 Skill：将平台生图/编辑模型能力与确定性像素零漂移回贴、外科手术式 Pillow 排版及词表/字体硬核验融为一体。

## 核心能力
- **自动盘点定位（`init`）**：解析 `case.json`、`font_rules.json`、`terms.json`、`capability_scope.json` 与 `environment/resources.yaml`，自动发现容器可用中英字体、生成带像素坐标标尺的 `grid_overlay.png` 及可选 Tesseract OCR 候选框。
- **轨道 A · 生图零漂移回贴（`composite`）**：对平台生图模型返回图自动执行分辨率对齐（LANCZOS）与框内羽化回贴（`feather_composite`），数学保证框外零像素漂移（`outside_changed_pixels == 0`、`protected_mae == 0.0`），并自动产出 `Before | After | Diff(×6)` + 2× 局部放大审核图 `audit_sheet.png`。
- **轨道 B · 确定性精排（`typeset.py`）**：支持 `px/pt` 规则交集字号、原子单位不断行、字形 cmap 覆盖、双语两行/共用符号/授权纠错副行、笔画色温校准去字与核心像素对比度 `contrast_p10`。
- **统一审计与契约交付（`build`）**：默认非阻断收敛（可按需 `--strict`），输出 `figure.png`、`labels_check.json`、`result.json`、`validation.json` 与独立复核 CLI `verify_labels_fix.py`。

## 目录结构
- `SKILL.md`：Agent 主操作剧本（~65 行高信噪比双轨流程）
- `SUBMISSION.md`：好任务 / 好作品 / 好效果提交自述
- `references/domain-rules.md`：词表方向、双语特例、生图提示词模板与规格字段字典
- `scripts/label_fix_guard.py`：`init` / `composite` / `build` 统一主引擎
- `scripts/typeset.py`：字体发现、网格覆盖、OCR 定位、羽化回贴、审核板与 Pillow 精排引擎
- `scripts/core_guardrails.py`：严格 JSON、合同适配、检查点防绕过等通用护栏
- `assets/labels-spec-template.json`：规格模板
- `examples/minimal-demo/`：合成演示输入（非正式病例）
- `benchmarks/` & `tests/`：离线消融探针与全量单元测试

## 离线复现与测试
需要 Python 3.9+ 与 Pillow（推荐 FontTools）。

```bash
python3 -B -m unittest discover -s tests -v
python3 -B benchmarks/run_ablation.py
```
