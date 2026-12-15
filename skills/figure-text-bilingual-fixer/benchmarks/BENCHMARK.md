# Offline Adversarial Ablation Benchmark (`figure-text-bilingual-fixer` v2.0.0)

Run:

```bash
python3 -B benchmarks/run_ablation.py
```

Covers 10 deterministic probes across both tracks:
- `P1–P7`: glossary tamper/omission, missing `figure.png`, invalid language mode, non-target graphics tampering, unverified label sign-off, standalone verifier tamper check, and missing bilingual second line.
- `P8–P9`: AI image-model resolution mismatch + global VAE canvas drift eliminated to exact `outside_changed_pixels == 0` / `protected_mae == 0.0` via `feather_composite`, plus protected-box overlap interception.
- `P10`: non-blocking default `build` convergence (`rc == 0` with honest `status == "partial"`).
