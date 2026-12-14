# G04 科研图文字修正与中英双语排版 — 领域规则、字段字典与提示词模板（v2.2）

## 1. 双轨分流与排版核心规则
1. **双轨分流铁律（防误伤数据曲线）**：
   - **轨道 B 优先（确定性精排）**：纯色/均匀底上的单点改字、删字、拼写修正、科学符号（`°C`、`±`、`≤`、`≥`、`μ`、`cm⁻²`、`K⁻¹`、`CO₂ → CH₄`）、垂直 Y 轴旋转标签（`rotation: 90`）、纯色标注框与图例标签、长标题双语折行。使用 `background: "auto"` 自动采样 2px 内环中位数底色并微羽化，数学保证原图曲线与坐标轴零触碰。
   - **轨道 A 优先（生图模型 + 零漂移羽化回贴）**：复杂渐变、照片、热图、纹理底图上的文字，或整图流程图/机制图所有节点框随中英译文整体伸缩重排。
   - **混合模式**：同一图稿同时含纹理区文字与纯色标题/轴标时，可先轨道 A 局部回贴纹理区，再用轨道 B 对纯色区定点精排（保证单字锐利度与符号零差错）。
2. **词表方向、错拼变体与覆盖**：
   - `terms.json` 含显式 `source/target`（或 `original/replacement`、`before/after`、`wrong/correct`）时严格按给定方向；
   - 含 `wrong_variants` / `misspellings` / `typos` 列表时，自动识别错拼/ASCII 符号到目标语权威写法的映射（支持组合标签内的子串核验，同时拦截任何残留 `wrong_variants`）；
   - 仅含 `en/zh` 双列时，目标语言为 `en` 按 `zh → en` 核验，为 `zh` 按 `en → zh` 核验；
   - 若参考词表包含原图中确实不存在的条目，须在 `labels-spec.json` 的 `not_in_figure_terms` 中逐项登记并说明原因，不得静默忽略或虚构修改。
3. **严格单语纯净度与双语/删除特例**：
   - `requested_language_mode == "en"` 时，严禁残留未豁免的中文字符（守卫直接报 `monolingual_purity_violation`），且 `/app/output/` 不得遗留多余的 `_zh`/`_bilingual` 等变体图；
   - `requested_language_mode == "zh"` 时，仅保留中文与规范科学符号/单位/公式，严禁残留未授权的双语第二行；
   - `requested_language_mode == "bilingual"` 时，每条普通译文必须设置两行 `display_text`（例如 `"特征提取\nFeature Extraction"`）；双语同时纠错（如 `Guage` → 中文 `雨量计` + 英文 `Gauge`）设 `approved_secondary: "Gauge"`；中英共用符号/缩写（如 `MMPs`、`pH`、`DNA`、`CO₂`）填 `shared_label_reason`；
   - 删除标签或多余阈值设 `action: "delete"`、`expected_text: ""`、`display_text: ""`。
4. **真上下标、零缺字回退与长标题平衡折行**：
   - `typeset.py` 自动识别 Unicode 上下标（`⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱ`、`₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎...`）并在主字体中按 `0.66×` 字号 + 真基线偏移（`anchor="ls"`）锐利绘制；对主字体缺失的科学符号或 CJK 字符（如 `Arial` 缺 `→`/中文）自动经 FontTools cmap 链跨字体回退，杜绝豆腐块缺字；
   - 自动识别 `font_rules.json` 的 `min_px`/`max_px`、`min_pt`/`max_pt`/`min_font_pt`/`max_font_pt` 与 `en_font`/`zh_font`，保护最小字号下限不压缩硬塞；
   - 翻译长度变化 ±40% 导致单段折行时，自动执行 2 行平衡折行并保持 `10 mA cm⁻²`、`86.2 ± 0.5%`、`CO₂ → CH₄` 原子不断行，遵守中文标点禁行首。
