# G04 科研图文字修正与中英双语排版 — 领域规则、四类典型场景与提示词模板（v2.3.2）

## 1. 轨道路由与四类 G04 典型场景对策
1. **轨道 A 优先（平台生图/编辑模型 + 配准零漂移回贴 / 原分辨率分块审计）**：
   - **场景 1 · 复杂科研机制图定点修正（如生物通路图 `MAPs → MMPs`，中文提问要求保持英文）**：调用平台生图模型仅修改目标标签，严禁把其余英文词翻译成中文；执行 `composite --feather 3 --tone-match`（内置自动分辨率对齐 + 全局 `±14 px` & 局部外环 `±3 px` 平移配准 + 原始授权框精确像素并集向内羽化，绝不误覆盖空角），数学保证框外零漂移；查看 3× `audit_sheet.png` 确认字形与周围图形无接缝。
   - **场景 2 · 整图算法流程图按确认词表转中文（30–60 条 `terms.json`）**：将 `edit-prompt-pack.md` 全量词表与保留项（`keep_terms`）一次传入生图模型输出至 `/app/output/figure.png`（`edit_mode: "model_full_canvas"`）；立即运行 `label_fix_guard.py audit` 生成 100% 原分辨率 2×2 / 3×2 分块左右对照图（`/app/work/audit_tiles/tile_01.png`…）逐格核对每个汉字与保留缩写。若仅 1–2 个节点存在错字/模糊/漏译，**不要整图重抽**——先备份为 `/app/work/pass1.png`，对该 1–2 个节点做局部二轮 `composite` 或对纯色框用 `typeset.py` 补丁精修，**补丁后务必重跑 `audit` 刷新最新对照图**！
   - **场景 3 · 横版流程图多处文字与数学公式修正**：在提示词中逐字符写明变量斜体、上下标、希腊字母（`σ`/`μ`/`α`）、负号（`−`）、比较符（`≤`/`≥`/`±`）及分数/括号结构；回贴采用精确像素并集羽化蒙版并保留每条原始框供逐框独占区变更审计（防止邻近框掩盖漏改），在 3× 局部放大图中逐符号终检。
   - **场景 4 · 技术路线图长标题重排与阈值删除**：长标题替换时明示“2 行平衡折行、保留全部科学限定语、字号层级与原图协调且不撞下方节点/箭头”，并把回贴 `box` 向左右上下留足 `8–16 px` 余量防裁字；删除阈值（`action: "delete"`, `expected_text: ""`）时明示“彻底清除旧字并无缝还原底色/背景线、零残影”。
2. **轨道 B（`scripts/typeset.py` 确定性精排 — 纯色底/垂直轴标/二轮纯色框补丁/无生图模型兜底）**：
   - 适用于纯白或单色底上的简单文字替换、垂直 Y 轴旋转标签（`rotation: 90`）、双语两行，或轨道 A 整图转中文后针对 1–2 处纯色节点框的零失真汉字补丁。
   - 支持 `background: "auto"`（2px 内环中位数自动采样底色）、真基线偏移绘制上下标（`anchor="ls"`）与 FontTools 跨字体 cmap 回退（0 豆腐块缺字）、长标题 2 行平衡折行、数字+复合单位不断行（`10 mA cm⁻²`、`86.2 ± 0.5%`、`CO₂ → CH₄`）、`px/pt`/`min_font_pt` 字号保护、逐行 WCAG 对比度 `contrast_p10 >= 3.0` 与 2px 接缝 CIE76 ΔE 巡检。

## 2. 词表解析、语言纯净度与零误报构建规则
1. **词表智能解析与归一化匹配**：
   - 自动识别常见列表/嵌套字典结构与 `wrong_variants`，跳过 `case_id`/`notes`/`target_language` 等元数据字段，单独提取 `keep_english`/`preserve_terms`/`do_not_translate` 至 `keep_terms`（不强制要求保留缩写发生变化）；
   - 核验 `labels[]` 覆盖率时自动消除相邻汉字之间的换行并容忍全半角括号/连字符差异（如 `"算法\n模块1"` 精确匹配 `"算法模块1"`），同时严格保留英文词与数字边界（防止编号 `1` 被 `10` 误满足）并锁死大小写、数字、单位与科学符号；
   - 原图中不存在的参考词条登记在 `not_in_figure_terms`。
