"""forge.wilson — Wilson score interval for a binomial proportion (SPEC E6 primary metric)."""
from __future__ import annotations

import math

Z95 = 1.959963984540054   # two-sided 95% normal quantile


def wilson_interval(k: int, n: int, z: float = Z95) -> tuple[float, float]:
    """Wilson score interval for k successes out of n trials. n = 0 gives (0.0, 1.0)."""
    if n < 0 or k < 0 or k > n:
        raise ValueError(f"invalid counts k={k} n={n}")
    if n == 0:
        return 0.0, 1.0
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def fmt(k: int, n: int) -> str:
    lo, hi = wilson_interval(k, n)
    rate = k / n if n else 0.0
    return f"{k} / {n} ({rate:.1%}, 95% CI {lo:.1%}–{hi:.1%})"
