---
name: figure-text-bilingual-fixer
description: Correct scientific labels, symbols, formulas and Chinese/English/bilingual text on raster figures (G04). Combines AI image-model editing with zero-drift feathered back-compositing and surgical Pillow typesetting, plus coordinate grid/font discovery, zoomed visual audit sheets, glossary/font-rule verification, and contract-safe delivery.
license: MIT
metadata:
  version: "2.0.2"
  compatibility: "Python 3.9+ with Pillow (optional fontTools / tesseract)"
---

# 科研绘图｜G04 文字修正与中英双语排版（v2.0.2）

> 预算护栏：**64 请求 / 900 秒 / 16,384 tokens**。按 **盘点定位 (`init`) → 选轨改图与零漂移回贴 → 目视复核与交付 (`build`)** 3 步闭环，详尽字段字典、生图提示词模板与特例规则见 [references/domain-rules.md](./references/domain-rules.md)。

## 硬红线
1. **逐字逐符号零差错**：严格按 `/input/task.md`、`capability_scope.json`、`terms.json` 与 `font_rules.json` 执行；保留大小写（`mW`≠`MW`）、正负号、上下标、希腊字母与科学限定语，严禁自译未授权术语或删减限定词。
2. **严格遵守要求语言版本**：`requested_language_mode` 取 `zh` / `en` / `bilingual`；仅交付任务指定的语言版本，绝不因提问使用中文就擅改要求保留英文的图稿。
3. **非目标图形零破坏**：除授权文字区外，原有曲线、箭头、坐标、配色与拓扑关系原样保留；实际交付文件名与字段以 `/input/case.json` 的 `output_contract` 为准。

## 第 1 步：盘点输入、自动定位与字体发现（`init`）

```bash
S=/skills/weekly-skill/scripts
python3 "$S/label_fix_guard.py" init --case /input/case.json --input /input --work /app/work --output /app/output
cp /app/work/labels-spec.starter.json /app/work/labels-spec.json
```

只首次复制 `starter.json`（勿覆盖后续修订）。阅读 `/app/work/corpus-digest.md`（已汇集 `environment/resources.yaml`、可用生图资源、容器自动发现的中英字体、`font_rules.json`、`terms.json` 与可选 OCR 框），打开 `/app/work/grid_overlay.png` 直读像素坐标 `[左, 上, 右, 下]` 并标记 `protected_boxes`（邻近箭头/图例/曲线）。

## 第 2 步：双轨改图与零漂移保护（按图稿复杂度二选一）

### 轨道 A（优先：复杂科研图、纹理背景、上下标公式、整图流程图翻译）
1. 查 `corpus-digest.md` 中的 `environment/resources.yaml` 与可用生图/编辑工具，将 `/input/original.png` 传入平台生图模型，按 `references/domain-rules.md` 模板给出精确修改清单（原词 → 权威目标词、目标语言、禁改区域），保存生图结果至 `/app/work/model_edited.png`（不虚报未发生的模型调用）。
2. 执行自动尺寸对齐 + **框内羽化零漂移回贴**（消除生图模型常见分辨率微变与框外扩散漂移，数学保证 `outside_changed_pixels == 0` 且生成 `Before | After | Diff(×6)` + 2× 局部放大审核板 `/app/work/audit_sheet.png`）：

```bash
python3 "$S/label_fix_guard.py" composite \
  --source /input/original.png --edited /app/work/model_edited.png \
  --spec /app/work/labels-spec.json --output /app/output/figure.png \
  --work /app/work --feather 3 --tone-match
```

- **防裁切与残影**：长标题重排、公式修正或删除阈值时，回贴 `box` 须完整包住新旧文字外接框并外扩 `8–16 px` 余量（避开曲线/箭头），确保不断字、无残影。
- 仅当未手填逐项 `box` 时可加 `--auto-boxes` 自动聚类高变化区；在 `labels-spec.json` 写 `"edit_mode": "model_composite"` 与 `"composite_report": "composite-report.json"`。
- 若整图流程图所有节点框整体随译文伸缩导致无法局部回贴，可直存模型终图至 `/app/output/figure.png`，在规格设 `"edit_mode": "model_full_canvas"` 并填写关键 `protected_boxes` 核验漂移。

### 轨道 B（确定性精排：纯色/已去字底图的精准横排、双语两行、阈值删除或无生图模型）
将去字底图存至 `/app/work/clean.png`（纯色底可逐项写 `background` 省去 `--clean`），在 `labels-spec.json` 写 `"edit_mode": "typeset"`、`"typeset_report": "layout.json"` 与每个不重叠 `box`（或 `erase_box` + `dark_ink_threshold`）：

```bash
python3 "$S/typeset.py" /input/original.png /app/work/labels-spec.json /app/output/figure.png /app/work/layout.json \
  --rules /input/font_rules.json --clean /app/work/clean.png
```

工具自动按 `font_rules.json` 的 `px`/`pt` 交集取最大字号、保持数字+单位不断行、校验字形 cmap 及每行核心像素亮度比 `contrast_p10 >= 3.0`。

## 第 3 步：目视放大复核与非阻断交付（`build`）

打开 `/app/work/audit_sheet.png` 与 `/app/output/figure.png` 原尺寸复核每一处修改：拼写与大小写（如 `MAPs→MMPs`、`mW≠MW`）、正负号、上下标与公式、单位、长标题完整保留限定语且平衡折行、双语两行（共用缩写填 `shared_label_reason`，纠错双语填 `approved_secondary`）、删除项（`action: "delete"`, `expected_text: ""`）彻底擦净零残影、`/app/output/` 仅保留目标语言的唯一 `figure.png`（不遗留多余语言图），以及非目标图形无残影无偏移；若发现错字、截断或漂移，针对性返修（最多 2 轮）。全部目视确认后再将每项 `verified_in_figure`、`font_rules_followed`、`non_target_graphics_preserved` 置为 `true`（词表中确实未出现在原图的条目列入 `not_in_figure_terms`）：

```bash
python3 "$S/label_fix_guard.py" build --spec /app/work/labels-spec.json --case /input/case.json --input /input --work /app/work --output /app/output
python3 /app/output/verify_labels_fix.py /app/output
```

默认非阻断收敛（退出码 `0`，问题写入 `validation.json` 供定点修正后重跑至 `BUILD PASS`）。确认 `/app/output/figure.png`、`labels_check.json`、`result.json` 完整合规后，在最终回复中简明汇总修改清单、语言版本、零漂移核验结果与受限说明。
