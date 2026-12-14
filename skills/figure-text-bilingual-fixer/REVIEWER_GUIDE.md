# Reviewer Guide — 5 分钟离线复核手册（`figure-text-bilingual-fixer` v2.2.0）

本手册用于评审在无外网、无在线生图模型的干净环境中，快速验证本 Skill 的双轨分流能力、真上下标与零缺字排版、单语纯净度门禁、2px 接缝审计与零漂移保障。

## 1. 一键运行全量单测与对抗消融（~4 秒）
在 Skill 根目录执行：

```bash
python3 -B -m unittest discover -s tests -v
python3 -B benchmarks/run_ablation.py
```

预期结果：
- 单元测试全部 `OK`（`skipped=0`），零 `__pycache__` 写入；
- 消融基准所有探针均显示 `[PASS]`，汇总为满分通过。

## 2. 重点核查的 5 项工程增益
1. **真上下标 + 跨字体 cmap 零缺字 + 垂直轴标（`test_v22_precision.py`）**：即便在缺少 `⁻`/`₂`/`₄` 字形的常规字体（如 Arial / 微软雅黑）上渲染 `10 mA cm⁻²`、`CO₂ → CH₄`、`86.2 ± 0.5%`、垂直 90° Y 轴标签与中英混排科学符号，均自动以基线偏移上下标 + cmap 回退零豆腐块绘制，并实测 2px 中位数接缝 ΔE = 0.0。
2. **严格单语纯净度门禁（`test_v22_precision.py`）**：拦截 `en` 模式标签残留中文字符（`monolingual_purity_violation`）、拦截残留未修 `wrong_variants`、拦截输出目录多余语言变体图（`unrequested_language_variant_files_in_output`）。
3. **生图模型漂移清零与接缝/裁边审计（`test_dual_track.py`）**：输入与原图尺寸不一致且框外携带全局扩散噪声的模型编辑图，经 `label_fix_guard.py composite` 自动对齐、中位数色温校准与向内羽化回贴后，`after_outside_changed_pixels == 0`、`after_protected_mae == 0.0`，同时输出 2px 中位数接缝 RGB/ΔE 与 `edge_touch_warnings` 及 2× 放大审核板 `audit_sheet.png`。
4. **双语两行与排版保真（`test_regression.py` + `test_integrity.py`）**：拦截双语漏行、与背景同色的不可见文字、低对比度灰字（`contrast_p10 < 3.0`）、覆盖保护框、超出 `pt/px` 字号规则以及数字与复合单位（如 `12 mW`、`10 mA cm⁻²`）错误断行，并支持长标题平衡 2 行折行。
5. **交付防篡改闭环（`test_e2e_labels_and_verify`）**：若在 `build` 完成后替换成品图或伪造 `layout.json` 中可见像素计数，`build --strict` 与交付目录内的 `verify_labels_fix.py` 均立刻返回非零退出码并精确定位原因。

## 3. CLI 帮助冒烟（Python 3.9–3.14 兼容）
```bash
python3 -B scripts/label_fix_guard.py --help
python3 -B scripts/label_fix_guard.py composite --help
python3 -B scripts/typeset.py --help
```
