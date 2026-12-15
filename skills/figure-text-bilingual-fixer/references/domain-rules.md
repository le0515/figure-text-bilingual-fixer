# G04 科研图文字修正与中英双语排版 — 领域规则、字段字典与提示词模板

## 1. 核验与排版核心规则
1. **词表方向与覆盖**：
   - `terms.json` 含显式 `source/target`（或 `original/replacement`、`before/after`）时严格按给定方向；
   - 仅含 `en/zh` 双列时，目标语言为 `en` 按 `zh → en` 核验，为 `zh` 按 `en → zh` 核验；
   - 若参考词表包含原图中确实不存在的条目，须在 `labels-spec.json` 的 `not_in_figure_terms` 中逐项登记并说明原因，不得静默忽略或虚构修改。
2. **双语与删除特例**：
   - `requested_language_mode == "bilingual"` 时，每条普通译文必须设置两行 `display_text`（例如 `"特征提取\nFeature Extraction"`）；
   - 双语同时纠错（如原文 `Guage` 改为中文 `雨量计` 且英文修正为 `Gauge`）时，保持 `original_text: "Guage"`，设 `approved_secondary: "Gauge"` 与 `display_text: "雨量计\nGauge"`；
   - 中英共用科学符号/缩写（如 `MMPs`、`pH`、`DNA`）无需强行双行，写明 `shared_label_reason` 即可；
   - 删除标签或多余阈值设 `action: "delete"`、`expected_text: ""`、`display_text: ""`。
3. **字体与尺寸约束**：
   - `init` 自动扫描容器已安装 CJK/Latin 字体并填入 `labels-spec.starter.json` 的 `font_file`（也支持填 `"AUTO"` / `"AUTO_CJK"` / `"AUTO_LATIN"` 自动解析）；
   - 轨道 B 自动求 `font_rules.json` 中 `min_px/max_px` 与 `min_pt/max_pt`（按真实 DPI 换算）的交集；DPI 冲突时必须回到原始规格核对；
   - 不得缩小至 `min_px`/`min_pt` 下限以下硬塞文字，应优先扩展留白框、合理换行或使用轨道 A 重排。
4. **对比度与笔画擦除**：
   - `typeset.py` 逐行在笔画核心像素上计算 WCAG 亮度对比度第 10 百分位（`contrast_p10_by_line`，默认门槛 `3.0`）；
   - 浅色纹理底图去深色旧字时，在 `box` 内指定紧贴旧字的 `erase_box` 与 `dark_ink_threshold`（如 `150`），脚本仅替换旧字笔画区并自动对齐周边纸面色温，严禁把邻近细线或箭头框入 `erase_box`。

## 2. 生图/编辑模型精确提示词模板（轨道 A）
调用 `environment/resources.yaml` 提供的平台生图/编辑模型时，按以下结构编写提示词：

```text
Edit ONLY the specified text labels in this scientific figure. Keep ALL non-target graphics,
curves, data points, icons, arrows, borders, layout, aspect ratio, colors, and unlisted text
100% identical to the original image.

Target language mode: <zh | en | bilingual>
Typography constraints: <font_family / size / clean anti-aliased rendering / no overlap>

Exact label changes (follow spelling, case, units, subscripts/superscripts verbatim):
1. [Region / Position]: "<original_text>" -> "<exact target text or 2-line bilingual text>"
2. [Region / Position]: "<original_text>" -> REMOVE cleanly and restore local background

Hard rules:
- Do NOT abbreviate, paraphrase, or drop qualifiers/units (e.g., preserve mW vs MW, MAPs vs MMPs, minus sign, subscripts/superscripts, Greek letters).
- Do NOT translate terms not listed above or alter arrows/legends/axis ticks.
- For long title replacements: wrap cleanly into 2 balanced lines inside the title area without dropping qualifiers, colliding with arrows/boxes, or shrinking text too small.
- For deleted labels/thresholds: erase the text and any attached leader/pointer cleanly and seamlessly restore the local background with zero ghosting.
- For full-figure Chinese translation: translate EVERY listed English term strictly per the glossary, keep listed technical abbreviations/symbols verbatim, and render every Chinese stroke sharply without garbling.
- Output at the exact same aspect ratio and crisp high resolution as the input.
```

生图返回后，**务必先用 `label_fix_guard.py composite` 执行自动尺寸对齐与框内羽化零漂移回贴**，再打开 `/app/work/audit_sheet.png` 逐个放大核查每条文字与差值图。

## 3. `labels-spec.json` 核心字段速查
| 字段 | 适用模式 | 说明 |
|---|---|---|
| `edit_mode` | 通用 | `model_composite`（轨道 A 零漂移回贴）/ `model_full_canvas`（整图模型重排）/ `typeset`（轨道 B 精排）/ `external` |
| `requested_language_mode` | 通用 | `zh` / `en` / `bilingual` |
| `composite_report` | `model_composite` | `/app/work` 下的回贴报告文件名（默认 `composite-report.json`） |
| `typeset_report` | `typeset` | `/app/work` 下的排版报告文件名（默认 `layout.json`） |
| `protected_boxes` | 通用 | 禁止改动的邻近图形像素框列表 `[[x1,y1,x2,y2], ...]` |
| `not_in_figure_terms` | 通用 | `terms.json` 中确认未出现在原图的词条排除清单 |
| `labels[].box` | 局部改图 | 目标修改像素框 `[左, 上, 右, 下]`（右下不含） |
| `labels[].verified_in_figure` | 通用 | 必须在实际目视查看终图并核对逐字无误后才可设为 `true` |
| `contract_fields` | 通用 | 案例 `output_contract` 要求的附加顶层字段（不覆盖系统校验状态） |
