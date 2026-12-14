# Figure Text & Bilingual Fixer (`figure-text-bilingual-fixer` v2.2.0)

面向 **G04 科研绘图·文字修正与中英双语排版**（`challenge-f2630d48`）的双轨工程 Skill：清晰分流纯色/均匀底确定性精排（零触碰原图曲线）与复杂底图生图零漂移回贴，并内置真上下标渲染、跨字体 cmap 零缺字、严格单语纯净度与 2px 接缝色差审计。

## 核心能力
- **自动盘点定位（`init`）**：解析 `case.json`、`font_rules.json`、`terms.json`（含 `wrong_variants` 与最多 200 条词表摘要）、`capability_scope.json` 与 `environment/resources.yaml`，自动发现容器可用中英字体、生成标尺网格图 `grid_overlay.png`、精准修图提示词包 `edit-prompt-pack.md` 及可选 Tesseract OCR 候选框。
- **轨道 B · 纯色/均匀底确定性精排（`typeset.py`）**：支持 `background: "auto"` 2px 内环中位数自动采样底色、垂直 Y 轴旋转（`rotation: 90`）、**真基线偏移上下标绘制 + FontTools 跨字体 cmap 回退（0 豆腐块缺字）**、长标题 2 行平衡折行、数字+复合单位/反应式原子不断行（`10 mA cm⁻²`、`86.2 ± 0.5%`、`CO₂ → CH₄`）、`px/pt`/`min_font_pt` 字号下限保护、核心像素 WCAG 对比度 `contrast_p10 >= 3.0` 与 2px 中位数接缝色差巡检。
- **轨道 A · 复杂底图零漂移回贴（`composite`）**：对平台生图模型返回图自动执行 LANCZOS 分辨率对齐、鲁棒中位数色温校准与框内向内羽化回贴（数学保证 `outside_changed_pixels == 0`、`protected_mae == 0.0`），同步检测框边裁切（`edge_touch_warnings`）与 2px 接缝 RGB/CIE76 ΔE，产出 `Before | After | Diff(×6)` + 2× 局部放大审核板 `audit_sheet.png`。
- **统一审计与契约交付（`build`）**：严格校验单语纯净度（`en` 零中文残留、不产出多余语言变体图）、词表覆盖与动态 `output_contract`，默认非阻断收敛（可 `--strict`），输出成品图、`labels_check.json`、`result.json`、`validation.json` 与独立复核 CLI `verify_labels_fix.py`。

## 目录结构
- `SKILL.md`：Agent 主操作剧本（~70 行高信噪比双轨流程）
- `SUBMISSION.md`：好任务 / 好作品 / 好效果提交自述
- `references/domain-rules.md`：双轨分流、词表/错拼变体、双语特例、生图提示词模板与规格字段字典
- `scripts/label_fix_guard.py`：`init` / `composite` / `build` 统一主引擎
- `scripts/typeset.py`：字体发现、真上下标与 cmap 回退精排、网格覆盖、OCR 定位、羽化回贴、接缝审计与审核板引擎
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
