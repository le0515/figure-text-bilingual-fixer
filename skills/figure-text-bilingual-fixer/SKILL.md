---
name: figure-text-bilingual-fixer
description: Correct scientific labels, symbols, formulas and Chinese/English/bilingual text on raster figures (G04). Uses AI image-model editing as primary track with automatic resize + (dx, dy) shift alignment, zero-drift feathered back-compositing, native-resolution 2x2/3x2 quadrant tile audit for full-flowchart translation, surgical Pass-2 repair, deterministic Pillow typesetting for solid-background overlays, and strict monolingual/bilingual contract verification.
license: MIT
metadata:
  version: "2.3.2"
  compatibility: "Python 3.9+ with Pillow (optional fontTools / tesseract)"
---

# 科研绘图｜G04 文字修正与中英双语排版（v2.3.2）

> 预算护栏：**64 请求 / 900 秒 / 16,384 tokens**。按 **盘点定位 (`init`) → 轨道 A 主修（配准零漂移回贴 / 整图分块审计 + 二轮定点补丁）→ 终检交付 (`build`)** 3 步闭环，详尽字段与生图模板见 [references/domain-rules.md](./references/domain-rules.md)。

## 硬红线
1. **逐字逐符号零差错**：严格按 `/input/task.md`、`capability_scope.json`、`terms.json` 与 `font_rules.json` 执行；保留大小写（`mW`≠`MW`、`MAPs`→`MMPs`）、正负号、上下标（`°C`/`±`/`≤`/`≥`/`μ`/`cm⁻²`/`CO₂`）、希腊字母、公式与科学限定语，严禁自译未授权术语或删减限定词。
2. **严格单语纯净度**：`requested_language_mode` 取 `zh` / `en` / `bilingual`；绝不因任务提示词用中文就擅自把要求保持英文的图稿改成中文；要求英文 (`en`) 时零残留中文字符，要求中文 (`zh`) 时除明确 `keep_terms` 外不留未译英文，且只交付要求语言版本的唯一成品图。
3. **非目标图形零破坏**：除授权文字区外，原有曲线、生物机制图形、流程图框、箭头、配色与拓扑关系完整保留；交付文件名与字段严格遵从 `/input/case.json` 的 `output_contract`（默认 `figure.png` 与 `labels_check.json`）。

## 第 1 步：盘点输入、标尺定位与词表打包（`init`）

```bash
S=/skills/weekly-skill/scripts
python3 "$S/label_fix_guard.py" init --case /input/case.json --input /input --work /app/work --output /app/output
cp /app/work/labels-spec.starter.json /app/work/labels-spec.json
```

只首次复制 `starter.json`（勿覆盖后续修订）。阅读 `/app/work/corpus-digest.md` 与 `/app/work/edit-prompt-pack.md`（汇集 `environment/resources.yaml`、容器自动发现字体、`font_rules.json`、完整 `terms.json` 与不译术语 `keep_terms`、可选 OCR 框），打开 `/app/work/grid_overlay.png` 直读像素框 `[左, 上, 右, 下]` 并标记邻近箭头/曲线 `protected_boxes`。

## 第 2 步：双轨改图与零漂移保护（轨道 A 优先）

### 轨道 A（主轨道：生图/编辑模型 — 适用生物机制图、横版流程图、数学公式、长标题/删阈值与整图流程图转译）
查 `corpus-digest.md` 中的 `environment/resources.yaml` 与 `/app/work/edit-prompt-pack.md`，将 `/input/original.png` 传入平台生图/编辑模型下达逐项精确指令（不虚报未发生的模型调用），按场景分流：

