# 科研绘图·文字修正与中英双语排版（v2.0）

## 好任务

科研插图在投稿与答辩返修中，高频遇到三类刚需：① 定点修正拼写错字、科学符号、上下标公式与量纲单位（如 `MAPs → MMPs`、`mW` vs `MW`）；② 依据课题组或期刊确认词表（`terms.json`）将流程图、机制图切换为中文、英文或中英双语排版；③ 清理多余阈值说明或重排长标题而不破坏原有曲线、箭头和配色。该任务的核心难点在于“文字严格保真 + 排版清晰不遮挡 + 非目标图形零漂移”，单纯靠生图模型全图重绘容易造成框外扩散漂移、分辨率偏移或错译限定语，而纯代码横排又难以处理复杂公式和纹理底图。本 Skill 明确限定在给定原图、权威词表、字体规则与指定语言版本范围内作业，不擅自创作科学内容，也不自行翻译未授权术语。

## 好作品

本 Skill 采用**语义驱动 + 双轨确定性护栏**的三步闭环架构（入口 [SKILL.md](SKILL.md)，详尽规则下沉至 [references/domain-rules.md](references/domain-rules.md)）：

1. **只读盘点与自动定位（`scripts/label_fix_guard.py init`）**：一次读取 `case.json`、`task.md`、`capability_scope.json`、`font_rules.json`、`terms.json` 及 `environment/resources.yaml`，自动扫描容器可用中英字体并预填规格模板，生成像素标尺网格图 `grid_overlay.png` 与可选 OCR 候选框，并落盘早期 `partial` 检查点与 `.checkpoint_sha`。
2. **双轨改图与零漂移保护**：
   - **轨道 A（生图模型 + `composite` 羽化回贴）**：面向复杂科研图、公式、纹理底图与整图流程图，在调用平台生图模型获得编辑图后，经 `feather_composite` 自动将输出对齐至原图分辨率，并仅在授权框内做向内羽化回贴（数学保证 `outside_changed_pixels == 0`、`protected_mae == 0.0`），同时生成 `Before | After | Diff(×6)` 三联总览与 2× 局部放大视觉审核板 `audit_sheet.png`；亦支持整图重排的 `model_full_canvas` 保护区 MAE 审计。
   - **轨道 B（`scripts/typeset.py` 确定性精排）**：面向纯色或已去字底图的精准局部排版，支持 `px/pt` 交集字号约束、数字与复合单位原子不断行、FontTools 字形 cmap 核查、双语两行/纠错副行/共用符号豁免、`dark_ink_threshold` 纸面色温对齐去字，以及逐行核心像素 WCAG 亮度对比度 `contrast_p10` 测量。
3. **非阻断收敛与独立验真（`build` + `verify_labels_fix.py`）**：默认非阻断输出 `figure.png`、`labels_check.json`、`validation.json`、`result.json` 与独立复核脚本，支持 `not_in_figure_terms` 灵活核对参考词表，确保跨案例直接复用。

## 好效果

全部验证均基于本机合成科研图与自建对抗夹具离线完成（未接触平台隐藏测试素材，不编造线上分数）：

- **单元测试**：通过 `tests/` 全部回归与完整性测试（含 `v1.3` 原有 17 项及 `v2.0` 新增的生图分辨率偏移+全局漂移 `feather_composite` 零漂移回贴、自动变化框聚类、标尺网格与容器字体自动发现、参考词表排除项、`model_full_canvas` 保护区漂移门禁、非阻断收敛与 `audit_sheet.png` 生成验证），0 失败、0 跳过。
- **消融对抗**：运行 `benchmarks/run_ablation.py`，全部对抗探针（漏双语第二行、词表篡改、缺成品图、非法语言模式、非目标图形篡改、未核验标签放行、空交付验真、生图全局扩散漂移消除与分辨率自动对齐、保护区重叠拦截）100% 通过。
- **已知边界与限制**：离线测试采用合成图稿模拟生图模型漂移，未在离线环境调用真实在线生图模型；像素差与对比度测量无法替代人工/视觉模型对科学词义、复杂公式渲染与语序通顺度的最终目视复核；运行需 Python 3.9+ 与 Pillow（可选 FontTools 做 cmap 检查、Tesseract 做 OCR 辅助）。