5. **对比度、接缝色差与笔画擦除**：
   - 逐行核心像素 WCAG 亮度对比度第 10 百分位 `contrast_p10 >= 3.0`；
   - `compose` 与 `feather_composite` 均计算每个修改框 2px 外环 vs 内环的**中位数 RGB 差与 CIE76 ΔE**（对邻近深色笔画免疫，精准捕获背景色差晕圈），并在 `feather_composite` 中额外检测 2px 框边高差像素（`edge_touch_warnings`）以防裁切；
   - 浅色纹理底图去深色旧字时，在 `box` 内指定紧贴旧字的 `erase_box` 与 `dark_ink_threshold`（如 `150`），严禁把邻近细线或箭头框入 `erase_box`。

## 2. 生图/编辑模型精确提示词模板（轨道 A）
调用 `environment/resources.yaml` 提供的平台生图/编辑模型时，优先直接使用 `/app/work/edit-prompt-pack.md` 并补全精确区域位置：

```text
Edit ONLY the specified text labels in this scientific figure. Keep ALL non-target graphics,
curves, data points, icons, arrows, borders, layout, aspect ratio, colors, and unlisted text
100% pixel-identical to the original image.

Target language mode: <zh | en | bilingual> (ZERO unrequested language residue)
Typography constraints: <font_family / size / clean anti-aliased rendering / no overlap>

Exact label changes (follow spelling, case, units, °C, ±, ≤, ≥, μ, subscripts/superscripts verbatim):
1. [Region / Position]: "<original_text>" -> "<exact target text or 2-line bilingual text>"
2. [Region / Position]: "<original_text>" -> REMOVE cleanly and restore local background

Hard rules:
- Do NOT abbreviate, paraphrase, or drop qualifiers/units (e.g., preserve mW vs MW, minus sign, Greek letters).
- Do NOT translate terms not listed above or alter curves/arrows/legends/axis ticks.
- Output at the exact same aspect ratio and crisp high resolution as the input.
```

生图返回后，**务必用 `label_fix_guard.py composite --feather 3 --tone-match` 执行自动尺寸对齐、中位数色温校准与框内羽化零漂移回贴**，再打开 `/app/work/audit_sheet.png` 逐个放大核查每条文字、接缝与差值图。

## 3. `labels-spec.json` 核心字段速查
| 字段 | 适用模式 | 说明 |
|---|---|---|
| `edit_mode` | 通用 | `typeset`（轨道 B 确定性精排）/ `model_composite`（轨道 A 零漂移回贴）/ `hybrid`（A→B 链式混合）/ `model_full_canvas`（整图模型重排）/ `external` |
| `requested_language_mode` | 通用 | `zh` / `en` / `bilingual` |
| `typeset_report` / `composite_report` | 对应模式 | `/app/work` 下的排版/回贴报告（默认自动发现 `layout.json` / `composite-report.json`） |
| `protected_boxes` | 通用 | 禁止改动的邻近曲线/箭头/图例像素框列表 `[[x1,y1,x2,y2], ...]` |
| `not_in_figure_terms` | 通用 | `terms.json` 中确认未出现在原图的词条排除清单 |
| `labels[].box` | 局部改图 | 目标修改像素框 `[左, 上, 右, 下]`（右下不含） |
| `labels[].background` | `typeset` | `"auto"`（2px 内环中位数自动采样底色）或显式 hex 颜色（如 `"#ffffff"`） |
| `labels[].rotation` | `typeset` | `0` / `90`（垂直 Y 轴 CCW）/ `180` / `270` |
| `labels[].align` | `typeset` | `"center"`（默认）/ `"left"` / `"right"` |
| `labels[].verified_in_figure` | 通用 | 必须在实际目视查看 2× 放大终图并核对逐字无误后才可设为 `true` |
| `contract_fields` | 通用 | 案例 `output_contract` 要求的附加顶层字段（不覆盖系统校验状态） |