1. **定点修改（1～数处拼写/符号/公式修正、长标题 2 行平衡重排、阈值彻底删除无残影）**：
   保存模型结果至 `/app/work/model_edited.png`，执行 **自动分辨率 + 全局/局部 `(dx, dy)` 平移配准 + 中位数色温校准 + 原始矩形精确像素并集向内羽化回贴**（空角像素零入侵，数学保证框外 `outside_changed_pixels == 0`，逐框独立核验改字与删除，输出 3× 局部放大审核板 `/app/work/audit_sheet.png`）：
   ```bash
   python3 "$S/label_fix_guard.py" composite \
     --source /input/original.png --edited /app/work/model_edited.png \
     --spec /app/work/labels-spec.json --output /app/output/figure.png \
     --work /app/work --feather 3 --tone-match
   ```
   - 长标题/双语增宽时，回贴 `box` 须覆盖新文字外接框并留 `8–16 px` 余量；未手填 `box` 时可加 `--auto-boxes`；`labels-spec.json` 设 `"edit_mode": "model_composite"`。
2. **整图语言切换（如整张算法流程图按 `terms.json` 全量转中文）**：
   将 `edit-prompt-pack.md` 全部词条与 `keep_terms` 一次传入生图模型，结果保存至 `/app/output/figure.png`（`edit_mode: "model_full_canvas"`），立即运行分块原分辨率审计：
   ```bash
   python3 "$S/label_fix_guard.py" audit \
     --source /input/original.png --final /app/output/figure.png \
     --spec /app/work/labels-spec.json --work /app/work
   ```
   - **逐格细读 `/app/work/audit_tiles/tile_01.png`…（100% 原分辨率左右对照）**：若 95% 节点已完美仅 1–2 处有生图错字/笔画粘连/漏译英文，**切忌整图重抽**！先备份当前图为 `/app/work/pass1.png`，仅对该 1–2 个缺陷框做二轮局部回贴（`composite --source /app/work/pass1.png`）或纯色框轨道 B 补丁精修（`typeset.py /app/work/pass1.png ...`），零损保留其余全部完美节点！**任何二次补丁或单独执行 `typeset.py` 后，务必重新运行 `label_fix_guard.py audit` 刷新最新审核板/分块图后再目视签核！**

### 轨道 B（确定性精排 / 纯色框二轮补丁 / 无生图模型兜底）
适用纯白/单色底上的简单标签、垂直 Y 轴旋转标签（`rotation: 90`）、双语两行或轨道 A 整图翻译后的 1–2 处纯色节点精准补丁（支持 `background: "auto"` 自动 2px 内环底色采样、真基线偏移上下标与 FontTools cmap 回退、`min_font_pt` 保护与 2px 接缝 ΔE 巡检）：
```bash
python3 "$S/typeset.py" /input/original.png /app/work/labels-spec.json /app/output/figure.png /app/work/layout.json \
  --rules /input/font_rules.json
```

## 第 3 步：放大目视终检与非阻断交付（`build`）

打开最新 `/app/work/audit_sheet.png`（及整图模式下的 `/app/work/audit_tiles/tile_*.png`）逐项完成 4 维核查并可在每条记录 `observed_text`：① 拼写、大小写、正负号、公式上下标与中文笔画零差错；② 语言版本严格与 `capability_scope.json` 一致且单语纯净（`en` 零中文、`zh` 除授权 `keep_terms`/单位外零英文残留、严禁遗留多余语言变体图）；③ 长标题折行合理无删限定语、无裁边重叠、删除阈值（`action: "delete"`, `expected_text: ""`）无残影；④ 非目标图形/曲线/箭头/配色零破坏（`action: "keep"` 零重绘）。目视确认全部无误后，置 `verified_in_figure`、`font_rules_followed`、`non_target_graphics_preserved` 为 `true`（未出现词条列入 `not_in_figure_terms`）：

```bash
python3 "$S/label_fix_guard.py" build --spec /app/work/labels-spec.json --case /input/case.json --input /input --work /app/work --output /app/output
python3 /app/output/verify_labels_fix.py /app/output
```

确认输出 `BUILD PASS`、`VERIFY PASS` 且 `result.json` 中 `"status": "completed"` 后，简明汇总修改清单、语言纯净度与零漂移核验结果。
