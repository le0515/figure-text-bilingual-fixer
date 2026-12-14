---
name: figure-text-bilingual-fixer
description: Correct scientific labels, symbols, formulas and Chinese/English/bilingual text on raster figures (G04). Routes solid-background edits to deterministic Pillow typesetting (auto background sampling, baseline-shifted sub/superscripts, cmap fallback, vertical rotation, zero curve drift) and complex textured/full-diagram edits to AI image-model editing with zero-drift feathered back-compositing, 2px median seam audit, zoomed visual inspection, and strict monolingual/bilingual contract verification.
license: MIT
metadata:
  version: "2.2.0"
  compatibility: "Python 3.9+ with Pillow (optional fontTools / tesseract)"
---

# 科研绘图｜G04 文字修正与中英双语排版（v2.2）

> 预算护栏：**64 请求 / 900 秒 / 16,384 tokens**。按 **盘点定位 (`init`) → 明确双轨分流与零漂移改图 → 2× 目视终检与非阻断交付 (`build`)** 3 步闭环，详尽字段字典、生图提示词模板与特例规则见 [references/domain-rules.md](./references/domain-rules.md)。

## 硬红线
1. **逐字逐符号零差错**：严格按 `/input/task.md`、`capability_scope.json`、`terms.json` 与 `font_rules.json` 执行；保留大小写（`mW`≠`MW`）、正负号、上下标（`°C`/`±`/`≤`/`≥`/`μ`/`cm⁻²`/`CO₂`）、希腊字母与科学限定语，严禁自译未授权术语或删减限定词。
2. **严格单语纯净度（Zero Unrequested Residue）**：`requested_language_mode` 取 `zh` / `en` / `bilingual`；要求英文 (`en`) 时零残留中文字符（守卫强制拦截），要求中文 (`zh`) 时不留多余未授权英文整句，绝不因提示词用中文就擅改要求保持英文的图稿，且只交付要求语言版本的唯一成品图。
3. **非目标图形零破坏**：除授权文字区外，原有曲线、数据点、坐标轴刻度、箭头、配色与拓扑关系 100% 像素级原样保留；交付文件名与字段以 `/input/case.json` 的 `output_contract` 为准（默认 `figure.png`）。

## 第 1 步：盘点输入、自动定位与字体发现（`init`）

```bash
S=/skills/weekly-skill/scripts
python3 "$S/label_fix_guard.py" init --case /input/case.json --input /input --work /app/work --output /app/output
cp /app/work/labels-spec.starter.json /app/work/labels-spec.json
```

只首次复制 `starter.json`（勿覆盖后续修订）。阅读 `/app/work/corpus-digest.md` 与 `/app/work/edit-prompt-pack.md`（汇集 `environment/resources.yaml`、容器自动发现的中英字体、`font_rules.json`、最多 200 条 `terms.json` 含 `wrong_variants` 与可选 OCR 框），打开 `/app/work/grid_overlay.png` 直读像素坐标 `[左, 上, 右, 下]` 并标记 `protected_boxes`（邻近曲线/箭头/图例/边框）。

## 第 2 步：双轨分流改图与零漂移保护（严防误伤原图曲线）

### 轨道 B（纯色/均匀底优先：单点改字、删字、拼写与科学符号修正、垂直轴标、双语精排）
当目标文字位于**纯色或均匀背景**（如白底标题/坐标轴标、纯色标注框/图例文字）时，**优先走确定性轨道 B**——零篡改原图数据曲线与坐标刻度、零生图模糊或符号幻觉！在 `labels-spec.json` 写 `"edit_mode": "typeset"`、`"typeset_report": "layout.json"` 与每个不重叠 `box`：
- 支持 `"background": "auto"`（自动采样框内 2px 周边中位数底色并微羽化，免手取色、免 `--clean`）、`"rotation": 90`（垂直 Y 轴标签）、`"align": "left"|"center"|"right"`，或 `--clean /app/work/clean.png` + `erase_box`/`dark_ink_threshold`；