2. **严格单语纯净度与双语/删除规则**：
   - `requested_language_mode` 强制与 `capability_scope.json` 明确声明的目标语言一致（冲突即报错）；
   - `en` 模式严禁残留未豁免的中文字符或全角标点；`zh` 模式严禁残留未在 `keep_terms`/权威词表/标准单位/共用豁免中授权的普通英文单词；`/app/output/` 遗留多余 `_zh`/`_en`/`_bilingual` 变体图直接报错拦截；
   - `bilingual` 模式常规译文设两行 `display_text`（如 `"特征提取\nFeature Extraction"`）；双语纠错设 `approved_secondary`；共用缩写设 `shared_label_reason`；
   - 删除项设 `action: "delete"`, `expected_text: ""`, `display_text: ""`；保持原样项设 `action: "keep"`（轨道 A 与轨道 B 均跳过重绘，保持 0 像素改动）。
3. **保护区移位补偿硬门禁**：
   - `model_full_canvas` 模式对每个 `protected_boxes` 计算 `±16 px` 局部配准后误差 `protected_aligned_mae`：完整保留的箭头即便平移数像素也能通过（默认阈值 `<= 22.0`），但保护区图形被擦除或严重破坏时强制报错拦截（`status: "partial"`）。

## 3. 生图/编辑模型精确提示词模板（轨道 A）
直接复用 `/app/work/edit-prompt-pack.md` 并补全区域方位与公式描述：

```text
Edit ONLY the specified text labels in this scientific figure. Keep ALL non-target graphics,
diagrams, rounded boxes, curves, data points, icons, arrows, borders, layout, aspect ratio, colors,
and unlisted text 100% faithful to the original image.

Target language mode: <zh | en | bilingual> (ZERO unrequested language residue)
Typography constraints: match original font family/weight/hierarchy, crisp high-contrast strokes, no garbled characters, no overlap

Exact label changes (verbatim spelling, Chinese characters, case, math formulas, units, °C, ±, ≤, ≥, μ, subscripts/superscripts):
1. [Region / Position]: "<original_text>" -> "<exact target text or formula or 2-line balanced title>"
2. [Region / Position]: "<original_text>" -> REMOVE completely and seamlessly restore local background/lines

Keep VERBATIM (do NOT translate or alter): <abbreviations / symbols / unlisted labels>

Hard rules:
- Never drop scientific qualifiers or units when wrapping a long title; use 2 balanced lines inside the title area.
- Do NOT translate English labels into Chinese merely because task instructions are written in Chinese.
- Output at the exact same aspect ratio and crisp high resolution as the input.
```

## 4. `labels-spec.json` 核心字段速查
| 字段 | 适用模式 | 说明 |
|---|---|---|
| `edit_mode` | 通用 | `model_composite`（轨道 A 局部配准回贴，默认）/ `model_full_canvas`（整图流程图转译）/ `typeset`（轨道 B 确定性精排）/ `hybrid`（A→B 链式混合） |
| `requested_language_mode` | 通用 | `zh` / `en` / `bilingual` |
| `edit_boxes` | `model_composite` | 可选区域级回贴框列表（允许少于 `labels` 条数，自动合并重叠改字框） |
| `protected_boxes` | 通用 | 邻近曲线/箭头/图例像素框 `[[x1,y1,x2,y2], ...]` |
| `not_in_figure_terms` | 通用 | `terms.json` 中确认未出现在原图的词条排除清单 |
| `labels[].box` | 局部改图 | 单标签像素框 `[左, 上, 右, 下]`（右下不含） |
| `labels[].action` | 通用 | `"replace"`（默认）/ `"delete"`（`expected_text: ""`）/ `"keep"`（原样保留） |
| `labels[].background` | `typeset` | `"auto"`（2px 内环中位数自动采样）或 hex 颜色 |
| `labels[].rotation` | `typeset` | `0` / `90` / `180` / `270` |
| `labels[].verified_in_figure` | 通用 | 目视查看 `audit_sheet.png` / `audit_tiles/` 确认逐字无误后设为 `true` |
| `contract_fields` | 通用 | 案例 `output_contract` 要求的附加顶层字段 |
