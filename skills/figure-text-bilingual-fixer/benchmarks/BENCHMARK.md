# Offline Adversarial Ablation Benchmark (`figure-text-bilingual-fixer` v2.2.0)

Run:

```bash
python3 -B benchmarks/run_ablation.py
```

Covers 12 deterministic probes across both tracks:
- `P1–P7`: glossary tamper/omission, missing `figure.png`, invalid language mode, non-target graphics tampering, unverified label sign-off, standalone verifier tamper check, and missing bilingual second line.
- `P8–P9`: AI image-model resolution mismatch + global VAE canvas drift eliminated to exact `outside_changed_pixels == 0` / `protected_mae == 0.0` via `feather_composite`, plus protected-box overlap interception.
- `P10`: non-blocking default `build` convergence (`rc == 0` with honest `status == "partial"`).
- `P11`: strict monolingual purity interception (`monolingual_purity_violation` blocking unexempted CJK characters in `en`-only mode).
- `P12`: true baseline-shifted sub/superscript rendering (`CO₂ → CH₄`, `10 mA cm⁻²`), 90° vertical Y-axis rotation (`K⁻¹`), and auto median background sampling with 2px CIE76 ΔE <= 1.0.
