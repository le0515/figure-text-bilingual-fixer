# Reviewer Guide — 5 分钟离线复核手册（`figure-text-bilingual-fixer` v2.0.0）

本手册用于评审在无外网、无在线生图模型的干净环境中，快速验证本 Skill 的核心能力、反作弊门禁与零回退质量。

## 1. 一键运行全量单测与对抗消融（~3 秒）
在 Skill 根目录执行：

```bash
python3 -B -m unittest discover -s tests -v
python3 -B benchmarks/run_ablation.py
```

预期结果：
- 单元测试全部 `OK`（`skipped=0`），零 `__pycache__` 写入；
- 消融基准所有探针均显示 `[PASS]`，汇总为满分通过。

## 2. 重点核查的 4 项工程增益
1. **生图模型漂移清零（`test_composite_eliminates_drift_and_resizes`）**：输入与原图尺寸不一致且框外携带全局扩散噪声的模型编辑图，经 `label_fix_guard.py composite` 自动对齐与向内羽化回贴后，`after_outside_changed_pixels == 0`、`after_protected_mae == 0.0`，同时在工作区生成 `audit_sheet.png` 供视觉核验。
2. **自动字体发现与标尺网格（`test_init_generates_grid_and_discovers_fonts`）**：`init` 自动扫描容器字体写入 `starter.json`，并输出带坐标刻度的 `grid_overlay.png`。
3. **双语两行与排版保真（`test_regression.py` + `test_integrity.py`）**：拦截双语漏行、与背景同色的不可见文字、低对比度灰字（`contrast_p10 < 3.0`）、覆盖保护框、超出 `pt/px` 字号规则以及数字与单位（如 `12 mW`）错误断行。
4. **交付防篡改闭环（`test_e2e_labels_and_verify`）**：若在 `build` 完成后替换 `figure.png` 或伪造 `layout.json` 中可见像素计数，`build --strict` 与交付目录内的 `verify_labels_fix.py` 均立刻返回非零退出码并精确定位原因。

## 3. CLI 帮助冒烟（Python 3.9–3.14 兼容）
```bash
python3 -B scripts/label_fix_guard.py --help
python3 -B scripts/label_fix_guard.py composite --help
python3 -B scripts/typeset.py --help
```
