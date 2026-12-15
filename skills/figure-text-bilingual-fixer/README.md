# Figure Text & Bilingual Fixer (`figure-text-bilingual-fixer` v2.3.2)

面向 **G04 科研绘图·文字修正与中英双语排版**（`challenge-f2630d48`）的双轨工程 Skill：以**轨道 A（平台生图/编辑模型 + 全局/局部平移配准零漂移回贴 / 整图原分辨率分块审计与二轮定点补丁）**为主，辅以**轨道 B（确定性 Pillow 精排）**处理纯色底与局部精准补丁，并内置真上下标渲染、跨字体 cmap 零缺字、严格单语纯净度与 2px 接缝色差审计。

## 核心能力
- **自动盘点定位与词表解析（`init`）**：解析 `case.json`、`font_rules.json`、`terms.json`（自动跳过元数据字段，完整提取嵌套词表、`wrong_variants` 与不译术语 `keep_terms`）、`capability_scope.json` 与 `environment/resources.yaml`，自动发现容器可用中英字体、按词表规模预填默认轨道、生成标尺网格图 `grid_overlay.png`、全量词表提示词包 `edit-prompt-pack.md` 及可选 OCR 候选框。
- **轨道 A · 局部配准零漂移回贴（`composite`）**：对平台生图模型返回图自动执行分辨率对齐、**纯 Pillow 全局 `±14 px` & 局部 `±3 px` `(dx, dy)` 平移配准**、中位数色温校准、自动框保护区边缘裁剪（不静默丢弃修改框）与相邻改字框并集向内羽化回贴（数学保证 `outside_changed_pixels == 0`、`protected_mae == 0.0`），同步检测框边裁切与 2px 接缝 CIE76 ΔE，产出 **3× 局部放大审核板 `audit_sheet.png`**。
- **轨道 A · 整图转译原分辨率分块审计（`audit`）**：针对整图算法流程图按词表转中文（`model_full_canvas`），自动切分 2×2 / 3×2 重叠区块并导出 **100% 原分辨率左右对照图 `/app/work/audit_tiles/tile_*.png`**，便于逐字核对全部中文节点并在仅 1–2 处有瑕疵时执行局部二轮补丁精修，无需整图重抽；保护区漂移核验内置 `±16 px` 移位补偿（`protected_aligned_mae`）。
- **轨道 B · 确定性精排（`typeset.py`）**：面向纯色/均匀底标签、垂直 90° Y 轴标签、双语两行与二轮纯色框补丁，支持 `background: "auto"` 自动采样底色、**真基线偏移上下标绘制 + FontTools 跨字体 cmap 回退（0 豆腐块缺字）**、长标题 2 行平衡折行、数字+复合单位原子不断行与核心像素 WCAG `contrast_p10 >= 3.0`。
- **统一审计与契约交付（`build`）**：词表归一化匹配、严格单语纯净度（`en` 零中文残留、不产出多余语言变体图）与动态 `output_contract` 校验，默认非阻断收敛（可 `--strict`），输出成品图、`labels_check.json`、`result.json`、`validation.json` 与独立复核 CLI `verify_labels_fix.py`。

## 目录结构
- `SKILL.md`：Agent 主操作剧本（~65 行高信噪比双轨流程）
- `SUBMISSION.md`：好任务 / 好作品 / 好效果提交自述
- `references/domain-rules.md`：四类典型场景对策、词表/双语特例、生图提示词模板与字段字典
- `scripts/label_fix_guard.py`：`init` / `composite` / `audit` / `build` 统一主引擎
- `scripts/typeset.py`：字体发现、平移配准、羽化回贴、分块审计板、真上下标与 cmap 回退排版引擎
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
