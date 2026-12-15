# Reviewer Guide — 5 分钟离线复核手册（`figure-text-bilingual-fixer` v2.3.2）

本手册用于评审在无外网、无在线生图模型的干净环境中，快速验证本 Skill 的轨道 A 平移配准零漂移回贴、整图原分辨率分块审计、轨道 B 真上下标与零缺字排版、单语纯净度门禁与 2px 接缝审计。

## 1. 一键运行全量单测与对抗消融（~5 秒）
在 Skill 根目录执行：

```bash
python3 -B -m unittest discover -s tests -v
python3 -B benchmarks/run_ablation.py
```

预期结果：
- 单元测试全部 `OK`（`skipped=0`），零 `__pycache__` 写入；
- 消融基准所有探针均显示 `[PASS]`，汇总为满分通过。

## 2. 重点核查的 6 项工程增益
1. **全局/局部 `(dx, dy)` 平移配准 + 保护区边缘裁剪 + 重叠改字框并集羽化（`test_v23_g04_archetypes.py`）**：模拟真实生图模型返回分辨率偏移叠加 `(+4, -3)` 像素整体平移的场景，`feather_composite` 自动检测并抵消平移、自动框紧贴保护区时做安全裁边而非静默丢弃、相邻扩框重叠时自动并集羽化，最终 `after_outside_changed_pixels == 0`、`after_protected_mae == 0.0`。
2. **45 词表整图流程图转中文 + 原分辨率 `audit_tiles/` + 二轮定点补丁（`test_v23_g04_archetypes.py`）**：验证元数据过滤、`keep_terms` 提取、换行/括号归一化匹配、`audit` 生成 2×2 原分辨率分块对比图、`±16 px` 移位补偿保护区核验，以及在整图模型输出上用 `typeset.py` 精修单个缺陷节点后 `build --strict` 输出 `"status": "completed"`。
3. **真上下标 + 跨字体 cmap 零缺字 + 垂直轴标（`test_v22_precision.py`）**：在常规字体上渲染 `10 mA cm⁻²`、`CO₂ → CH₄`、`86.2 ± 0.5%`、垂直 90° Y 轴标签与中英混排符号，基线偏移上下标 + cmap 回退零缺字，2px 中位数接缝 ΔE = 0.0。
4. **严格单语纯净度门禁（`test_v22_precision.py`）**：拦截 `en` 模式残留中文字符与全角标点（`monolingual_purity_violation`）、残留 `wrong_variants` 及多余语言变体图输出。
5. **双语两行与排版保真（`test_regression.py` + `test_integrity.py`）**：拦截双语漏行、不可见文字、低对比度灰字（`contrast_p10 < 3.0`）、覆盖保护框、超出 `pt/px` 字号规则与数字+复合单位错误断行。
6. **交付防篡改闭环（`test_e2e_labels_and_verify`）**：篡改成品图或伪造可见像素计数后，`build --strict` 与交付目录内的 `verify_labels_fix.py` 均立刻返回非零退出码。

## 3. CLI 帮助冒烟（Python 3.9–3.14 兼容）
```bash
python3 -B scripts/label_fix_guard.py --help
python3 -B scripts/label_fix_guard.py composite --help
python3 -B scripts/label_fix_guard.py audit --help
python3 -B scripts/typeset.py --help
```