```bash
python3 "$S/typeset.py" /input/original.png /app/work/labels-spec.json /app/output/figure.png /app/work/layout.json \
  --rules /input/font_rules.json
```

引擎自动按 `font_rules.json` 的 `px`/`pt`/`min_font_pt` 交集保护字号下限、长标题平衡折行、保持数字+复合单位（`10 mA cm⁻²`、`86.2 ± 0.5%`、`CO₂ → CH₄`）不断行、**真基线偏移绘制上下标 + 跨字体 cmap 回退（0 豆腐块缺字）**、核验 `contrast_p10 >= 3.0` 并输出 2px 接缝色差巡检。

### 轨道 A（复杂底图/整图切换优先：渐变/纹理/照片背景或整图流程图语言切换）
1. 查 `corpus-digest.md` 中的 `environment/resources.yaml` 与 `/app/work/edit-prompt-pack.md`（并参考 `references/domain-rules.md` 区域模板），将原图传入平台生图模型精确下达逐项修改清单，保存模型生图结果至 `/app/work/model_edited.png`（不虚报未发生的模型调用）。
2. 执行自动尺寸对齐 + **鲁棒中位数色温对齐 + 框内向内羽化零漂移回贴**（数学保证 `outside_changed_pixels == 0`，并检测 `EDGE_CLIP_WARNING` 裁边与 2px 中位数接缝色差 `SEAM_WARNING`，生成 `Before | After | Diff(×6)` + 2× 局部放大审核板 `/app/work/audit_sheet.png`）：

```bash
python3 "$S/label_fix_guard.py" composite \
  --source /input/original.png --edited /app/work/model_edited.png \
  --spec /app/work/labels-spec.json --output /app/output/figure.png \
  --work /app/work --feather 3 --tone-match
```

- 长标题/双语两行增宽时，回贴 `box` 须覆盖新文字外接框并留足 `8–16 px` 余量（避开 `protected_boxes`）；若出现 `EDGE_CLIP_WARNING` 或 `SEAM_WARNING`，立即扩框或改用轨道 B 定点重排。
- 仅当未手填逐项 `box` 时可加 `--auto-boxes`；在 `labels-spec.json` 写 `"edit_mode": "model_composite"` 与 `"composite_report": "composite-report.json"`。
- 若整图流程图所有节点框随译文整体伸缩无法局部回贴，可设 `"edit_mode": "model_full_canvas"` 并填写关键 `protected_boxes` 核验漂移；若同时含纹理区与纯色标题/轴标，可设 `"edit_mode": "hybrid"`（先轨道 A 回贴纹理区至 `/app/work/hybrid_mid.png`，再对该图执行轨道 B 精排至输出图）。

## 第 3 步：2× 目视终检与非阻断交付（`build`）

打开 `/app/work/audit_sheet.png` 与输出图原尺寸逐项复核：① 拼写、大小写、正负号、真上下标与科学符号零差错、零缺字豆腐块；② 单语纯净度零残留（不输出未要求语言变体图），双语两行合规（共用缩写填 `shared_label_reason`，纠错副行填 `approved_secondary`）；③ 折行清晰不撞轴/图例、无框边裁切与接缝色差、删除项（`action: "delete"`, `expected_text: ""`）无残影；④ 原图曲线、箭头与颜色零漂移。发现瑕疵定点返修（最多 2 轮），确认后将 `verified_in_figure`、`font_rules_followed`、`non_target_graphics_preserved` 置为 `true`（原图不存在的参考词条列入 `not_in_figure_terms`）：

```bash
python3 "$S/label_fix_guard.py" build --spec /app/work/labels-spec.json --case /input/case.json --input /input --work /app/work --output /app/output
python3 /app/output/verify_labels_fix.py /app/output
```

默认非阻断收敛（退出码 `0`，问题写入 `validation.json` 供定点修正后重跑至 `BUILD PASS`）。确认成品图、`labels_check.json`、`result.json`（及 `output_contract` 指定的其他产物）完整合规后，简明汇总修改清单、语言纯净度、零漂移与接缝核验结果。
